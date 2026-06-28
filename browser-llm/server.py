#!/usr/bin/env python3
"""browser-llm — a tiny FastAPI factory over logged-in Gemini / ChatGPT / Grok web sessions.

Turns a text prompt into a PNG on disk by driving the browser providers
(providers/{browser,grok_browser,chatgpt}.py) as Playwright subprocesses. You log your own
accounts in once (persistent Chrome profiles under ~/.atlas/browser-state/<profile>); this
server load-balances across them, with per-lane queues, auto-retry + lane cooldowns on
sign-out / rate-limit / network blips, and empirical ETAs that sharpen as jobs complete.

Quick start:
  pip install -r requirements.txt && playwright install chromium
  cp accounts.example.json accounts.json        # edit to YOUR lanes/profiles
  # log each profile in ONCE (a real Chrome window opens; sign in, then Ctrl-C):
  #   python -m providers.chatgpt "hi" /tmp/x.png chatgpt.com Square
  python server.py                               # -> http://127.0.0.1:8777

API:
  POST /generate {"prompt", "provider"?, "account"?, "aspect":"portrait|square|landscape", "out"?, "ref"?, "mode"?}
  POST /batch    {"jobs":[<generate bodies>]}
  POST /image    {"prompt","aspect","attempts"}  -> long-polls, returns the PNG bytes (handles failover)
  GET  /jobs  /jobs/{id}  /accounts  /status  /failures  /files/<path>

Config (env): BROWSER_LLM_ACCOUNTS (json path; default ./accounts.json, else accounts.example.json) ·
  BROWSER_LLM_OUT (output dir; default ./out) · BROWSER_LLM_STATE (profile dir; default ~/.atlas/browser-state) ·
  BROWSER_LLM_PORT (default 8777). Provider env: BLLM_BROWSER_HEADLESS=0 forces a headed Chrome for a lane.

NOTE: this automates LOGGED-IN accounts on third-party services; that may be against their terms of use.
Use your own accounts, at your own risk. Never commit ~/.atlas/browser-state (it holds live sessions).
"""
import asyncio
import json
import os
import pathlib
import re
import statistics
import subprocess
import sys
import threading
import time
import uuid
from typing import List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

ROOT = pathlib.Path(__file__).resolve().parent
OUT_DIR = pathlib.Path(os.environ.get("BROWSER_LLM_OUT", ROOT / "out")).resolve()
STATE = pathlib.Path(os.environ.get("BROWSER_LLM_STATE", pathlib.Path.home() / ".atlas" / "browser-state"))
PORT = int(os.environ.get("BROWSER_LLM_PORT", "8777"))


def _load_accounts() -> list:
    cand = os.environ.get("BROWSER_LLM_ACCOUNTS")
    cfg = pathlib.Path(cand) if cand else (ROOT / "accounts.json")
    if not cfg.exists():
        cfg = ROOT / "accounts.example.json"
    return json.loads(cfg.read_text())


ACCOUNTS = _load_accounts()
TIMEOUT = {"gemini": 460, "grok": 320, "chatgpt": 920}

# Gemini's output aspect is driven by the prompt text; size only tunes the screenshot viewport.
GEMINI_SIZE = {"portrait": "1024x1536", "square": "1024x1024", "landscape": "1536x1024"}
GEMINI_DIRECTIVE = {"portrait": "Create a tall portrait image (2:3 vertical): ",
                    "square": "Create a square image (1:1): ",
                    "landscape": "Create a wide landscape image (16:9 horizontal): "}
CHATGPT_ASPECT = {"portrait": "Portrait", "square": "Square", "landscape": "Landscape"}

app = FastAPI(title="browser-llm")
JOBS: dict = {}
QUEUES: dict = {}
ASSIGNED: dict = {}
EVENTS: dict = {}
HEALTH: dict = {}

OFFLINE_SIGS = ("err_internet_disconnected", "err_name_not_resolved", "err_connection",
                "err_network_changed", "net::err", "getaddrinfo", "err_proxy", "err_address_unreachable")
