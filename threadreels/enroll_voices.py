#!/usr/bin/env python3
"""Voice enrollment — record reference takes for TTS cloning, in the browser.

    python3 tools/enroll_voices.py          # -> http://localhost:8377

Teleprompter shows the reference script (vo/r1a.txt). Record, listen back, keep or
retake. Kept takes are converted to 24 kHz mono WAV in vo/reference/<name>/take-N.wav
with a meta.json (who, when, duration, STT transcript) — the transcript is fetched from
the local STT service so "did I read it properly" is answered on the page, not by ear.

Mic capture needs a secure context, which localhost is; that is why this is a server
and not a static file. Anyone on this machine can enroll — the point is a LIBRARY of
voices (you, family, guests) any of which can anchor CSM/F5 narration.
"""
import json
import re
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "vo" / "reference"
SCRIPTS = ["r1a", "r1b", "r1c", "r2-enthroned", "part2-silence", "part3-break"]

def script_text(sid):
    sid = sid if sid in SCRIPTS else SCRIPTS[0]
    return (ROOT / "vo" / f"{sid}.txt").read_text().strip()
PORT = 8377
STT = "http://127.0.0.1:5095/v1/audio/transcriptions"

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Voice enrollment</title><style>
:root{--bg:#0d1117;--fg:#e6edf3;--dim:#8b949e;--line:#21262d;--card:#161b22;--amber:#d98a3a;--ok:#3fb950;--bad:#f85149}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:17px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
.wrap{max-width:760px;margin:0 auto;padding:40px 20px 100px}
h1{font-size:1.5rem;margin:0 0 4px}.sub{color:var(--dim);margin:0 0 24px;font-size:.9rem}
input{background:var(--card);border:1px solid var(--line);color:var(--fg);border-radius:8px;
padding:10px 14px;font-size:1rem;width:260px}
.script{background:var(--card);border:1px solid var(--line);border-radius:12px;
padding:26px 30px;margin:18px 0;font-size:1.35rem;line-height:1.9;color:#dbe4ee}
.controls{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:18px 0}
button{border:0;border-radius:10px;padding:14px 26px;font-size:1.05rem;cursor:pointer;font-weight:600}
#rec{background:var(--amber);color:#12161c}#rec.live{background:var(--bad);color:#fff}
#keep{background:var(--ok);color:#04140a;display:none}
#retake{background:var(--line);color:var(--fg);display:none}
.timer{font-family:ui-monospace,monospace;font-size:1.2rem;color:var(--dim)}
audio{width:100%;margin-top:10px;display:none}
.hint{color:var(--dim);font-size:.85rem}
.take{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 16px;margin:10px 0}
.take b{color:var(--amber)}.tx{color:var(--dim);font-size:.82rem;margin-top:6px}
.match{font-size:.78rem;padding:2px 9px;border-radius:20px;border:1px solid var(--ok);color:var(--ok);margin-left:8px}
.match.low{border-color:var(--bad);color:var(--bad)}
</style></head><body><div class="wrap">
<h1>Voice enrollment</h1>
<p class="sub">Quiet room · no music · ~20 cm from the mic · tell the story, don't perform it.</p>
<label>Name&nbsp; <input id="name" placeholder="who is this voice?"></label>
&nbsp;&nbsp;<label>Script&nbsp; <select id="scriptSel" style="background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:10px"></select></label>
<div class="script" id="scriptBox">loading…</div>
<div class="controls">
  <button id="rec">● Record</button>
  <span class="timer" id="timer">0.0s</span>
  <button id="keep">✓ Keep this take</button>
  <button id="retake">↻ Retake</button>
</div>
<audio id="play" controls></audio>
<p class="hint">After you stop, listen back. Keep it and the transcript check runs automatically —
green means the machine heard the script in your reading.</p>
<h3 style="margin-top:34px">Saved takes</h3><div id="takes"></div>
<script>
let mr, chunks=[], blob=null, t0=0, tick=null;
const $=id=>document.getElementById(id);
let SCRIPTS=[];
async function loadScripts(){
  SCRIPTS = await (await fetch('/scripts')).json();
  const sel=$('scriptSel');
  sel.innerHTML = SCRIPTS.map(s=>`<option value="${s.id}">${s.id}</option>`).join('');
  sel.onchange = ()=>{ $('scriptBox').textContent = SCRIPTS.find(x=>x.id===sel.value).text; };
  sel.onchange();
}
loadScripts();
async function refresh(){
  const r=await fetch('/takes'); const list=await r.json();
  $('takes').innerHTML = list.map(t=>`<div class="take"><b>${t.person}</b> · ${t.script||'r1a'} · take ${t.n} ·
    ${t.dur}s ${t.match!=null?`<span class="match ${t.match<0.8?'low':''}">${Math.round(t.match*100)}% match</span>`:''}
    <div class="tx">${t.transcript||''}</div></div>`).join('') || '<p class="hint">none yet</p>';
}
$('rec').onclick = async ()=>{
  if(mr && mr.state==='recording'){ mr.stop(); return; }
  const stream = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:false,noiseSuppression:false}});
  chunks=[]; mr = new MediaRecorder(stream);
  mr.ondataavailable = e=>chunks.push(e.data);
  mr.onstop = ()=>{
    stream.getTracks().forEach(t=>t.stop());
    blob = new Blob(chunks,{type:mr.mimeType});
    $('play').src = URL.createObjectURL(blob); $('play').style.display='block';
    $('keep').style.display='inline-block'; $('retake').style.display='inline-block';
    $('rec').textContent='● Record'; $('rec').classList.remove('live'); clearInterval(tick);
  };
  mr.start(); t0=Date.now();
  $('rec').textContent='■ Stop'; $('rec').classList.add('live');
  $('keep').style.display='none'; $('retake').style.display='none'; $('play').style.display='none';
  tick=setInterval(()=>$('timer').textContent=((Date.now()-t0)/1000).toFixed(1)+'s',100);
};
$('retake').onclick=()=>{ blob=null; $('play').style.display='none';
  $('keep').style.display='none'; $('retake').style.display='none'; $('timer').textContent='0.0s'; };
