#!/usr/bin/env python3
"""board.py — a storyboard manifest + rendered images -> one scrollable review page.

  python board.py storyboard.json            # -> board.html

Groups panels by `page`, embeds each rendered image (from ./out/), shows its title, the
caption (the lettering to set in layout), and the director's note; click any image to zoom.
Missing renders show as 'not drawn yet'. Re-run any time to refresh.

Env: COMIC_OUT (default ./out)
"""
import base64, io, json, os, sys, html, pathlib
from PIL import Image

OUT = pathlib.Path(os.environ.get("COMIC_OUT", "out"))


def esc(s): return html.escape(str(s or ""))


def uri(rel, maxw=560):
    p = OUT / rel
    if not p.exists() or p.stat().st_size < 20000:
        return None
    try:
        im = Image.open(p).convert("RGB"); w, h = im.size
        if w > maxw:
            im = im.resize((maxw, round(h * maxw / w)), Image.LANCZOS)
        b = io.BytesIO(); im.save(b, "JPEG", quality=80)
        return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
    except Exception:
        return None


def card(p):
    u = uri(p["out"])
    pic = f'<img class="zoom" src="{u}">' if u else '<div class="miss">not drawn yet</div>'
    title = esc(p.get("title") or p.get("id") or p["out"])
    note = f'<div class="see">{esc(p["note"])}</div>' if p.get("note") else ""
    cap = ""
    if p.get("caption"):
        mono = p["caption"].lstrip().lower().startswith(("machine", "ui", "screen"))
        cls = "cap mono" if mono else "cap"
        cap = f'<div class="{cls}">{esc(p["caption"])}</div>'
    return f'<div class="card"><div class="ct">{title}</div>{pic}{note}{cap}</div>'


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: python board.py <storyboard.json>")
    d = json.loads(pathlib.Path(sys.argv[1]).read_text())
    panels = d.get("panels", d) if isinstance(d, dict) else d
    title = (d.get("title") if isinstance(d, dict) else None) or "storyboard"
    pages, order, heading = {}, [], {}
    for p in panels:
        key = str(p.get("page") or p.get("section") or "panels")
        if key not in pages:
            pages[key] = []; order.append(key)
            heading[key] = p.get("section") or (f"Page {p['page']}" if p.get("page") else "panels")
        pages[key].append(p)
    body = ""
    for key in order:
        cards = "".join(card(p) for p in pages[key])
        body += f'<div class="phead">{esc(heading[key])}</div><div class="grid">{cards}</div>'
    doc = f"""<!doctype html><meta charset=utf-8><title>{esc(title)}</title><style>
*{{box-sizing:border-box}}body{{background:#15120e;color:#eadfce;font:15px/1.5 -apple-system,Segoe UI,sans-serif;margin:0;padding:0 0 80px}}
header{{position:sticky;top:0;background:#0e0c09;border-bottom:1px solid #3a3026;padding:11px 20px;z-index:20}}
h1{{font:600 19px Georgia,serif;color:#f0c97a;margin:0}}
.phead{{font:600 15px Georgia,serif;color:#e8d6ae;margin:22px 20px 6px;border-bottom:1px solid #3a3026;padding-bottom:5px}}
.grid{{display:flex;flex-wrap:wrap;gap:12px;margin:0 20px}}
.card{{flex:0 0 270px;max-width:270px;background:#1b1610;border:1px solid #332a20;border-radius:8px;padding:9px}}
.ct{{font:600 12px sans-serif;color:#d8a85a;margin-bottom:5px}}
.card img{{width:100%;border-radius:5px;display:block;cursor:zoom-in;background:#0e0c09}}
.miss{{height:150px;display:flex;align-items:center;justify-content:center;color:#6b5f4c;border:1px dashed #4a4030;border-radius:5px;font-size:12px}}
.see{{font-size:12px;color:#b8ab94;margin-top:6px;font-style:italic}}
.cap{{font-size:12px;color:#cdbfa6;background:#13100c;border:1px solid #2c2418;border-radius:4px;padding:5px 7px;margin-top:6px;font-family:Georgia,serif}}
.cap.mono{{color:#c4dec9;background:#15191c;border-color:#3a443e;font-family:ui-monospace,Menlo,monospace}}
#lb{{position:fixed;inset:0;background:#000d;display:none;align-items:center;justify-content:center;cursor:zoom-out;z-index:50}}#lb img{{max-width:95vw;max-height:95vh;border-radius:4px}}
</style>
<header><h1>{esc(title)}</h1></header>
{body}
<div id="lb"><img id="lbi"></div>
<script>document.addEventListener('click',e=>{{if(e.target.classList.contains('zoom')){{document.getElementById('lbi').src=e.target.src;document.getElementById('lb').style.display='flex';}}else if(e.target.closest('#lb'))document.getElementById('lb').style.display='none';}});</script>"""
    pathlib.Path("board.html").write_text(doc, encoding="utf-8")
    print(f"wrote board.html ({len(doc)//1024} KB, {len(panels)} panels)")


if __name__ == "__main__":
    main()
