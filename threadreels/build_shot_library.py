#!/usr/bin/env python3
"""Build shots.html — every frame of footage you own, browsable, with timecodes.

    python3 tools/build_shot_library.py

There are no failed takes, only passages. A clip that ends on a glowing portal still
holds the best Saccheri quadrilateral in the archive; a clip whose second half drifts
still has four good seconds at the front. This page exists so a passage can be found and
cited — "reel03-saccheri 4.2-6.8s" — instead of a whole clip being written off by its
worst moment.

Each clip gets a dense contact sheet at a fixed interval, with the timecode of every
frame printed under the strip, so an in/out point can be read straight off the page and
handed to tools/build_sequence.py.
"""
import html
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
SHEETS = ROOT / "raw" / "sheets"
OUT = ROOT / "shots.html"

COLS, ROWS = 8, 2          # 16 frames per clip
THUMB_W = 150

# What each clip is actually good for. Written from having watched them; the point of the
# page is that this is per-PASSAGE, not per-clip.
NOTES = {
    "reel01-hook": "Benchmark prompt, 8/8. Clean pale-blue postulate glyphs on black; correct on-screen text (EUCLID — c. 300 BCE, 2,000 YEARS). Best legible typography in the archive.",
    "reel01-euclid": "Euclid at the drafting board, four glyphs, amber transversal from ~6.5s. Geometry overlays the face rather than sitting beside it.",
    "reel01-measurement": "NEW. Surveyed field from above with ropes and pegs (0–2.5s) — the only real surveying footage. Four constructions inside marked cells ~4–5.5s. Amber leaving frame 6.5–9.6s.",
    "reel02-failed-proofs": "Icosahedron instead of the transversal, no loop, invented end card. But frames 2–5s carry usable engraved manuscript textures.",
    "reel02-failed-proofs-b": "Same prompt, cleaner ending, opens on an Iranian banknote. Middle third has Persian manuscript plates worth cutting.",
    "reel02-loop-v2": "The closed pale-blue proof ring around the amber fifth, plus a correct THE FIFTH KEPT RETURNING card. Ring is strongest ~6–9s.",
    "reel03-saccheri": "BEST Saccheri quadrilateral in the archive, base right angles marked, ~2–6s. Ends on a glowing portal — cut before ~7s.",
    "reel03-saccheri-b": "Clean quadrilateral and angle work in the middle. Ends on a purple lightning portal onto an alien moonscape — unusable after ~7s.",
    "reel03-refusal": "NEW. Candlelit desk, page filling with pale-blue figures 2–9.6s. No blank at the foot (the model fills space). An unrequested amber figure appears ~6s.",
    "reel04-lobachevsky-bolyai": "Engraved portrait plates render cleanly; pencil-of-lines hyperbolic pattern. Doorway is a glowing blue rectangle — avoid the threshold moments.",
    "reel04-silences": "NEW. Gauss plate from the Jensen reference; portfolio open with hyperbolic sheets 3–6.5s; ribbon closing ~8s; fine blue lines at the seams of the shut case 9–10s. That last second is the whole beat.",
    "reel05-beltrami": "Disk model with geodesics AND red fracture cracks — generated before that image was even designed. Reproduces the handwritten Beltrami signature correctly (it was in the ref).",
    "reel05-unheard": "NEW. Closed portfolio + open journal on one desk. Pencil of lines rising from the page 3–8s, everything fading to nothing by 9.6s.",
    "reel06-defiance": "NEW. First 4s are exactly right — Farkas plate beside an identical EMPTY frame. After ~5s it drifts to a portrait on tiled wallpaper. Cut at 4s.",
    "reel07-veto": "NEW. Euclidean grid, amber circle, true Poincaré tiling inside it, branching fracture crossing both geometries 7.5–9.6s. The strongest single image in the project.",
    "reel07-veto-seedance": "seedance-2.0, $5.10, 15s 1080p. Ignored the style block — light blue graph paper, solid orange disc, crack as a straight red line. Kept as the cross-model comparison.",
    "clip01-gemini-3": "Unqualified 'photoreal' became live-action drama. Redeemed: the compass-hands open the 'Euclid gathered' bridge in Part I.",
    "reel01a-flood": "NEW. Silt floodwater eating a curved bite from a green field; pegged rope progressively re-stakes the shrunken boundary; knotted cord in the close frames. The Sesostris story shot.",
    "reel01b-demonstrations": "NEW. Overhead 2x2 of rope demonstrations on dark earth — line between pegs / rope running out of its plot / scribed circle / squared crossings. Wide shot doubles as 'divided the land into equal plots'. Quadrants cut into the four derived rule-clips.",
    "demo-rule1-line": "DERIVED (TL quadrant). One taut rope between two pegs = postulate 1.",
    "demo-rule2-extend": "DERIVED (TR quadrant). The rope running out over the plot edge = postulate 2.",
    "demo-rule3-circle": "DERIVED (BL quadrant). Circle groove scribed around the centre peg = postulate 3.",
    "demo-rule4-angles": "DERIVED (BR quadrant, early window before the X diagonals). Squared crossings = postulate 4.",
}