NET = {"online": True, "checked": 0.0}


def _online(timeout=4) -> bool:
    import socket
    try:
        socket.create_connection(("8.8.8.8", 53), timeout=timeout).close(); ok = True
    except OSError:
        ok = False
    NET["online"], NET["checked"] = ok, time.time()
    return ok


def _classify_error(err: str):
    """Map a failure to (reason, lane-cooldown seconds). Content refusals don't cool the lane."""
    low = (err or "").lower()
    if any(s in low for s in OFFLINE_SIGS):
        return "offline", 0
    if any(s in low for s in ("signed out", "are you signed in", "needs re-login", "log in to",
                              "can't create it right now", "cannot create it right now",
                              "image creation isn't available", "not available in your location")):
        return "signed-out", 1800
    if any(s in low for s in ("grok limit", "rate limit", "rate-limited", "usage limit",
                              "limit reached", "out of image", "subscribe wall", "supergrok")):
        return "limit", 1800
    if "refus" in low or "content polic" in low or "violate" in low:
        return "refusal", 0
    if any(s in low for s in ("connection closed", "target closed", "target page", "websocket",
                              "browser has been closed", "net::", "err_internet", "err_network",
                              "econnreset", "socket hang", "socket connection")):
        return "network", 90
    if "timed out" in low or "timeout" in low:
        return "timeout", 300
    return "error", 120


FAILURES_FILE = ROOT / "failures.jsonl"
MAX_AUTO_RETRIES = 2


def _headline(log: str) -> str:
    lines = [ln.strip() for ln in (log or "").splitlines() if ln.strip() and set(ln.strip()) != {"^"}]
    for ln in reversed(lines):
        if re.match(r"^[A-Za-z_][\w.]*(Error|Exception|Limit|Content)\b", ln):
            return ln[:300]
    return (lines[-1][:300] if lines else "(no output)")


def _log_failure(job: dict, acct: dict):
    rec = {"ts": round(time.time(), 1), "when": time.strftime("%Y-%m-%d %H:%M:%S"),
           "job": job["id"], "lane": job.get("lane"), "provider": job["provider"],
           "profile": acct["profile"], "kind": job.get("error_kind"),
           "error": (job.get("error") or "")[-800:], "log_tail": (job.get("log") or "")[-800:],
           "prompt": job["prompt"][:300], "out": job.get("rel"), "retries": job.get("retries", 0)}
    try:
        with open(FAILURES_FILE, "a") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError:
        pass


def _maybe_retry(job: dict):
    """Auto-retry an errored job on the best same-provider lane (prefer a different one)."""
    if job.get("no_retry") or job.get("error_kind") == "refusal":
        return None
    if job.get("retries", 0) >= MAX_AUTO_RETRIES:
        return None
    now = time.time()
    pool = [a for a in ACCOUNTS if a["provider"] == job["provider"]
            and HEALTH.get(a["id"], {}).get("until", 0) <= now
            and not (a["provider"] == "grok" and job["aspect"] == "landscape")]
    other = [a for a in pool if a["id"] != job["account"]]
    pick = other or pool
    if not pick:
        return None
    acct = min(pick, key=lambda a: ASSIGNED[a["id"]])
    new = {"id": uuid.uuid4().hex[:10], "prompt": job["prompt"], "aspect": job["aspect"],
           "out": job["out"], "rel": job["rel"], "account": acct["id"], "ref": job.get("ref"),
           "mode": job.get("mode"), "lane": f"{acct['id']} ({acct.get('label', '?')})",
           "provider": acct["provider"], "status": "queued", "submitted": time.time(),
           "retries": job.get("retries", 0) + 1, "retry_of": job["id"]}
    JOBS[new["id"]] = new
    EVENTS[new["id"]] = asyncio.Event()
    ASSIGNED[acct["id"]] += 1
    QUEUES[acct["id"]].put_nowait(new)
    job["status"], job["retried_as"] = "retried", new["id"]
    return new


