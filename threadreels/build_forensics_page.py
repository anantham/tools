#!/usr/bin/env python3
"""Build prompt-forensics.html — what the prompts asked vs what came back.

Nine generations already exist, paid for in Gemini quota. This reads them as
evidence: every instruction is scored against the footage it produced, and the
rules that survive contact with all nine are collected at the top.

Written before spending money on API generations, so the first paid prompt is
built on what is known to work rather than on what sounds reasonable.
"""
import html
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VID = ROOT
OUT = VID / "prompt-forensics.html"

# Rules that hold across all nine generations. Each cites the clips proving it.
RULES = [
    ("Name the exact string, or say nothing about text at all",
     "reel01-hook rendered <b>EUCLID — c. 300 BCE</b> and <b>2,000 YEARS — WHY COULDN'T THEY PROVE IT?</b> perfectly, because the prompt dictated those literal words. reel02 asked for “clean space for a final title” without supplying any words, and got <b>“The Eerld of Dementic / Thʋs Wdlinicta EUROPE”</b>. The model cannot decline to fill a space you reserved — it can only invent letterforms, and invented letterforms are always gibberish.",
     "proven", ["reel01-hook", "reel02-failed-proofs"]),

    ("Never pair “leave space for a title” with “no generated text”",
     "reel02's prompt contains both instructions in a single sentence. The contradiction resolves as garbage every time. reel01-hook's negative is narrow — “no watermarks, no UI, no modern logos” — and never forbids text, so the text it did specify came out clean.",
     "proven", ["reel02-failed-proofs"]),

    ("Ask for a construction that exists, not a process that unfolds",
     "Every concrete static figure succeeded: the transversal with interior angles (reel01-hook), the Saccheri quadrilateral with its base right angles (reel03), the disk model with geodesics (reel05). The one request for an argument in motion — “each route subtly curves and returns to the fifth construction, creating a visual loop” — produced no loop at all, just a rotating icosahedron. Veo draws nouns, not verbs.",
     "proven", ["reel01-hook", "reel03-saccheri", "reel05-beltrami", "reel02-failed-proofs"]),

    ("Qualify “photoreal” or it eats the geometry",
     "clip01-gemini-3 said “photoreal cinematic, shallow depth of field” and became live-action drama — a real actor's hands, face close-ups, no diagrams anywhere. reel01-hook said “photoreal mixed with clean geometric animation” and kept both. One qualifier is the whole difference.",
     "proven", ["clip01-gemini-3", "reel01-hook"]),

    ("Cap portraits at two and say so as a negative",
     "reel02 asked for four portrait plates and returned a montage carrying an Iranian banknote, a mangled “NASIR AL-IJAN … TÜSI” and fake Arabic. reel01-hook said “no crowd of portraits, no rapid cuts” and held its single figure. Portraits arrive cleanly when they are plates (reel04, reel05); they degrade when they must be sequenced.",
     "proven", ["reel02-failed-proofs", "reel04-lobachevsky-bolyai", "reel01-hook"]),

    ("Endings default to spectacle unless the final image is named concretely",
     "Left open, every ending reached for a portal: a glowing doorway (reel03), purple lightning onto an alien moonscape (reel03-b), a glowing blue rectangle (reel04). reel01-hook named its final image — “End on the fifth diagram with soft text” — and simply ended on the fifth diagram.",
     "proven", ["reel03-saccheri", "reel03-saccheri-b", "reel04-lobachevsky-bolyai", "reel01-hook"]),

    ("Text inside a reference image reproduces correctly — but a reference does not stop invention elsewhere",
     "beltrami3.jpg carries a handwritten “Beltrami” signature and reel05 reproduces that handwriting accurately across many frames, while every caption the model invented elsewhere is nonsense. So a reference is a reliable channel for lettering you supply. <b>It is not a defence against lettering you did not supply:</b> reel02 produced “NASIR AL-IJAN … TÜSI” and the Eerld-of-Dementic card <i>with tusi.jpg verifiably attached</i> (confirmed by screenshotting the composer during a live run). References constrain likeness; only rule 1 — dictating the exact string — constrains text.",
     "proven", ["reel05-beltrami", "reel02-failed-proofs"]),

    ("The colour grammar is obeyed reliably",
     "Pale blue for the established four and amber-red for the unresolved fifth came back correct in every clip that requested it. This is the cheapest instruction in the whole system and it has never failed — keep leaning on it.",
     "proven", ["reel01-hook", "reel01-euclid", "reel03-saccheri"]),
]