def probe(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(p)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def sheet(clip, dest, n):
    """Contact sheet of n evenly spaced frames. Returns the timecode of each."""
    dur = probe(clip)
    if dur <= 0:
        return []
    times = [dur * (i + 0.5) / n for i in range(n)]
    sel = "+".join(f"gte(t\\,{t:.3f})*lt(prev_t\\,{t:.3f})" for t in times)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-vf",
         f"select='{sel}',scale={THUMB_W}:-1,tile={COLS}x{ROWS}", "-frames:v", "1",
         "-q:v", "4", str(dest)],
        capture_output=True, text=True,
    )
    return times


def main():
    SHEETS.mkdir(parents=True, exist_ok=True)
    clips = sorted(RAW.glob("*.mp4")) + sorted((RAW / "derived").glob("*.mp4"))
    cards = []
    for clip in clips:
        stem = clip.stem
        dest = SHEETS / f"{stem}.jpg"
        times = sheet(clip, dest, COLS * ROWS)
        if not times:
            continue
        dur = probe(clip)
        tc = "".join(f'<span class="tc">{t:.1f}</span>' for t in times[:COLS])
        tc2 = "".join(f'<span class="tc">{t:.1f}</span>' for t in times[COLS:])
        note = NOTES.get(stem, "")
        cards.append(
            f'<article class="clip"><h3>{html.escape(stem)}'
            f'<span class="dur">{dur:.2f}s</span></h3>'
            + (f'<p class="note">{html.escape(note)}</p>' if note else "")
            + f'<img src="raw/sheets/{html.escape(dest.name)}" alt="">'
            f'<div class="tcrow">{tc}</div><div class="tcrow">{tc2}</div>'
            f'<video controls preload="none" src="raw/{html.escape(str(clip.relative_to(RAW)))}"></video>'
            '</article>'
        )

    css = """
:root{--bg:#0d1117;--fg:#e6edf3;--dim:#8b949e;--line:#21262d;--card:#161b22;--amber:#d98a3a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:16px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif}
.wrap{max-width:1320px;margin:0 auto;padding:44px 20px 110px}
h1{font-size:1.8rem;margin:0 0 6px}.sub{color:var(--dim);margin:0 0 6px}
.lede{color:var(--dim);font-size:.9rem;max-width:70ch;margin:0 0 28px}
.clip{background:var(--card);border:1px solid var(--line);border-radius:12px;
padding:18px;margin:16px 0}
.clip h3{margin:0 0 6px;font-size:1rem;font-family:ui-monospace,monospace;
display:flex;gap:12px;align-items:baseline}
.dur{margin-left:auto;color:var(--dim);font-size:.8rem}
.note{font-size:.87rem;color:#c9d1d9;margin:0 0 12px}
.clip img{width:100%;border-radius:8px;display:block}
.tcrow{display:grid;grid-template-columns:repeat(8,1fr);margin-top:2px}
.tc{font-family:ui-monospace,monospace;font-size:.62rem;color:var(--dim);text-align:center}
video{width:100%;max-width:300px;border-radius:8px;background:#000;margin-top:12px;display:block}
@media(max-width:700px){.tc{font-size:.5rem}}
"""
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Shot library</title><style>{css}</style></head><body><div class="wrap">
<h1>Shot library</h1>
<p class="sub">{len(cards)} clips · every frame you own</p>
<p class="lede">There are no failed takes, only passages. Timecodes under each strip are
seconds into that clip — read an in/out point straight off the page and cite it as
<code>clip in-out</code>. The notes say what each clip is good <em>for</em>, and where it
stops being good.</p>
{''.join(cards)}
</div></body></html>"""
    OUT.write_text(doc)
    print(f"wrote {OUT} — {len(cards)} clips, {COLS * ROWS} frames each")


if __name__ == "__main__":
    main()