# --- empirical timing ledger (ETA model survives restarts) -------------------
TIMINGS_FILE = ROOT / ".timings.json"
_TLOCK = threading.Lock()
try:
    TIMINGS = json.loads(TIMINGS_FILE.read_text())
except Exception:
    TIMINGS = {}
DEFAULT_EST = {"gemini": 260, "grok": 130, "chatgpt": 280}


def _record_timing(provider: str, secs: float):
    with _TLOCK:
        arr = TIMINGS.setdefault(provider, [])
        arr.append(round(secs, 1)); del arr[:-60]
        try:
            TIMINGS_FILE.write_text(json.dumps(TIMINGS))
        except OSError:
            pass


def _est(provider: str) -> float:
    arr = TIMINGS.get(provider) or []
    return float(statistics.median(arr[-20:])) if arr else DEFAULT_EST.get(provider, 240)


def _enrich(j: dict) -> dict:
    now = time.time(); out = dict(j); est = _est(j["provider"]); out["est_s"] = round(est, 1)
    if j["status"] == "running" and j.get("started"):
        el = now - j["started"]; out["elapsed_s"] = round(el, 1); out["eta_s"] = round(max(0.0, est - el), 1)
    elif j["status"] == "queued":
        ahead = 0.0
        for o in JOBS.values():
            if o["account"] != j["account"] or o["id"] == j["id"]:
                continue
            if o["status"] == "running" and o.get("started"):
                ahead += max(0.0, _est(o["provider"]) - (now - o["started"]))
            elif o["status"] == "queued" and o["submitted"] < j["submitted"]:
                ahead += _est(o["provider"])
        out["eta_s"] = round(ahead + est, 1)
    elif j.get("finished") and j.get("started"):
        out["duration_s"] = round(j["finished"] - j["started"], 1)
    return out


class GenRequest(BaseModel):
    prompt: str
    provider: Optional[str] = None
    account: Optional[str] = None
    aspect: str = "portrait"
    out: Optional[str] = None
    ref: Optional[str] = None
    mode: Optional[str] = None


class BatchRequest(BaseModel):
    jobs: List[GenRequest]


class ImageRequest(BaseModel):
    prompt: str
    aspect: str = "portrait"
    provider: Optional[str] = None
    out: Optional[str] = None
    attempts: int = 3


def _safe_out(rel: Optional[str], hint: str) -> pathlib.Path:
    if not rel:
        rel = f"{time.strftime('%Y%m%d-%H%M%S')}-{hint}-{uuid.uuid4().hex[:6]}.png"
    p = (OUT_DIR / rel).resolve()
    if OUT_DIR not in p.parents and p != OUT_DIR:
        raise HTTPException(400, f"out must stay inside {OUT_DIR}")
    return p.with_suffix(".png") if p.suffix.lower() != ".png" else p


def _clear_locks(profile: str):
    ud = STATE / profile
    for n in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        try:
            os.unlink(ud / n)
        except OSError:
            pass


def _build_cmd(acct: dict, job: dict):
    """Build the (cmd, env) that runs a local provider module as a subprocess."""
    prompt, aspect, out = job["prompt"], job["aspect"], job["out"]
    env = dict(os.environ); env.update(acct.get("env") or {})
    base = [sys.executable, "-m"]
    prof = acct["profile"]
    if acct["provider"] == "gemini":
        typed = prompt
        if not re.match(r"\s*(create|generate|make|draw)\b.*\bimage", prompt, re.I):
            typed = GEMINI_DIRECTIVE[aspect] + prompt
        env["BLLM_GEMINI_PROFILE"] = str(STATE / prof)
        cmd = base + ["providers.browser", typed, out, GEMINI_SIZE[aspect]]
        if job.get("ref"):
            cmd += ["--ref", job["ref"]]
        return cmd, env
    if acct["provider"] == "grok":
        cmd = base + ["providers.grok_browser", prompt, out, prof]
        if job.get("ref"):
            cmd += ["--ref", job["ref"]]
        return cmd, env
    cmd = base + ["providers.chatgpt", prompt, out, prof, CHATGPT_ASPECT[aspect]]
    if job.get("ref") or job.get("mode"):
        cmd.append(job.get("ref") or "-")
    if job.get("mode"):
        cmd.append(job["mode"])
    return cmd, env