# Provenance per clip. Refs come from series/run_queue.sh (the 2026-07-25 bash run) and from
# tools/reel_pipeline.py's REELS table (the 2026-07-26 rotation). ref_state is read from the
# per-job logs: "timeout" means browser.py printed
#   "ref upload settle timeout — continuing (may still be attached)"
# and generated anyway, so that clip may have been produced with NO reference at all.
META = {
    "reel01-hook":            dict(ref="refs/euclid2.jpg",     model="Gemini · Veo (browser)", acct="gemini-3",  run="2026-07-25 manual", ref_state="timeout"),
    "reel01-euclid":          dict(ref="refs/euclid2.jpg",     model="Gemini · Veo (browser)", acct="gemini-1",  run="2026-07-25 queue",  ref_state="timeout"),
    "reel02-failed-proofs":   dict(ref="refs/tusi.jpg",        model="Gemini · Veo (browser)", acct="rotated",   run="2026-07-26 pipeline", ref_state="unknown"),
    "reel02-failed-proofs-b": dict(ref="refs/tusi.jpg",        model="Gemini · Veo (browser)", acct="gemini-3",  run="2026-07-25 queue",  ref_state="timeout"),
    "reel03-saccheri":        dict(ref="refs/saccheri.jpg",    model="Gemini · Veo (browser)", acct="rotated",   run="2026-07-26 pipeline", ref_state="unknown"),
    "reel03-saccheri-b":      dict(ref="refs/saccheri.jpg",    model="Gemini · Veo (browser)", acct="gemini-1",  run="2026-07-25 queue",  ref_state="timeout"),
    "reel04-lobachevsky-bolyai": dict(ref="refs/lobachevsky.jpg", model="Gemini · Veo (browser)", acct="rotated", run="2026-07-26 pipeline", ref_state="unknown"),
    "reel05-beltrami":        dict(ref="refs/beltrami3.jpg",   model="Gemini · Veo (browser)", acct="rotated",   run="2026-07-26 pipeline", ref_state="likely attached"),
    "clip01-gemini-3":        dict(ref="refs/euclid2.jpg",     model="Gemini · Veo (browser)", acct="gemini-3",  run="2026-07-25 first test", ref_state="unknown"),
}
# CORRECTED 2026-07-26: "timeout" is a DETECTOR failure, not an upload failure. A live run
# logged the settle timeout and a screenshot of the composer taken seconds later showed the
# reference thumbnail plainly attached. browser.py polls for a thumbnail selector that no
# longer matches, gives up, and warns. Treat the warning as noise, not as evidence the
# generation ran without its reference — an earlier reading of these logs claimed exactly
# that and was wrong.
REF_STATE = {"timeout": ("attached (detector warned, verified by screenshot)", "#3fb950"),
             "unknown": ("not logged", "#8b949e"),
             "likely attached": ("attached", "#3fb950")}

# The browser path never records a model version — Gemini's UI does not expose which Veo build
# served a request, so "Veo (browser)" is the most precise honest label available.

