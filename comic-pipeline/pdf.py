#!/usr/bin/env python3
"""pdf.py — a storyboard manifest + rendered images -> one review PDF.

  python pdf.py storyboard.json              # -> draft.pdf

Cover -> page dividers -> one PDF page per panel (image + title + caption + note), in order.
Captions are shown as the lettering to be set in layout (the art is silent by design).

Env: COMIC_OUT (default ./out)
"""
import json, os, sys, pathlib
from PIL import Image, ImageDraw, ImageFont

OUT = pathlib.Path(os.environ.get("COMIC_OUT", "out"))
W, H = 1240, 1754
BG, GOLD, CREAM, DIM, LINE = (22, 18, 13), (240, 201, 122), (234, 223, 206), (184, 171, 148), (58, 48, 38)
M = 90


def font(paths, size):
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            pass
    return ImageFont.load_default()


SERIF = lambda s: font(["/System/Library/Fonts/Supplemental/Georgia.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"], s)
SERIF_I = lambda s: font(["/System/Library/Fonts/Supplemental/Georgia Italic.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf"], s)
SANS = lambda s: font(["/System/Library/Fonts/Supplemental/Arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"], s)
MONO = lambda s: font(["/System/Library/Fonts/Supplemental/Courier New.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"], s)


def wrap(d, text, fnt, maxw):
    out = []
    for para in str(text).split("\n"):
        line = ""
        for w in para.split(" "):
            t = (line + " " + w).strip()
            if d.textlength(t, font=fnt) <= maxw:
                line = t
            else:
                if line:
                    out.append(line)
                line = w
        out.append(line)
    return out


def block(d, x, y, text, fnt, fill, maxw, lh=1.35):
    for ln in wrap(d, text, fnt, maxw):
        d.text((x, y), ln, font=fnt, fill=fill); y += int(fnt.size * lh)
    return y


def page():
    im = Image.new("RGB", (W, H), BG); return im, ImageDraw.Draw(im)


def fit(rel, bw, bh):
    p = OUT / rel
    if not p.exists() or p.stat().st_size < 20000:
        return None
    try:
        im = Image.open(p).convert("RGB"); w, h = im.size; s = min(bw / w, bh / h)
        return im.resize((max(1, int(w * s)), max(1, int(h * s))), Image.LANCZOS)
    except Exception:
        return None


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: python pdf.py <storyboard.json>")
    d = json.loads(pathlib.Path(sys.argv[1]).read_text())
    panels = d.get("panels", d) if isinstance(d, dict) else d
    title = (d.get("title") if isinstance(d, dict) else None) or "storyboard — draft"
    pages = []

    im, dr = page()
    dr.text((M, 540), title, font=SERIF(56), fill=GOLD)
    dr.line((M, 630, W - M, 630), fill=LINE, width=2)
    dr.text((M, 660), "review draft", font=SANS(26), fill=DIM)
    dr.text((M, H - 140), "Images are silent by design; the copy beneath each panel is the lettering to be set in layout.", font=SANS(18), fill=DIM)
    pages.append(im)

    seen = set()
    for p in panels:
        key = str(p.get("page") or p.get("section") or "")
        if key and key not in seen:
            seen.add(key)
            head = p.get("section") or (f"Page {p['page']}" if p.get("page") else "")
            im, dr = page()
            dr.text((M, 300), head, font=SERIF(40), fill=GOLD)
            pages.append(im)
        im, dr = page()
        dr.text((M, 96), esc := str(p.get("title") or p.get("id") or p["out"]), font=SERIF(30), fill=CREAM)
        top, bh, bw = 170, int(H * 0.54), W - 2 * M
        img = fit(p["out"], bw, bh)
        if img:
            im.paste(img, ((W - img.width) // 2, top)); bottom = top + img.height
        else:
            dr.rounded_rectangle((M, top, W - M, top + 240), 10, outline=LINE, width=2)
            dr.text((M + 30, top + 108), "— not drawn yet —", font=SANS(24), fill=DIM); bottom = top + 240
        y = bottom + 34; dr.line((M, y, W - M, y), fill=LINE, width=1); y += 22
        if p.get("caption"):
            mono = p["caption"].lstrip().lower().startswith(("machine", "ui", "screen"))
            y = block(dr, M, y, p["caption"], (MONO(22) if mono else SERIF(26)), CREAM, W - 2 * M); y += 14
        else:
            dr.text((M, y), "(silent — the image carries it)", font=SERIF_I(22), fill=DIM); y += 40
        if p.get("note"):
            block(dr, M, y, "▸ " + p["note"], SANS(19), DIM, W - 2 * M)
        pages.append(im)

    pages[0].save("draft.pdf", "PDF", save_all=True, append_images=pages[1:], resolution=150)
    print(f"wrote draft.pdf — {len(pages)} pages")


if __name__ == "__main__":
    main()