def _run_job(acct: dict, job: dict):
    # The worker serializes this profile, so any live Chrome on it is an orphan from a
    # crashed run — it would make launch_persistent_context hang. Anchor the pattern so
    # ".../grok.com" doesn't also kill a live ".../grok.com-2".
    pat = re.escape(str(STATE / acct["profile"])) + r"(/| |$)"
    subprocess.run(["pkill", "-f", pat], capture_output=True)
    _clear_locks(acct["profile"])
    cmd, env = _build_cmd(acct, job)
    out = pathlib.Path(job["out"]) if job["out"] else None
    try:
        proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True,
                              timeout=TIMEOUT[acct["provider"]])
        job["log"] = (proc.stdout[-4000:] + "\n" + proc.stderr[-4000:]).strip()
    except subprocess.TimeoutExpired:
        # Kill the orphaned Chrome, then check the disk: a provider can write the image and
        # then hang at ctx.close() — the work is done, only the process is stuck.
        subprocess.run(["pkill", "-f", pat], capture_output=True)
        if out and out.exists() and out.stat().st_size >= 5000:
            job["log"] = "subprocess timed out AFTER writing the image (browser hung at close; killed)"
            return
        raise RuntimeError(f"lane timed out after {TIMEOUT[acct['provider']]}s (browser killed)")
    if not out or not out.exists() or out.stat().st_size < 5000:
        raise RuntimeError(f"no image written (exit {proc.returncode}): {_headline(job['log'])}")


async def _worker(acct: dict):
    q = QUEUES[acct["id"]]
    while True:
        job = await q.get()
        while not await asyncio.to_thread(_online):
            job["status"] = "waiting-net"; await asyncio.sleep(10)
        job.update(status="running", account=acct["id"], started=time.time())
        try:
            await asyncio.to_thread(_run_job, acct, job)
            job["status"] = "done"
        except Exception as e:  # noqa: BLE001 — job-level isolation
            job["status"], job["error"] = "error", str(e)[-600:]
        job["finished"] = time.time()
        if job["status"] == "done":
            _record_timing(acct["provider"], job["finished"] - job["started"])
        else:
            reason, cooldown = _classify_error(job.get("error", ""))
            job["error_kind"] = reason
            if reason == "offline":
                _log_failure(job, acct)
                while not await asyncio.to_thread(_online):
                    job["status"] = "waiting-net"; await asyncio.sleep(10)
                job.update(status="queued", error=None, error_kind=None)
                q.put_nowait(job); q.task_done(); continue
            if cooldown:
                HEALTH[acct["id"]] = {"until": time.time() + cooldown, "reason": reason}
            _log_failure(job, acct)
            if _maybe_retry(job):
                print(f"[retry] {job['id']} ({reason})", flush=True)
        ASSIGNED[acct["id"]] -= 1
        ev = EVENTS.get(job["id"])
        if ev:
            ev.set()
        q.task_done()


def _pick_account(req: GenRequest) -> dict:
    if req.account:
        acct = next((a for a in ACCOUNTS if a["id"] == req.account), None)
        if not acct:
            raise HTTPException(400, f"unknown account {req.account!r}")
        return acct
    pool = [a for a in ACCOUNTS if not req.provider or a["provider"] == req.provider]
    if not pool:
        raise HTTPException(400, f"unknown provider {req.provider!r}")
    if req.aspect == "landscape":
        pool = [a for a in pool if a["provider"] != "grok"] or pool
    if req.ref:
        pool = [a for a in pool if a["provider"] != "grok"] or pool
    now = time.time()
    healthy = [a for a in pool if HEALTH.get(a["id"], {}).get("until", 0) <= now]
    return min(healthy or pool, key=lambda a: ASSIGNED[a["id"]])