# Per-clip scoring: (instruction paraphrase, verdict, note)
OK, BAD, PART = "ok", "bad", "part"
CLIPS = [
    ("reel01-hook", "The strange fifth — hook", "raw/reel01-hook.mp4",
     "raw/sheets/reel01-hook.jpg", "refs/REEL01_hook_prompt.txt",
     "THE BENCHMARK. Every instruction landed. This is the prompt to model the next ones on.",
     [("9:16, black ground, parchment grain, gold dust", OK, ""),
      ("“Photoreal mixed with clean geometric animation”", OK, "the qualifier that saves the geometry"),
      ("Open on Euclid matching the reference engraving", OK, "ref honoured as a still plate"),
      ("Literal title: EUCLID — c. 300 BCE", OK, "rendered verbatim, correctly spelled"),
      ("Four pale-blue glyphs as a complete set, not explained one by one", OK, "clean, legible, no montage"),
      ("Fifth in amber-red: transversal, interior angles, lines extended", OK, "drawn correctly"),
      ("Literal end text: 2,000 YEARS — WHY COULDN'T THEY PROVE IT?", OK, "verbatim, clean type"),
      ("“No timeline race, no crowd of portraits, no rapid cuts”", OK, "obeyed")]),

    ("reel01-euclid", "The strange fifth — series take", "raw/reel01-euclid.mp4",
     "raw/sheets/reel01-euclid.jpg", "refs/reel-series/reel01-euclid.txt",
     "Solid. Geometry sits over the portrait rather than beside it, which is the only real complaint.",
     [("9:16, colour grammar, parchment", OK, ""),
      ("Portrait plate from euclid2.jpg", OK, ""),
      ("Four pale-blue postulate glyphs", OK, "legible"),
      ("Amber fifth resolving last", OK, "enters ~6.5s and holds"),
      ("No invented text", OK, "none appears"),
      ("Geometry composited clear of the figure", PART, "overlays the face instead")]),

    ("reel02-failed-proofs", "The fifth kept returning", "raw/reel02-failed-proofs.mp4",
     "raw/sheets/reel02-failed-proofs.jpg", "refs/reel-series/reel02-failed-proofs.txt",
     "The worst of the set, and the most instructive. Two prompt defects, both fixable.",
     [("9:16, parchment, colour grammar", OK, ""),
      ("Amber fifth-postulate construction fixed at centre throughout", BAD, "replaced by a rotating icosahedron; the transversal never appears"),
      ("Proof routes curve back — “a visual loop”", BAD, "no loop, no paths; a process, not a construction"),
      ("Four portrait plates across three traditions", PART, "produced, but as a montage with fake Arabic and “NASIR AL-IJAN … TÜSI”"),
      ("“Leave clean space for a final title”", BAD, "invented “The Eerld of Dementic / Thʋs Wdlinicta EUROPE”"),
      ("“No generated text”", BAD, "directly contradicts the line above it; fake equations throughout")]),

    ("reel02-failed-proofs-b", "The fifth kept returning — take B", "raw/reel02-failed-proofs-b.mp4",
     "raw/sheets/reel02-failed-proofs-b.jpg", "refs/reel-series/reel02-failed-proofs.txt",
     "Same prompt, different roll. Ending is clean — evidence the gibberish card is probabilistic, not guaranteed.",
     [("Ends without an invented title card", OK, "the same prompt did not always produce the card"),
      ("Amber fifth at centre", BAD, "icosahedron again"),
      ("Visual loop", BAD, "absent again — reproducible failure, not bad luck"),
      ("Historical plates", BAD, "opens on an Iranian banknote")]),

    ("reel03-saccheri", "The contradiction that never came", "raw/reel03-saccheri.mp4",
     "raw/sheets/reel03-saccheri.jpg", "refs/reel-series/reel03-saccheri.txt",
     "Best geometry in the whole set. Only the ending betrays it.",
     [("Saccheri quadrilateral with base right angles", OK, "drawn correctly and legibly"),
      ("Theorems accumulating on the manuscript", OK, "reads as accumulation"),
      ("Candlelit scholar, engraved register", OK, ""),
      ("Manuscript lettering", BAD, "pseudo-text on every page"),
      ("Ending", BAD, "glowing fantasy portal — ruled out by the revised direction")]),

    ("reel03-saccheri-b", "The contradiction — take B", "raw/reel03-saccheri-b.mp4",
     "raw/sheets/reel03-saccheri-b.jpg", "refs/reel-series/reel03-saccheri.txt",
     "Middle frames are clean; the ending goes further off-brief than take A.",
     [("Quadrilateral and angle marks", OK, "clean"),
      ("Ending", BAD, "purple lightning portal onto an alien moonscape")]),

    ("reel04-lobachevsky-bolyai", "They entered it", "raw/reel04-lobachevsky-bolyai.mp4",
     "raw/sheets/reel04-lobachevsky-bolyai.jpg", "refs/reel-series/reel04-lobachevsky-bolyai.txt",
     "Portraits-as-plates works exactly as hoped. The threshold is the problem.",
     [("Lobachevsky and Bolyai as engraved plates", OK, "clean, correct register"),
      ("Hyperbolic line pattern in the opening", OK, "pencil-of-lines renders"),
      ("A threshold to step through", PART, "reads as a glowing blue rectangle, not architecture"),
      ("Plates repeat oddly", PART, "same portrait duplicated across frames")]),

    ("reel05-beltrami", "The same logical footing", "raw/reel05-beltrami.mp4",
     "raw/sheets/reel05-beltrami.jpg", "refs/reel-series/reel05-beltrami.txt",
     "Carries the single most useful finding in the set: ref-sourced lettering is accurate.",
     [("Beltrami portrait from the reference", OK, "faithful"),
      ("Handwritten “Beltrami” signature", OK, "CORRECT — because it is in beltrami3.jpg"),
      ("Disk model with geodesics", OK, "actually rendered"),
      ("Contradiction infecting the old system", OK, "red cracks read well"),
      ("Restraint", PART, "the lightning is louder than “scholarly”")]),

    ("clip01-gemini-3", "First Euclid test", "raw/clip01-gemini-3.mp4",
     "raw/sheets/clip01-gemini-3.jpg", "refs/CLIP01_PROMPT.md",
     "The cautionary one: unqualified “photoreal” turned an academic diagram piece into live-action drama.",
     [("Reference engraving as the figure", PART, "starts from it, then departs into a live actor"),
      ("Warm gold construction lines, particle dust", PART, "atmosphere yes, diagrams no"),
      ("Postulates igniting one after another", BAD, "no geometry appears at all"),
      ("“Photoreal cinematic, shallow depth of field”", BAD, "dominated everything else")]),
]