$('keep').onclick=async ()=>{
  const name=$('name').value.trim(); if(!name){alert('name first');return;}
  $('keep').disabled=true; $('keep').textContent='saving + checking…';
  const r=await fetch('/save?person='+encodeURIComponent(name)+'&script='+$('scriptSel').value,{method:'POST',body:blob});
  const j=await r.json();
  $('keep').disabled=false; $('keep').textContent='✓ Keep this take';
  $('retake').click(); await refresh();
  if(j.match!=null && j.match<0.8) alert('Low transcript match ('+Math.round(j.match*100)+'%). Maybe retake — check mic distance / noise.');
};
refresh();
</script></div></body></html>"""


def slug(s):
    return re.sub(r"[^a-z0-9-]", "", s.lower().replace(" ", "-"))[:40] or "unnamed"


def stt(path):
    try:
        r = subprocess.run(["curl", "-s", "-m", "120", "-X", "POST", STT,
                            "-F", f"file=@{path}", "-F", "model=whisper-1"],
                           capture_output=True, text=True, timeout=130)
        return json.loads(r.stdout).get("text", "").strip()
    except Exception:
        return ""


def word_match(a, b):
    """Fraction of script words found in the transcript, order-insensitive; rough but honest."""
    norm = lambda s: re.findall(r"[a-z']+", s.lower())
    A, B = norm(a), set(norm(b))
    return round(sum(1 for w in A if w in B) / max(1, len(A)), 3)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/scripts"):
            return self._json([{"id": x, "text": script_text(x)} for x in SCRIPTS])
        if self.path.startswith("/takes"):
            out = []
            for meta in sorted(REF.glob("*/*take-*.json")):
                try:
                    out.append(json.loads(meta.read_text()))
                except Exception:
                    pass
            return self._json(sorted(out, key=lambda t: t.get("saved", ""), reverse=True))
        body = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if not self.path.startswith("/save"):
            return self._json({"err": "unknown"}, 404)
        person = slug(re.search(r"person=([^&]+)", self.path).group(1)
                      .replace("%20", " ") if "person=" in self.path else "unnamed")
        sid_m = re.search(r"script=([a-z0-9-]+)", self.path)
        sid = sid_m.group(1) if sid_m else "r1a"
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n)
        pdir = REF / person
        pdir.mkdir(parents=True, exist_ok=True)
        idx = len(list(pdir.glob(f"{sid}-take-*.wav"))) + 1
        tmp = pdir / f"{sid}-take-{idx}.webm"
        wav = pdir / f"{sid}-take-{idx}.wav"
        tmp.write_bytes(raw)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp),
                        "-ar", "24000", "-ac", "1", str(wav)], capture_output=True)
        tmp.unlink(missing_ok=True)
        dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "csv=p=0", str(wav)], capture_output=True, text=True).stdout.strip()
        transcript = stt(wav)
        meta = {"person": person, "script": sid, "n": idx, "file": str(wav.relative_to(ROOT)),
                "dur": f"{float(dur or 0):.1f}", "saved": time.strftime("%F %T"),
                "transcript": transcript,
                "match": word_match(script_text(sid), transcript) if transcript else None}
        (pdir / f"{sid}-take-{idx}.json").write_text(json.dumps(meta, indent=2))
        self._json(meta)


if __name__ == "__main__":
    REF.mkdir(parents=True, exist_ok=True)
    print(f"voice enrollment -> http://localhost:{PORT}   (takes land in {REF})")
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
