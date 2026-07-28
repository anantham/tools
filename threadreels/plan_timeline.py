#!/usr/bin/env python3
"""Turn a finished voiceover into a shot plan the video prompt can be written against.

    captions/.venv/bin/python tools/plan_timeline.py \
        --vo vo/reel01-complication-wonder-vo_000.wav \
        --script vo/reel01-complication.txt \
        --raw raw/reel01-euclid.mp4 --target 19.0

Why this exists: the generator gives a fixed ~10s clip which reel_finish.py then slows by
F = target / raw_duration. So a visual you want on screen at FINAL time T has to be written
into the prompt at SOURCE time T/F. The prompt is authored in 10-second space while the
narration lives in 19-second space, and doing that conversion by eye is how a reel ends up
describing the four postulates while the picture is already showing the fifth.

Forced alignment gives word-level times against the authoritative script (never a
transcription — we know the words, we only need when they are said).

Prints three things:
  1. word-level timing, so you can see exactly when a phrase lands
  2. the same beats mapped into source-clip time — what the prompt must be written to
  3. a paste-ready timeline block for the generation prompt
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import stable_whisper


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return float(r.stdout.strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vo", required=True)
    ap.add_argument("--script", required=True)
    ap.add_argument("--raw", required=True, help="the raw generated clip (for its duration)")
    ap.add_argument("--target", type=float, required=True, help="finished reel duration")
    ap.add_argument("--lead", type=float, default=0.3, help="VO delay applied at mux")
    ap.add_argument("--beats", type=int, default=6, help="how many beats to emit for the prompt")
    ap.add_argument("--json", help="also write the plan here")
    a = ap.parse_args()

    raw_dur = probe(a.raw)
    factor = a.target / raw_dur
    text = Path(a.script).read_text(encoding="utf-8").strip()

    model = stable_whisper.load_mlx_whisper("base")
    res = model.align(str(a.vo), text, language="en")
    if res is None:
        raise SystemExit("alignment failed")

    segs = [s for s in (getattr(res, "segments", None) or []) if (s.text or "").strip()]
    words = []
    for s in segs:
        for w in (getattr(s, "words", None) or []):
            tok = (getattr(w, "word", "") or "").strip()
            if tok:
                words.append((tok, float(w.start), float(w.end)))

    print(f"raw clip      {raw_dur:.3f}s")
    print(f"finished reel {a.target:.3f}s")
    print(f"slowdown      {factor:.3f}x   (source t  ->  final t x {factor:.3f})")
    print(f"VO lead       {a.lead:.2f}s\n")

    if words:
        print("WORD TIMING (final-reel clock)")
        line, start = [], None
        for tok, ws, we in words:
            if start is None:
                start = ws
            line.append(tok)
            if len(line) >= 8:
                print(f"  {start + a.lead:6.2f}-{we + a.lead:6.2f}  {' '.join(line)}")
                line, start = [], None
        if line:
            print(f"  {start + a.lead:6.2f}-{words[-1][2] + a.lead:6.2f}  {' '.join(line)}")
        print()

    print("PHRASE -> WHERE THE PROMPT MUST PUT IT")
    print(f"  {'phrase':<46} {'final':>12}   {'in source clip':>16}")
    rows = []
    for s in segs:
        f0, f1 = float(s.start) + a.lead, float(s.end) + a.lead
        s0, s1 = f0 / factor, f1 / factor
        txt = (s.text or "").strip()
        rows.append({"text": txt, "final_start": round(f0, 2), "final_end": round(f1, 2),
                     "source_start": round(s0, 2), "source_end": round(s1, 2)})
        print(f"  {txt[:46]:<46} {f0:5.2f}-{f1:5.2f}   {s0:6.2f}-{s1:6.2f}")

    tail = a.target - (words[-1][2] + a.lead if words else 0)
    print(f"\n  silent tail after the last word: {tail:.2f}s "
          f"(source {(a.target / factor) - ((words[-1][2] + a.lead) / factor):.2f}s)")

    # ---- prompt-ready block --------------------------------------------------
    # Collapse to `beats` groups so the prompt gets a readable shot list rather than
    # one instruction per phrase, which Veo ignores anyway (forensics rule: it draws
    # nouns, not a sequence of verbs).
    print(f"\nPASTE INTO THE GENERATION PROMPT (source-clip seconds, 0-{raw_dur:.1f}s):")
    n = max(1, len(rows) // a.beats)
    for i in range(0, len(rows), n):
        chunk = rows[i:i + n]
        s0, s1 = chunk[0]["source_start"], chunk[-1]["source_end"]
        said = " ".join(c["text"] for c in chunk)
        print(f"  {s0:.1f}-{s1:.1f}s — while the narration says \"{said[:70]}\"")

    if a.json:
        Path(a.json).write_text(json.dumps({
            "raw_duration": raw_dur, "target": a.target, "factor": factor, "lead": a.lead,
            "phrases": rows,
            "words": [{"w": t, "final_start": round(s + a.lead, 2), "final_end": round(e + a.lead, 2),
                       "source_start": round((s + a.lead) / factor, 2)} for t, s, e in words],
        }, indent=2))
        print(f"\nwrote {a.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
