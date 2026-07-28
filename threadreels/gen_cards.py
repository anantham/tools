#!/usr/bin/env python3
"""Render end cards and mid-part annotation plates — the labels-in-post rule made literal.

    python3 tools/gen_cards.py

Full-frame cards: letterspaced Baskerville small-caps on black, matching the serif register
of the (Veo-rendered) hook cards, appended after a part's final image. Annotation plates:
same type on a transparent ground, overlaid lower-third during a passage.

Cards are the one on-screen text surface we control completely, so they are rendered here,
never asked of the generator (which spells only what it is given, and invents otherwise).
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "cards"
W, H = 1080, 1920
FONT = "/System/Library/Fonts/Supplemental/Baskerville.ttc"

FULL = {  # appended, full-frame black
    "part2-end": "HE PUBLISHED\nTHE FORBIDDEN CASE.",
    "part3-end": "INTUITION HAD\nLOST ITS VETO.",
}
OVERLAY = {  # transparent lower-third annotations
    "part2-straightline": "BUT HIS IDEA\nOF A STRAIGHT LINE\nCAME FROM EUCLID.",
    "part3-noportrait": "NO PORTRAIT OF HIM SURVIVES.",
}


def spaced(s, n=2):
    """Cheap letterspacing: thin spaces between glyphs."""
    pad = " " * n
    return "\n".join(pad.join(line) for line in s.split("\n"))


def draw_block(img, text, size, y_center, fill):
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT, size, index=0)
    # Auto-fit: letterspacing can push a line past the frame — shrink until it fits.
    while size > 20 and max(d.textlength(l, font=font) for l in spaced(text).split("\n")) > W - 90:
        size -= 2
        font = ImageFont.truetype(FONT, size, index=0)
    lines = spaced(text).split("\n")
    asc, desc = font.getmetrics()
    lh = int((asc + desc) * 1.45)
    y = y_center - (lh * len(lines)) // 2
    for line in lines:
        w = d.textlength(line, font=font)
        d.text(((W - w) / 2, y), line, font=font, fill=fill)
        y += lh
    return img


def main():
    OUT.mkdir(exist_ok=True)
    for name, text in FULL.items():
        img = Image.new("RGB", (W, H), (8, 8, 10))
        # faint gold dust to match the series ground
        draw_block(img, text, 54, H // 2, (226, 220, 208))
        img.save(OUT / f"{name}.png")
        print(f"  card    {name}.png")
    for name, text in OVERLAY.items():
        img = Image.new("RGBA", (W, 460), (0, 0, 0, 0))
        # soft scrim so the plate reads on any footage
        scrim = Image.new("RGBA", (W, 460), (0, 0, 0, 0))
        sd = ImageDraw.Draw(scrim)
        sd.rectangle([0, 90, W, 370], fill=(5, 5, 8, 150))
        img = Image.alpha_composite(img, scrim)
        draw_block(img, text, 40, 230, (232, 226, 214, 255))
        img.save(OUT / f"{name}.png")
        print(f"  overlay {name}.png")


if __name__ == "__main__":
    main()
