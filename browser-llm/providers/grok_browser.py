"""Grok Imagine browser provider — drives grok.com/imagine with a logged-in profile to generate ONE
keyable image. FREE: uses the SuperGrok subscription (sunk cost), not the metered API. Same diegetic-glow
chroma look as the Grok API. Headed (Cloudflare + the React app need a real Chrome).

Profiles live under ~/.atlas/browser-state/grok.com and ...grok.com-2 (two accounts; rotate like ChatGPT).
Set them up once with: python scripts/browser_login.py grok   /   ... grok grok.com-2

  uv run --with playwright python -m pipeline.providers.grok_browser "<prompt>" /abs/out.png [profile]
"""
import os
import re
import time
import base64
import pathlib
from playwright.sync_api import sync_playwright

DEFAULT_PROFILE = "grok.com"
# generated grid images to ignore (cookie logo, avatars, template thumbs, vector logos)
_BAD = re.compile(r"cookielaw|\.svg|avatar|/profile|/logo|template|featured", re.I)
# Grok's free image quota, once exhausted, replaces the composer with the SuperGrok subscribe wall
# (url ...#subscribe + an "Upgrade to SuperGrok" pricing modal). This is a RATE-LIMIT, not a refusal
# or a generic timeout — detect it explicitly so the lane gets cooled/rotated instead of silently failing.
_RATE_WALL = re.compile(r"upgrade to supergrok|unlock your creativity with imagine|save with yearly billing|supergrok heavy", re.I)


def _is_rate_wall(pg):
    """True when Grok is showing the SuperGrok subscribe/upgrade wall = the free image quota is spent."""
    try:
        if "#subscribe" in (pg.url or ""):
            return True
        return bool(_RATE_WALL.search(pg.inner_text("body") or ""))
    except Exception:
        return False


class GrokLimit(RuntimeError):
    """Account is rate-limited / out of image credits — caller should rotate to the other account."""


class GrokContent(RuntimeError):
    """Grok refused the prompt (rare) — caller can split/retry."""


def generate(prompt, out_path, profile=DEFAULT_PROFILE, timeout=180, ref=None):
    """Generate image(s) for `prompt` into out_path via the logged-in Grok profile. -> out_path (str).
    Captures ALL grid variations (primary -> out, rest -> <stem>-v2..vN). Optional `ref` image is
    uploaded for identity conditioning. Raises GrokLimit / GrokContent / RuntimeError (no image)."""
    ud = os.path.expanduser(f"~/.atlas/browser-state/{profile}")
    out = pathlib.Path(out_path); out.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            ud, channel="chrome", headless=False, viewport={"width": 1200, "height": 900},
            args=["--disable-blink-features=AutomationControlled", "--no-first-run", "--no-default-browser-check"])
        ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
        try:
            return _run(ctx, prompt, out, timeout, ref)
        finally:
            ctx.close()


def _set_aspect_2x3(pg):
    """Best-effort: set Grok /imagine to 2:3 Tall (the comic's portrait) instead of riding the
    default. The aspect control is a small button near the composer showing the current ratio."""
    try:
        for sel in ('button:has-text("2:3")', 'button:has-text("3:2")', 'button:has-text("1:1")',
                    'button:has-text("16:9")', 'button:has-text("9:16")',
                    '[aria-label*="aspect" i]', '[aria-label*="ratio" i]'):
            b = pg.locator(sel).first
            if b.count() and b.is_visible():
                b.click(timeout=1500); time.sleep(0.5); break
        for sel in ('[role=menuitem]:has-text("2:3")', '[role=option]:has-text("2:3")',
                    'button:has-text("Tall")', 'text=/^\\s*2:3\\b/'):
            it = pg.locator(sel).first
            if it.count() and it.is_visible():
                it.click(timeout=1500); time.sleep(0.4)
                print("  [grok] aspect set -> 2:3 Tall", flush=True); return True
    except Exception:
        pass
    print("  [grok] aspect: left at Grok default (selector not found)", flush=True)
    return False