def _submit(req: GenRequest) -> dict:
    if req.aspect not in ("portrait", "square", "landscape"):
        raise HTTPException(400, "aspect must be portrait|square|landscape")
    acct = _pick_account(req)
    if acct["provider"] == "grok" and req.aspect == "landscape":
        raise HTTPException(400, "grok lane can't capture landscape; use gemini/chatgpt")
    out = _safe_out(req.out, acct["id"])
    out.parent.mkdir(parents=True, exist_ok=True)
    ref_s = None
    if req.ref:
        rp = pathlib.Path(req.ref)
        rp = rp if rp.is_absolute() else (ROOT / req.ref).resolve()
        if not rp.is_file():
            raise HTTPException(400, f"ref image not found: {req.ref}")
        ref_s = str(rp)
    job = {"id": uuid.uuid4().hex[:10], "prompt": req.prompt, "aspect": req.aspect,
           "out": str(out), "rel": str(out.relative_to(OUT_DIR)), "account": acct["id"],
           "ref": ref_s, "mode": req.mode, "lane": f"{acct['id']} ({acct.get('label', '?')})",
           "provider": acct["provider"], "status": "queued", "submitted": time.time()}
    JOBS[job["id"]] = job
    EVENTS[job["id"]] = asyncio.Event()
    ASSIGNED[acct["id"]] += 1
    QUEUES[acct["id"]].put_nowait(job)
    return _enrich(job)


@app.on_event("startup")
async def _start():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for a in ACCOUNTS:
        QUEUES[a["id"]] = asyncio.Queue()
        ASSIGNED[a["id"]] = 0
        asyncio.create_task(_worker(a))


@app.post("/generate")
def generate(req: GenRequest):
    return _submit(req)


@app.post("/batch")
def batch(req: BatchRequest):
    return [_submit(j) for j in req.jobs]


@app.post("/image")
async def image(req: ImageRequest):
    """Prompt in -> PNG bytes out. Handles lane choice, queueing, cooldowns and cross-lane failover."""
    tried: list = []
    last_err = "no usable lanes"
    for attempt in range(max(1, min(req.attempts, 5))):
        now = time.time()
        pool = [a for a in ACCOUNTS if a["id"] not in tried
                and not (a["provider"] == "grok" and req.aspect == "landscape")
                and HEALTH.get(a["id"], {}).get("until", 0) <= now]
        pref = [a for a in pool if a["provider"] == req.provider] or pool
        if not pref:
            break
        acct = min(pref, key=lambda a: (ASSIGNED[a["id"]], _est(a["provider"])))
        tried.append(acct["id"])
        rel = req.out or f"{time.strftime('%Y%m%d')}/{uuid.uuid4().hex[:10]}.png"
        sub = _submit(GenRequest(prompt=req.prompt, account=acct["id"], aspect=req.aspect, out=rel))
        JOBS[sub["id"]]["no_retry"] = True
        try:
            await asyncio.wait_for(EVENTS[sub["id"]].wait(), timeout=TIMEOUT[acct["provider"]] + 900)
        except asyncio.TimeoutError:
            last_err = f"{acct['id']}: internal wait timeout"; continue
        j = JOBS[sub["id"]]
        if j["status"] == "done":
            return FileResponse(j["out"], media_type="image/png", headers={
                "X-Job-Id": j["id"], "X-Lane": j["lane"], "X-File": j["rel"],
                "X-Duration-S": str(round(j["finished"] - j["started"], 1)), "X-Attempt": str(attempt + 1)})
        last_err = f"{acct['id']}: {j.get('error', 'unknown')[:200]}"
    raise HTTPException(502, f"all attempts failed (tried {tried}); last: {last_err}")


@app.get("/jobs")
def jobs():
    return [_enrich(j) for j in sorted(JOBS.values(), key=lambda j: j["submitted"], reverse=True)]


@app.get("/jobs/{job_id}")
def job(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "no such job")
    return _enrich(JOBS[job_id])


