#!/usr/bin/env python3
"""Force-align a VO to its authoritative script, then render each phrase to a
transparent PNG for ffmpeg `overlay` burn-in.

Runs inside captions/.venv (stable_whisper + Pillow live there).
Writes <outdir>/manifest.json: [{"png": ..., "start": s, "end": s, "text": ...}]

Burn-in goes through Pillow because this ffmpeg build has no libass —
no `ass`, `subtitles` or `drawtext` filter (see captions/README.md).
"""
import argparse
import json
import sys
from pathlib import Path

import stable_whisper
from PIL import Image, ImageDraw, ImageFont

# Arial Bold matches the style the earlier captions.ass pass used.
FONT_CANDIDATES = [
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
    ("/System/Library/Fonts/Supplemental/AvenirNext.ttc", 2),
    ("/System/Library/Fonts/Supplemental/Futura.ttc", 0),
    ("/System/Library/Fonts/HelveticaNeue.ttc", 0),
]


def load_font(size):
    for path, idx in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size, index=idx)
            except Exception:
                continue
    raise SystemExit("no usable font found; add one to FONT_CANDIDATES")


def wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def render(text, path, width, height, font, margin, stroke):
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    lines = wrap(d, text, font, width - 2 * margin)

    asc, desc = font.getmetrics()
    lh = int((asc + desc) * 1.18)
    block_h = lh * len(lines)
    y = height - block_h  # caller positions the strip; text sits flush bottom

    for line in lines:
        w = d.textlength(line, font=font)
        d.text(
            ((width - w) / 2, y),
            line,
            font=font,
            fill=(255, 255, 255, 255),
            stroke_width=stroke,
            stroke_fill=(0, 0, 0, 235),
        )
        y += lh
    img.save(path)
    return block_h


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", required=True)
    ap.add_argument("--script", required=True, help="file holding the exact VO text")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--width", type=int, default=1080)
    ap.add_argument("--font-size", type=int, default=54)
    ap.add_argument("--margin", type=int, default=90)
    ap.add_argument("--stroke", type=int, default=6)
    ap.add_argument("--strip-height", type=int, default=340)
    args = ap.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    text = Path(args.script).read_text(encoding="utf-8").strip()
    if not text:
        raise SystemExit("script file is empty")

    print(f"aligning {Path(args.wav).name} against {len(text)} chars ...", flush=True)
    model = stable_whisper.load_mlx_whisper("base")
    result = model.align(str(args.wav), text, language="en")
    if result is None:
        raise SystemExit("alignment failed")

    segs = getattr(result, "segments", None) or []
    if not segs:
        raise SystemExit("alignment produced no segments")

    font = load_font(args.font_size)
    manifest = []
    for i, seg in enumerate(segs):
        stext = (getattr(seg, "text", "") or "").strip()
        if not stext:
            continue
        png = outdir / f"cap{i:03d}.png"
        render(stext, png, args.width, args.strip_height, font, args.margin, args.stroke)
        manifest.append(
            {
                "png": str(png),
                "start": float(seg.start),
                "end": float(seg.end),
                "text": stext,
            }
        )

    (outdir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    # Phrase-level SRT kept alongside for archive / accessibility.
    result.to_srt_vtt(str(outdir / "captions.srt"), word_level=False, segment_level=True)
    print(f"rendered {len(manifest)} caption plates -> {outdir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