def _grab_full_res(pg, src, dest):
    """Save the full-res of ONE grid image to dest: open the viewer + click Download (the
    subscriber path), falling back to fetching the bare asset URL. Returns True on success."""
    try:
        big = pg.locator(f'img[src="{src}"]').first
        if big.count():
            big.scroll_into_view_if_needed(); big.click(timeout=4000); time.sleep(1.2)
            ctrl = None
            for sel in ('[aria-label*="download" i]', 'button:has-text("Download")',
                        '[data-testid*="download" i]', 'a[download]'):
                el = pg.locator(sel).last
                if el.count() and el.is_visible():
                    ctrl = el; break
            if ctrl is not None:
                with pg.expect_download(timeout=20000) as di:
                    ctrl.click()
                di.value.save_as(str(dest))
            for _ in range(3):
                pg.keyboard.press("Escape"); time.sleep(0.2)   # close the viewer for the next one
            if dest.exists() and dest.stat().st_size > 5000:
                return True
    except Exception as e:  # noqa: BLE001 — viewer UX is best-effort; src-fetch below is proven
        print(f"  [grok] viewer download failed for one variation ({str(e)[:80]}); src-fetch", flush=True)
        try:
            for _ in range(3): pg.keyboard.press("Escape"); time.sleep(0.2)
        except Exception:
            pass
    try:
        if src.startswith("data:"):
            dest.write_bytes(base64.b64decode(src.split(",", 1)[1]))
        else:
            body = pg.request.get(src).body()
            bare = src.split("?", 1)[0]
            if bare != src:
                try:
                    b2 = pg.request.get(bare).body()
                    if b2 and len(b2) > len(body): body = b2
                except Exception:
                    pass
            dest.write_bytes(body)
        return dest.exists() and dest.stat().st_size > 5000
    except Exception:
        return False


def _upload_ref(pg, ref):
    """Best-effort: upload a reference image into Grok /imagine's "Upload or drop images" zone for
    identity conditioning (Grok takes refs too). Verifies a thumbnail appears; proceeds either way
    (Grok ref is exploratory — unlike chatgpt we don't abort if it doesn't settle)."""
    try:
        fi = pg.locator('input[type="file"]').first
        if not fi.count():
            for sel in ('button[aria-label*="add" i]', '[aria-label*="upload" i]',
                        'button:has-text("Upload")', 'text=/upload or drop/i'):
                b = pg.locator(sel).first
                if b.count() and b.is_visible():
                    b.click(timeout=1500); time.sleep(0.5); break
            fi = pg.locator('input[type="file"]').first
        fi.set_input_files(ref)
        settled = False
        for _ in range(60):
            time.sleep(0.5)
            if pg.locator('img[src^="blob:"], [data-testid*="attachment" i], [aria-label*="remove" i]').first.count():
                settled = True; break
        print(f"  [grok] ref uploaded {'(settled)' if settled else '(unconfirmed)'}: {ref}", flush=True)
        return settled
    except Exception as e:
        print(f"  [grok] ref upload failed ({str(e)[:90]}) — proceeding without ref", flush=True)
        return False


