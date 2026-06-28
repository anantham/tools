#!/usr/bin/env python3
"""render.py — render a whole storyboard by driving a running browser-llm server.

  python render.py storyboard.json          # -> ./out/<panel.out>.png for every panel

Reads a manifest (see manifest.schema.md), submits each panel to browser-llm, monitors by
OUTPUT FILE (not job status — a lane often reports done only once the file lands), downloads
finished PNGs into ./out/, and re-fires anything missing each round (dropping the reference
image on the final round, since ref-uploads are the flakiest step). Start browser-llm first.

Env: BROWSER_LLM_URL (default http://localhost:8777) · COMIC_OUT (default ./out)
"""
import json, os, sys, time, urllib.request, urllib.error, pathlib

SERVER = os.environ.get("BROWSER_LLM_URL", "http://localhost:8777").rstrip("/")
OUT = pathlib.Path(os.environ.get("COMIC_OUT", "out"))
ROUNDS = 4
ROUND_TIMEOUT = 1500


def load_panels(path):
    d = json.loads(pathlib.Path(path).read_text())
    panels = d.get("panels", d) if isinstance(d, dict) else d
    for p in panels:
        if not p.get("prompt") or not p.get("out"):
            raise SystemExit(f"panel missing prompt/out: {p.get('id', p)}")
    return panels


def have(panel):
    f = OUT / panel["out"]
    return f.exists() and f.stat().st_size > 50000


def fetch(rel):
    """Pull a finished image off the server; returns bytes or None if not ready."""
    try:
        return urllib.request.urlopen(f"{SERVER}/files/{rel}", timeout=60).read()
    except urllib.error.HTTPError:
        return None
    except Exception:
        return None


def submit(panels, drop_ref=False):
    jobs = []
    for p in panels:
        j = {"prompt": p["prompt"], "aspect": p.get("aspect", "portrait"), "out": p["out"]}
        if p.get("account"):
            j["account"] = p["account"]
        elif p.get("provider"):
            j["provider"] = p["provider"]
        if p.get("ref") and not drop_ref:
            j["ref"] = p["ref"]
        if p.get("mode"):
            j["mode"] = p["mode"]
        jobs.append(j)
    body = json.dumps({"jobs": jobs}).encode()
    req = urllib.request.Request(f"{SERVER}/batch", data=body, headers={"content-type": "application/json"})
    urllib.request.urlopen(req, timeout=120).read()


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: python render.py <storyboard.json>")
    panels = load_panels(sys.argv[1])
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"{len(panels)} panels -> {OUT}/  (server {SERVER})", flush=True)
    for rnd in range(ROUNDS):
        missing = [p for p in panels if not have(p)]
        if not missing:
            break
        submit(missing, drop_ref=(rnd >= 3))
        print(f"[round {rnd}] fired {len(missing)} (drop_ref={rnd >= 3}) — polling…", flush=True)
        t0 = time.time()
        while time.time() - t0 < ROUND_TIMEOUT:
            time.sleep(12)
            for p in missing:
                if not have(p):
                    b = fetch(p["out"])
                    if b and len(b) > 50000:
                        (OUT / p["out"]).parent.mkdir(parents=True, exist_ok=True)
                        (OUT / p["out"]).write_bytes(b)
            if all(have(p) for p in missing):
                break
        print(f"[round {rnd}] {sum(have(p) for p in panels)}/{len(panels)} present", flush=True)
    done = sum(have(p) for p in panels)
    print(f"\nDONE: {done}/{len(panels)} rendered into {OUT}/")
    for p in panels:
        if not have(p):
            print("  MISSING:", p.get("id", p["out"]))


if __name__ == "__main__":
    main()