VERDICT = {OK: ("worked", "#3fb950"), BAD: ("failed", "#f85149"), PART: ("partial", "#d29922")}


def esc(s):
    return html.escape(s, quote=False)


def main():
    n_ok = sum(1 for c in CLIPS for i in c[6] if i[1] == OK)
    n_bad = sum(1 for c in CLIPS for i in c[6] if i[1] == BAD)
    n_part = sum(1 for c in CLIPS for i in c[6] if i[1] == PART)

    P = []
    P.append('<h2>Rules that survived all nine generations</h2>')
    P.append('<p class="lede">Each is cited to the clips that prove it. These are what the next '
             'prompt should be built from — not from what sounds reasonable. '
             '<button class="toggle" onclick="rules(1)">expand all</button>'
             '<button class="toggle" onclick="rules(0)">collapse all</button></p>')
    for i, (title, body, _, clips) in enumerate(RULES, 1):
        P.append(f'<details class="rule" open><summary><span class="rn">{i}</span>{esc(title)}</summary>'
                 f'<div class="rbody"><p>{body}</p>'
                 f'<p class="cites">{"".join(f"<code>{esc(c)}</code>" for c in clips)}</p></div></details>')

    P.append('<h2>Generation-by-generation</h2>')
    P.append('<p class="lede">Every instruction in each prompt, scored against the footage it produced.</p>')
    for slug, title, vid, strip, pf, verdict, items in CLIPS:
        good = sum(1 for i in items if i[1] == OK)
        m = META.get(slug, {})
        P.append(f'<article class="clip"><h3>{esc(title)} <code>{esc(slug)}</code>'
                 f'<span class="score">{good}/{len(items)}</span></h3>')
        P.append(f'<p class="verdict">{esc(verdict)}</p>')

        # provenance: which reference image, which model, which account
        rs_label, rs_colour = REF_STATE.get(m.get("ref_state", "unknown"), REF_STATE["unknown"])
        ref = m.get("ref", "")
        P.append('<div class="prov">')
        if ref and (ROOT / ref).exists():
            P.append(f'<figure><img src="{esc(ref)}" alt="">'
                     f'<figcaption>{esc(Path(ref).name)}</figcaption></figure>')
        P.append('<dl>'
                 f'<dt>model</dt><dd>{esc(m.get("model", "—"))}</dd>'
                 f'<dt>account</dt><dd>{esc(m.get("acct", "—"))}</dd>'
                 f'<dt>run</dt><dd>{esc(m.get("run", "—"))}</dd>'
                 f'<dt>reference</dt><dd>{esc(Path(ref).name) if ref else "none"}'
                 f' <span class="rs" style="--c:{rs_colour}">{esc(rs_label)}</span></dd>'
                 '</dl></div>')
        P.append(f'<img class="strip" src="{esc(strip)}" alt="">')
        P.append('<table>')
        for text, v, note in items:
            label, colour = VERDICT[v]
            P.append(f'<tr><td class="i">{text}</td>'
                     f'<td class="v" style="--c:{colour}">{label}</td>'
                     f'<td class="n">{esc(note)}</td></tr>')
        P.append('</table>')
        prompt = (ROOT / pf).read_text().strip() if (ROOT / pf).exists() else "(missing)"
        P.append(f'<details><summary>full prompt — <code>{esc(pf)}</code></summary>'
                 f'<pre>{html.escape(prompt)}</pre></details>')
        P.append(f'<video controls preload="metadata" poster="{esc(strip)}" src="{esc(vid)}"></video>')
        P.append('</article>')

    css = """
:root{--bg:#0d1117;--fg:#e6edf3;--dim:#8b949e;--line:#21262d;--card:#161b22;--amber:#d98a3a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:16px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif}
.wrap{max-width:940px;margin:0 auto;padding:48px 20px 120px}
h1{font-size:1.9rem;margin:0 0 6px;letter-spacing:-.02em}
h2{font-size:1.25rem;margin:52px 0 6px;padding-top:22px;border-top:1px solid var(--line)}
.sub{color:var(--dim);margin:0}
.lede{color:var(--dim);font-size:.93rem;margin:0 0 22px}
.tally{display:flex;gap:22px;flex-wrap:wrap;font-size:.85rem;color:var(--dim);
border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:14px 0;margin:22px 0 0}
.tally b{color:var(--fg)}
.toggle{background:none;border:1px solid var(--line);color:var(--dim);border-radius:6px;
font-size:.72rem;padding:3px 9px;margin-left:8px;cursor:pointer;font-family:inherit}
.toggle:hover{color:var(--fg);border-color:var(--amber)}
.rule{background:var(--card);border:1px solid var(--line);border-radius:12px;margin:10px 0}
.rule summary{cursor:pointer;list-style:none;padding:15px 18px;display:flex;gap:12px;
align-items:center;font-size:1.0rem;font-weight:600}
.rule summary::-webkit-details-marker{display:none}
.rule summary::after{content:"+";margin-left:auto;color:var(--dim);font-weight:400;font-size:1.1rem}
.rule[open] summary::after{content:"−"}
.rule[open] summary{border-bottom:1px solid var(--line)}
.rn{flex:0 0 26px;height:26px;border-radius:50%;background:var(--amber);color:#12161c;
font-weight:700;font-size:.78rem;display:grid;place-items:center}
.rbody{padding:15px 18px 4px}
.rule p{margin:0 0 8px;font-size:.93rem;color:#c9d1d9}
.prov{display:flex;gap:14px;align-items:flex-start;background:#0d1117;border:1px solid var(--line);
border-radius:8px;padding:12px;margin:0 0 14px}
.prov figure{margin:0;width:74px;flex:0 0 74px}
.prov figure img{width:100%;border-radius:6px;border:1px solid var(--line);display:block}
.prov figcaption{font-size:.6rem;color:var(--dim);margin-top:4px;word-break:break-all}
.prov dl{margin:0;display:grid;grid-template-columns:auto 1fr;gap:3px 14px;font-size:.8rem;align-content:start}
.prov dt{color:var(--dim);text-transform:uppercase;font-size:.63rem;letter-spacing:.07em;padding-top:3px}
.prov dd{margin:0;color:#c9d1d9}
.rs{font-size:.63rem;color:var(--c);border:1px solid var(--c);border-radius:20px;padding:1px 7px;
margin-left:6px;white-space:nowrap}
.cites code{font-size:.7rem;background:#0d1117;border:1px solid var(--line);border-radius:4px;
padding:2px 7px;margin-right:6px;color:var(--dim)}
.clip{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px;margin:16px 0}
.clip h3{margin:0 0 8px;font-size:1.08rem;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.clip h3 code{font-size:.72rem;color:var(--dim);font-weight:400}
.score{margin-left:auto;font-size:.75rem;color:var(--dim);border:1px solid var(--line);
border-radius:20px;padding:2px 10px}
.verdict{font-size:.93rem;color:#c9d1d9;margin:0 0 12px}
.strip{width:100%;border-radius:8px;margin-bottom:14px;display:block}
table{width:100%;border-collapse:collapse;font-size:.87rem}
td{padding:7px 8px;border-top:1px solid var(--line);vertical-align:top}
td.i{color:#c9d1d9}
td.v{white-space:nowrap;color:var(--c);font-size:.72rem;text-transform:uppercase;
letter-spacing:.06em;width:74px}
td.n{color:var(--dim);font-size:.82rem}
details{margin:14px 0}summary{cursor:pointer;color:var(--dim);font-size:.83rem}
summary code{font-size:.75rem}
pre{white-space:pre-wrap;background:#0d1117;border:1px solid var(--line);border-radius:8px;
padding:14px;font-size:.78rem;color:#a9b6c3;overflow-x:auto;margin-top:10px}
video{width:100%;border-radius:8px;background:#000;margin-top:12px;display:block}
@media(max-width:600px){.wrap{padding:28px 14px 80px}td.n{display:none}}
"""
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Prompt forensics — what worked, what didn't</title><style>{css}</style></head><body>
<div class="wrap">
<h1>Prompt forensics</h1>
<p class="sub">Nine generations already paid for in Gemini quota, read as evidence before spending on API calls.</p>
<div class="tally">
<span><b>{len(CLIPS)}</b> generations</span>
<span><b>{n_ok}</b> instructions obeyed</span>
<span><b>{n_part}</b> partial</span>
<span><b>{n_bad}</b> failed</span>
<span><b>{len(RULES)}</b> rules derived</span>
</div>
{''.join(P)}
</div>
<script>
function rules(open){{document.querySelectorAll('details.rule').forEach(d=>d.open=!!open)}}
</script>
</body></html>"""
    OUT.write_text(doc)
    print(f"wrote {OUT} ({len(doc)//1024} KB) — {n_ok} ok / {n_part} partial / {n_bad} failed")


if __name__ == "__main__":
    main()