def _run(ctx, prompt, out, timeout, ref=None):
    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
    pg.goto("https://grok.com/imagine", wait_until="domcontentloaded")
    time.sleep(5)
    # not logged in -> treat as unavailable so the caller rotates / falls back
    if pg.get_by_role("button", name=re.compile(r"sign ?in|log ?in", re.I)).count():
        raise GrokLimit(f"{out.parent.name}: profile not logged in")
    # free image quota spent -> the SuperGrok subscribe wall; treat as a rate-limit (cool + rotate)
    if _is_rate_wall(pg):
        raise GrokLimit(f"{out.parent.name}: grok RATE-LIMITED — SuperGrok subscribe wall (free image quota exhausted)")
    # dismiss OneTrust cookie banner + the "Grok Build" modal that intercept clicks
    for sel in ["#onetrust-accept-btn-handler", "button:has-text('Accept')", "button:has-text('Accept All')"]:
        try:
            pg.locator(sel).first.click(timeout=1500); break
        except Exception:
            pass
    for _ in range(3):
        pg.keyboard.press("Escape"); time.sleep(0.25)
    # SNAPSHOT pre-existing big images. /imagine renders a public share feed
    # (imagine-public.x.ai/share-images/...) alongside the composer; without this
    # snapshot the settle-poll below can return a STRANGER'S image before ours
    # renders (observed 2026-06-09: a feed portrait "settled" 3s after submit).
    try:
        preexisting = set(pg.eval_on_selector_all(
            "img", "els=>els.filter(e=>e.naturalWidth>=400).map(e=>e.src)"))
    except Exception:
        preexisting = set()
    # the composer is a contenteditable ("Ask Grok anything") at the bottom of /imagine
    comp = pg.locator('[contenteditable="true"]').first
    comp.scroll_into_view_if_needed(); comp.click(timeout=10000)
    _set_aspect_2x3(pg)                 # lock portrait 2:3 instead of riding Grok's default
    if ref:
        _upload_ref(pg, ref)            # identity conditioning (best-effort)
    comp.click()                        # re-focus the composer after the aspect/upload menus
    pg.keyboard.insert_text(prompt); time.sleep(0.6)
    pg.keyboard.press("Enter")
    # poll for the generated portrait image; wait until it stops changing (the grid renders progressively)
    deadline = time.time() + timeout
    got, last, stable = None, None, 0
    while time.time() < deadline:
        time.sleep(3)
        body = (pg.inner_text("body") or "").lower()
        if _is_rate_wall(pg) or any(s in body for s in ("rate limit", "limit reached", "you've reached", "out of image", "no credits", "upgrade to supergrok", "subscribe to unlock")):
            raise GrokLimit(f"{out.parent.name}: grok RATE-LIMITED (SuperGrok subscribe wall / quota)")
        if any(s in body for s in ("can't create", "cannot create", "against our", "violates")):
            raise GrokContent(f"{out.parent.name}: grok refused")
        cands = pg.eval_on_selector_all(
            "img", "els=>els.filter(e=>e.naturalWidth>=400 && e.naturalHeight>=e.naturalWidth).map(e=>e.src)")
        cands = [c for c in cands if not _BAD.search(c) and c not in preexisting]
        if cands:
            cur = cands[0]
            stable = stable + 1 if cur == last else 0
            last, got = cur, cur
            if stable >= 2:                          # image settled (2 stable polls)
                break
    if not got:
        # a rate-wall can appear mid-generation when the quota trips on submit — classify it, don't bury it
        if _is_rate_wall(pg):
            raise GrokLimit(f"{out.parent.name}: grok RATE-LIMITED — SuperGrok subscribe wall (no image; quota exhausted)")
        # leave a trace of what the page actually showed (mirrors gemini's _gen_debug)
        try:
            pg.screenshot(path=str(out.parent / "_grok_debug.png"))
            (out.parent / "_grok_debug.txt").write_text((body or "")[:2000], encoding="utf-8")
        except Exception:
            pass
        raise RuntimeError(f"{out.parent.name}: grok produced no image in {timeout}s")
    # Capture ALL the variations Grok rendered (the grid is a free best-of-N), each at full-res
    # via the viewer Download. Primary -> out; the rest -> <stem>-v2..vN beside it, to pick from.
    try:
        finals = pg.eval_on_selector_all(
            "img", "els=>els.filter(e=>e.naturalWidth>=400 && e.naturalHeight>=e.naturalWidth).map(e=>e.src)")
    except Exception:
        finals = []
    seen, variations = set(), []
    for s in ([got] + (finals or [])):           # the settled image first, so it becomes the primary
        if s and s not in preexisting and not _BAD.search(s) and s not in seen:
            seen.add(s); variations.append(s)
        if len(variations) >= 6:                  # bound the loop (grids are ~4)
            break
    saved = []
    for i, src in enumerate(variations, 1):
        dest = out if i == 1 else out.with_name(f"{out.stem}-v{i}{out.suffix}")
        if _grab_full_res(pg, src, dest):
            saved.append(dest)
    if saved and not out.exists():
        import shutil; shutil.copy2(str(saved[0]), str(out))
    if not out.exists():
        raise RuntimeError(f"{out.parent.name}: grok rendered but no variation could be captured")
    print(f"  [grok] saved {len(saved)} variation(s): {[d.name for d in saved]}", flush=True)
    return str(out)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print('usage: python -m pipeline.providers.grok_browser "<prompt>" <out_path> [profile] [--ref PATH]'); raise SystemExit(2)
    argv = sys.argv[1:]
    ref = None
    if "--ref" in argv:
        i = argv.index("--ref"); ref = argv[i + 1]; del argv[i:i + 2]
    pr, op = argv[0], argv[1]
    prof = argv[2] if len(argv) > 2 else DEFAULT_PROFILE
    print("wrote", generate(pr, op, profile=prof, ref=ref))