@app.get("/status")
def status():
    return {"online": NET["online"],
            "checked_ago_s": round(time.time() - NET["checked"], 1) if NET["checked"] else None}


@app.get("/failures")
def failures(n: int = 50):
    if not FAILURES_FILE.exists():
        return []
    out = []
    for ln in reversed(FAILURES_FILE.read_text().splitlines()[-n:]):
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


@app.get("/accounts")
def accounts():
    now = time.time(); out = []
    for a in ACCOUNTS:
        h = HEALTH.get(a["id"]); active = bool(h and h["until"] > now)
        out.append({k: v for k, v in a.items() if k != "env"} | {
            "pending": ASSIGNED.get(a["id"], 0), "est_s": _est(a["provider"]),
            "cooldown": (h["reason"] if active else None),
            "cooldown_left_s": (round(h["until"] - now) if active else 0),
            "needs_relogin": (active and h["reason"] == "signed-out")})
    return out


@app.get("/files/{rel:path}")
def files(rel: str):
    p = (OUT_DIR / rel).resolve()
    if (OUT_DIR not in p.parents) or not p.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(p, headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/", response_class=HTMLResponse)
def home():
    return """<!doctype html><meta charset='utf-8'><title>browser-llm</title>
<style>body{font:14px/1.4 -apple-system,sans-serif;background:#111;color:#eee;margin:24px}
h1{margin:0 0 12px}table{border-collapse:collapse;width:100%}td,th{padding:3px 10px;border-bottom:1px solid #333;font-size:12px;text-align:left;vertical-align:top}
.done{color:#7f7}.error{color:#f77}.running{color:#ff7}.queued{color:#aaa}.retried{color:#777}
.bar{height:4px;background:#333;border-radius:2px;margin-top:3px;min-width:90px}.bar>i{display:block;height:4px;background:#ff7;border-radius:2px}
.num{font-variant-numeric:tabular-nums;white-space:nowrap}</style>
<h1>browser-llm — jobs</h1><div id='jobs'></div>
<script>
let jobs=[],fetchedAt=0,sig='';
const fmt=s=>{if(s==null||isNaN(s))return'';s=Math.max(0,Math.round(s));return Math.floor(s/60)+':'+String(s%60).padStart(2,'0');};
async function tick(){try{const t=await(await fetch('/jobs')).text();if(t===sig)return;sig=t;jobs=JSON.parse(t);fetchedAt=Date.now()/1000;render();}catch(e){}}
function render(){const now=Date.now()/1000,drift=now-fetchedAt;
 const rows=jobs.slice(0,60).map(j=>{let el=null,eta=null,prog='';
  if(j.status==='running'){el=(j.elapsed_s||0)+drift;eta=Math.max(0,(j.eta_s||0)-drift);const p=Math.min(100,100*el/Math.max(1,j.est_s));prog=`<div class='bar'><i style='width:${p}%'></i></div>`;}
  else if(j.status==='queued'){eta=Math.max(0,(j.eta_s||0)-drift);}else{el=j.duration_s;}
  const st=j.status+(j.retries?` (retry ${j.retries})`:'')+(j.retried_as?' →':'');
  const err=(j.error||'').replace(/"/g,"'");
  return `<tr><td class='${j.status}'>${st}</td><td>${j.lane||j.account}</td><td class='num'>${fmt(el)}${prog}</td>`+
   `<td class='num'>${eta!=null?'~'+fmt(eta):''}</td><td>${j.rel||''}</td><td>${(j.prompt||'').slice(0,70)}</td>`+
   `<td class='error' title="${err.slice(0,600)}">${err.slice(0,90)}</td></tr>`;}).join('');
 document.getElementById('jobs').innerHTML=jobs.length?`<table><tr><th>status</th><th>lane</th><th>elapsed</th><th>eta</th><th>file</th><th>prompt</th><th>error</th></tr>${rows}</table>`:'(no jobs yet)';}
tick();setInterval(()=>{if(jobs.some(j=>j.status==='running'||j.status==='queued'))render();},1000);setInterval(tick,4000);
</script>"""


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=PORT)
