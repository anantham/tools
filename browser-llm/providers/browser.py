"""Browser image provider: drive the logged-in Gemini profile headless via
Playwright, in Temporary Chat, and capture the result by SCREENSHOTTING the
largest ``<img>`` element in the last model response.

This is the FREE generation path (Gemini subscription, "nano banana"). It is the
exact, proven recipe from ``scripts/mood_board.py`` and ``scripts/reskin.py``,
packaged as a reusable ``generate(prompt, out_path, size)`` so the pipeline's
``generate`` stage can call it per segment.

Run under the GEO runner venv (Playwright + the Chrome channel live there)::

    uv --project /path/to/project Local/GEO/runner run \\
        python -m pipeline.providers.browser "<prompt>" /abs/out.png 1024x1536

IMPORTANT: only ONE process may use the Gemini profile
(``~/.atlas/browser-state/gemini.google.com``) at a time. Do NOT invoke this
while another run (or the mood-board/reskin scripts) is using the profile.
"""

import os
import re
import sys
import time
import json
import pathlib
import subprocess

# The logged-in Gemini persistent context (same profile the proven scripts use). Env-overridable so the
# corpus factory can rotate across the 3 logged-in Gemini accounts (gemini.google.com{,-2,-3}); the env
# is inherited by the GEO-runner subprocess, so it applies on both the in-process and re-entry paths.
DEFAULT_PROFILE = "~/.atlas/browser-state/gemini.google.com"
USER_DATA = os.path.expanduser(os.environ.get("BLLM_GEMINI_PROFILE") or DEFAULT_PROFILE)

DEFAULT_SIZE = "1024x1536"  # portrait 2:3, matches the rest of the pipeline

# The GEO runner project: the ONLY environment that has Playwright + the Chrome
# channel installed. The workbench server runs under plain stdlib python3, so the
# Playwright-driven generate()/locate() bodies CANNOT run in-process there — they
# must be re-entered through the runner venv. See _run_under_runner().
GEO_RUNNER = "/path/to/your/venv"


def _have_playwright():
    """True iff Playwright is importable in THIS process (i.e. we're already
    running under the GEO runner venv, or some venv that has it)."""
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


def _run_under_runner(cli_args, timeout):
    """Re-enter THIS module's CLI under the GEO runner venv (which has Playwright):

        uv run --project <GEO_RUNNER> python -m pipeline.providers.browser <args...>

    cwd is babelback/ so `-m pipeline.providers.browser` resolves. Raises
    RuntimeError on a non-zero exit. One process per Gemini profile is still
    guaranteed because the workbench serializes every call behind one worker.
    """
    babelback = str(pathlib.Path(__file__).resolve().parents[2])  # babelback/
    cmd = [
        "uv", "run", "--project", GEO_RUNNER, "python",
        "-m", "pipeline.providers.browser", *[str(a) for a in cli_args],
    ]
    proc = subprocess.run(cmd, cwd=babelback, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(
            f"runner browser call failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout[-1200:]}\nSTDERR:\n{proc.stderr[-1200:]}"
        )
    return proc

# How long to wait for an image to finish painting in the response.
POLL_SECONDS = 280   # Gemini's extended "thinking" mode before image-gen can be slow; we also click "Answer now"
# An <img> counts as "the generated image" once its natural width clears this.
MIN_NATURAL_WIDTH = 256
# An on-screen element must render at least this wide to be a screenshot target.
MIN_DISPLAY_WIDTH = 200

# Headless by default (Mac dev). The always-on Windows box runs an interactive
# session and Google tends to honor the signed-in session + allow image creation
# only in a real, non-headless Chrome -- set BLLM_BROWSER_HEADLESS=0 there.
_HEADLESS = os.environ.get("BLLM_BROWSER_HEADLESS", "1").strip().lower() not in ("0", "false", "no", "")


def _gemini_prompt_box(page, timeout=30000):
    """Locate Gemini's prompt input robustly. Google changes the aria-label, so try
    several selectors and return the first that becomes visible. Raises on timeout."""
    import time as _t
    candidates = [
        lambda: page.get_by_role("textbox", name="Enter a prompt for Gemini"),
        lambda: page.locator("rich-textarea div[contenteditable='true']"),
        lambda: page.locator("rich-textarea"),
        lambda: page.locator("[aria-label*='Enter a prompt' i]"),
        lambda: page.locator("div[contenteditable='true']"),
    ]
    deadline = _t.time() + timeout / 1000.0
    while _t.time() < deadline:
        for make in candidates:
            try:
                loc = make().first
                if loc.count() > 0 and loc.is_visible():
                    return loc
            except Exception:
                continue
        _t.sleep(0.5)
    raise RuntimeError("Gemini prompt box not found (UI selectors may have changed)")


def _clear_singleton_locks():
    """Remove stale Chrome ProcessSingleton lock files from the profile.

    A killed/crashed Chrome leaves SingletonLock/Socket/Cookie behind; the next
    launch_persistent_context then aborts with 'Failed to create a ProcessSingleton'.
    These are safe to delete when no live Chrome holds the profile (the worker
    serializes access), and clearing them makes the provider self-heal instead of
    silently falling back to a placeholder.
    """
    import os as _os
    for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        try:
            _os.unlink(_os.path.join(USER_DATA, name))
        except FileNotFoundError:
            pass
        except OSError:
            pass


def _viewport_for(size):
    """Pick a portrait-ish viewport. We don't drive Gemini's output dimensions
    (that's fixed by the model + the 2:3 instruction in the prompt); this only
    governs how large the result renders on screen so the element screenshot is
    high-resolution. Mirrors the proven 1100x1500 @ dsf=2 from the scripts.
    """
    try:
        w, h = (int(x) for x in str(size).lower().split("x"))
    except (ValueError, AttributeError):
        w, h = 1024, 1536
    # Keep portrait orientation; the proven scripts use 1100x1500.
    if h >= w:
        return {"width": 1100, "height": 1500}
    return {"width": 1500, "height": 1100}


def generate(prompt, out_path, size=DEFAULT_SIZE, ref=None):
    """Generate one image for ``prompt`` and write a PNG to ``out_path``.
    ``ref``: optional path to a reference image attached before the prompt
    (character consistency: "the same woman as in the attached portrait, now …").

    Drives the logged-in Gemini profile headless in a fresh Temporary Chat,
    waits for the image to render, and screenshots the largest ``<img>`` in the
    last ``model-response`` (no fetch/CORS/blob handling needed). Portrait by
    way of the prompt; ``size`` only tunes the on-screen render resolution.

    Returns the absolute path written (str). Raises RuntimeError on failure.

    If Playwright is not importable in this process (the stdlib workbench
    server), the call is re-entered under the GEO runner venv via this module's
    CLI, so the proven Playwright recipe runs where Playwright actually exists.
    """
    global USER_DATA                                           # re-read per call so the caller can rotate Gemini profiles
    USER_DATA = os.path.expanduser(os.environ.get("BLLM_GEMINI_PROFILE") or DEFAULT_PROFILE)
    out = pathlib.Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    if not _have_playwright():
        # Re-enter under the runner venv (which has Playwright + Chrome).
        cli_args = [prompt, str(out), str(size)] + (["--ref", str(ref)] if ref else [])
        _run_under_runner(cli_args, timeout=POLL_SECONDS + 120)
        if not out.exists() or out.stat().st_size < 5000:
            raise RuntimeError(f"runner generate wrote no/too-small file at {out}")
        return str(out)

    from playwright.sync_api import sync_playwright

    viewport = _viewport_for(size)
    _clear_singleton_locks()

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            USER_DATA,
            channel="chrome",
            headless=_HEADLESS,
            device_scale_factor=2,
            accept_downloads=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
            viewport=viewport,
        )
        ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            page.goto(
                "https://gemini.google.com/app", wait_until="domcontentloaded"
            )

            # Toggle Temporary Chat so prompts/results never persist to history.
            try:
                page.locator('[data-test-id="temp-chat-button"]').click(timeout=8000)
                page.wait_for_selector("text=Temporary chat", timeout=6000)
            except Exception:
                pass

            if ref:
                # Attach the reference image BEFORE the prompt (same file-input
                # recipe as _locate_gemini). VERIFY the upload settles — a blind
                # sleep let prompts send mid-upload (observed on chatgpt
                # 2026-06-10). Abort loudly rather than generate off-character.
                page.set_input_files('input[type="file"]', str(ref))
                deadline = time.time() + 60
                settled = False
                while time.time() < deadline:
                    time.sleep(0.5)
                    try:
                        state = page.evaluate("""()=>{
                            const prog = document.querySelector('mat-progress-bar, [role=progressbar]');
                            const thumb = document.querySelector(
                                'uploader-file-preview, rich-textarea img, img[src^="blob:"]');
                            return {busy: !!prog, thumb: !!thumb};}""")
                    except Exception:
                        continue
                    if state["thumb"] and not state["busy"]:
                        settled = True
                        break
                if not settled:
                    raise RuntimeError("ref image upload did not settle within 60s (aborted: no off-character output)")
                time.sleep(1)
                print(f"  [gemini] ref image uploaded + settled: {ref}", flush=True)
            # Proactive sign-out check: a logged-out lane shows a visible "Sign in" and no composer.
            # Fail FAST and clearly (with a screenshot for the diagnostics bundle) instead of burning
            # POLL_SECONDS and reporting a vague timeout — so the server classifies it "signed-out".
            try:
                _signed_out = page.evaluate("""() => [...document.querySelectorAll('a,button')]
                    .some(e => /^\\s*sign in\\s*$/i.test(e.textContent||'') && e.offsetParent!==null)""")
            except Exception:
                _signed_out = False
            if _signed_out:
                try: page.screenshot(path=str(out.parent / "_gen_debug.png"), full_page=True)
                except Exception: pass
                raise RuntimeError("Gemini is signed out — lane needs re-login ('Sign in' visible, no composer)")
            tb = _gemini_prompt_box(page)
            tb.click()
            # The proven mood_board/reskin prompts ALL lead with an explicit image
            # directive; the pipeline's scene prompts don't, which lets Gemini reply
            # with prose instead of generating. Prepend it (idempotently) so Gemini
            # commits to image generation in the portrait aspect the pipeline expects.
            typed = prompt
            if not re.match(r"\s*(create|generate|make|draw)\b.*\bimage", prompt, re.I):
                typed = "Create a tall portrait image (2:3 vertical): " + prompt
            page.keyboard.type(typed, delay=4)
            time.sleep(1)
            page.keyboard.press("Enter")
            time.sleep(4)

            def _skip_thinking():
                # Gemini often enters extended "thinking" mode (an "Answer now" button) before it
                # actually generates the image, which can blow past POLL_SECONDS. Click it to jump
                # straight to generation. Cheap + best-effort; ignored when the button isn't present.
                try:
                    page.get_by_role("button", name=re.compile("answer now", re.I)).click(timeout=1500)
                except Exception:
                    pass
            _skip_thinking()

            # Poll the LAST model-response for a finished (big) image.
            deadline = time.time() + POLL_SECONDS
            ready = False
            while time.time() < deadline:
                _skip_thinking()
                try:
                    n_big = page.evaluate(
                        """(minW) => {
                            const mr = document.querySelectorAll('model-response');
                            const last = mr[mr.length - 1];
                            if (!last) return 0;
                            return [...last.querySelectorAll('img')]
                                .filter(im => im.naturalWidth >= minW).length;
                        }""",
                        MIN_NATURAL_WIDTH,
                    )
                except Exception:
                    time.sleep(1)
                    continue
                if n_big > 0:
                    ready = True
                    break
                time.sleep(2)

            if not ready:
                # Headless failures are blind otherwise: capture what Gemini
                # actually showed (a refusal, a text-only reply, a model picker,
                # an image limit, or a UI change) so it can be diagnosed.
                dbg_png = out.parent / "_gen_debug.png"
                dbg_txt = out.parent / "_gen_debug.txt"
                said = ""
                try:
                    page.screenshot(path=str(dbg_png), full_page=True)
                except Exception:
                    pass
                try:
                    said = page.evaluate(
                        """() => {
                            const mr = document.querySelectorAll('model-response');
                            const last = mr[mr.length - 1];
                            return last ? (last.innerText || '').slice(0, 2000)
                                        : '(no model-response element)';
                        }"""
                    )
                    dbg_txt.write_text(said, encoding="utf-8")
                except Exception:
                    pass
                # Reactive sign-out / soft-refusal: Gemini sometimes answers in PROSE ("can't create
                # it right now... signed out... not available in your location") instead of generating.
                # Detect it explicitly so the server classifies "signed-out" + flags re-login, rather
                # than burying it as a vague timeout. The screenshot above is the diagnostics artifact.
                low = (said or "").lower()
                if any(s in low for s in ("signed out", "sign in", "can't create it right now",
                        "cannot create it right now", "image creation isn't available",
                        "not available in your location", "log in to")):
                    raise RuntimeError(
                        f"Gemini signed out / image creation blocked — lane needs re-login; "
                        f"gemini replied: {said[:240]!r} (debug: {dbg_png.name})"
                    )
                raise RuntimeError(
                    f"no image rendered within {POLL_SECONDS}s for prompt "
                    f"{prompt[:60]!r}; gemini replied: {said[:240]!r} "
                    f"(debug saved: {dbg_png.name}, {dbg_txt.name})"
                )

            time.sleep(1.5)  # let it finish painting

            # CAPTURE: the EXACT proven recipe from scripts/reskin.py + mood_board.py
            # (which reliably produced the gallery). Plain bounding_box() to find the
            # largest <img>, then element screenshot. No CSS hiding (that collapsed the
            # container -> "not visible"), no fetch (CORS), no download button (timed
            # out headless). Keep it simple; it works.
            els = page.locator("model-response").last.locator("img")
            best_i, best_w = -1, 0
            for i in range(els.count()):
                try:
                    bb = els.nth(i).bounding_box()
                except Exception:
                    bb = None
                if bb and bb["width"] >= MIN_DISPLAY_WIDTH and bb["width"] > best_w:
                    best_w = bb["width"]
                    best_i = i
            if best_i < 0:
                raise RuntimeError(
                    "image element not found to screenshot (response had no "
                    "sufficiently large <img>)"
                )
            # CAPTURE preference order (probed 2026-06-09):
            #  1) Gemini's own "Download full size image" button — serves a full-size
            #     file at 2x the displayed natural res (e.g. 2048px for a 1024px image).
            #  2) canvas extraction at naturalWidth/Height — true native pixels.
            #  3) element screenshot — viewport-limited; the original proven fallback.
            saved = False
            try:
                target = els.nth(best_i)
                target.scroll_into_view_if_needed()
                # The hover toolbar mounts LAZILY and the page reflows while images
                # finish painting — poll with re-hover for up to 10s instead of a
                # single 0.8s check. Labels drift/localize, so match loosely.
                btn = None
                deadline = time.time() + 10
                while time.time() < deadline and btn is None:
                    target.hover()
                    time.sleep(0.7)
                    for sel in ('[aria-label="Download full size image"]',
                                '[aria-label*="download" i]',
                                '[data-test-id*="download" i]'):
                        cand = page.locator(sel).last
                        if cand.count() and cand.is_visible():
                            btn = cand
                            break
                if btn is not None:
                    with page.expect_download(timeout=20000) as dl:
                        btn.click()
                    dl.value.save_as(str(out))
                    saved = out.exists() and out.stat().st_size >= 5000
                    if saved:
                        print("  [gemini] capture path: download-button (full size)", flush=True)
                else:
                    print("  [gemini] download button never surfaced within 10s", flush=True)
            except Exception as e:  # noqa: BLE001 — canvas fallback below is reliable
                print(f"  [gemini] download path error: {str(e)[:120]}", flush=True)
                saved = False
            if not saved:
                try:
                    data = page.evaluate(
                        """(idx)=>{const mr=document.querySelectorAll('model-response');
                            const l=mr[mr.length-1];
                            const im=[...l.querySelectorAll('img')][idx];
                            if(!im||!im.naturalWidth) return null;
                            const c=document.createElement('canvas');
                            c.width=im.naturalWidth; c.height=im.naturalHeight;
                            c.getContext('2d').drawImage(im,0,0);
                            try{ return c.toDataURL('image/png'); }catch(e){ return null }}""",
                        best_i)
                    if data and isinstance(data, str) and data.startswith("data:image"):
                        import base64 as _b64
                        out.write_bytes(_b64.b64decode(data.split(",", 1)[1]))
                        saved = out.exists() and out.stat().st_size >= 5000
                        if saved:
                            print("  [gemini] capture path: canvas (native px)", flush=True)
                except Exception:
                    saved = False
            if not saved:
                print("  [gemini] capture path: element screenshot (fallback)", flush=True)
                els.nth(best_i).screenshot(path=str(out))
        finally:
            ctx.close()

    if not out.exists() or out.stat().st_size < 5000:
        raise RuntimeError(f"screenshot wrote no/too-small file at {out}")
    return str(out)


# ---------------------------------------------------------------------------
# Word-box DETECTION (free, via the same Gemini sub) + proportional fallback.
# ---------------------------------------------------------------------------
def _png_size(path):
    """Read (width, height) from a PNG's IHDR using pure stdlib. None if not PNG."""
    try:
        with open(path, "rb") as f:
            head = f.read(26)
    except OSError:
        return None
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    import struct
    w, h = struct.unpack(">II", head[16:24])
    return int(w), int(h)


def _proportional_boxes(words, img_w, img_h):
    """FREE fallback: split a centred text band into one box per word by character
    count, wrapping into rows. Always yields plausible, in-bounds pixel boxes so
    the recede/render loop never breaks (no paid vision, no ffmpeg)."""
    n = len(words)
    if n == 0:
        return []
    rx, ry = int(img_w * 0.10), int(img_h * 0.35)
    rw, rh = int(img_w * 0.80), int(img_h * 0.30)
    if n <= 3:
        rows = 1
    elif n <= 6:
        rows = 2
    elif n <= 9:
        rows = 3
    else:
        rows = max(1, round(n / 3.0))
    rows = min(rows, n)
    base, extra = divmod(n, rows)
    counts = [base + (1 if i < extra else 0) for i in range(rows)]
    row_h = rh / float(rows)
    out, idx = [], 0
    for r in range(rows):
        cnt = counts[r]
        row_words = words[idx:idx + cnt]
        idx += cnt
        lengths = [max(1, len(str(w).strip())) for w in row_words]
        total_len = sum(lengths)
        gap_total = rw * 0.06
        gap_w = (gap_total / (cnt - 1)) if cnt > 1 else 0.0
        avail = max(1.0, rw - gap_total)
        cy = ry + r * row_h
        cx = float(rx)
        for word, L in zip(row_words, lengths):
            cw = avail * (L / float(total_len))
            x = max(0, min(int(round(cx)), img_w - 1))
            y = max(0, min(int(round(cy)), img_h - 1))
            bw = max(1, min(int(round(cw)), img_w - x))
            bh = max(1, min(int(round(row_h)), img_h - y))
            out.append({"text": str(word), "x": x, "y": y, "w": bw, "h": bh})
            cx += cw + gap_w
    return out


def locate(image_path, words, size=DEFAULT_SIZE):
    """Locate each known word's box in ``image_path`` and return pixel boxes
    ``[{text, x, y, w, h}]`` aligned 1:1 with ``words``.

    PRIMARY (free): show the image to the logged-in Gemini profile in a Temporary
    Chat (headless) and ask for one NORMALIZED [x,y,w,h] (0..1) per known word as
    strict JSON; scale to pixels. FALLBACK (free): proportional character-count
    split. NO OpenAI vision anywhere. Serialize callers (one Gemini profile).
    """
    img = _png_size(image_path)
    if img:
        img_w, img_h = img
    else:
        try:
            img_w, img_h = (int(x) for x in str(size).lower().replace("x", " ").split()[:2])
        except (ValueError, TypeError):
            img_w, img_h = 1024, 1536

    norm = None
    try:
        if _have_playwright():
            norm = _locate_gemini(image_path, words)
        else:
            # Re-enter under the runner venv; it prints the normalized boxes JSON.
            proc = _run_under_runner(
                ["--locate", str(image_path), json.dumps([str(w) for w in words])],
                timeout=200,
            )
            tag = "LOCATE_JSON "
            line = next((ln for ln in proc.stdout.splitlines() if ln.startswith(tag)), None)
            norm = json.loads(line[len(tag):]) if line else None
    except Exception as e:  # noqa: BLE001 -- any browser/parse trouble -> fallback (logged)
        print(f"  [locate] vision word-box call failed ({e})", flush=True)
        norm = None

    if norm and len(norm) == len(words):
        out = []
        ok = True
        for word, b in zip(words, norm):
            try:
                nx, ny, nw, nh = float(b["x"]), float(b["y"]), float(b["w"]), float(b["h"])
            except (KeyError, TypeError, ValueError):
                ok = False
                break
            if not (0 <= nx <= 1 and 0 <= ny <= 1 and 0 < nw <= 1 and 0 < nh <= 1):
                ok = False
                break
            x = max(0, min(int(round(nx * img_w)), img_w - 1))
            y = max(0, min(int(round(ny * img_h)), img_h - 1))
            bw = max(1, min(int(round(nw * img_w)), img_w - x))
            bh = max(1, min(int(round(nh * img_h)), img_h - y))
            out.append({"text": str(word), "x": x, "y": y, "w": bw, "h": bh})
        if ok:
            return out
        print("  [locate] vision boxes were malformed/out-of-range", flush=True)
    elif norm is not None:
        print(f"  [locate] vision returned {len(norm)} boxes for {len(words)} words (mismatch)", flush=True)

    print("  [locate] -> FALLBACK to proportional char-count boxes (NOT vision-accurate)", flush=True)
    return _proportional_boxes(words, img_w, img_h)


def chat(prompt, timeout=180):
    """Free text chat via the logged-in Gemini sub (headless, Temporary Chat).

    Sends ``prompt`` as a single user turn and returns the assistant's text reply.
    Same persistent-profile + temp-chat recipe as generate(); no image. Used as the
    FREE fallback for the pipeline's text LLM calls (style bible, phrase grouping)
    so they don't cost API credits. Re-enters under the GEO runner venv when this
    process lacks Playwright. Returns the reply string; raises on failure.
    """
    if not _have_playwright():
        proc = _run_under_runner(["--chat", prompt], timeout=timeout + 60)
        marker = "CHAT_TEXT "
        for line in proc.stdout.splitlines():
            if line.startswith(marker):
                import base64 as _b64
                return _b64.b64decode(line[len(marker):]).decode("utf-8", "replace")
        raise RuntimeError("browser chat: no CHAT_TEXT in runner output")

    from playwright.sync_api import sync_playwright
    _clear_singleton_locks()
    reply = ""
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            USER_DATA, channel="chrome", headless=_HEADLESS, device_scale_factor=1,
            args=["--disable-blink-features=AutomationControlled", "--no-first-run",
                  "--no-default-browser-check"],
            viewport={"width": 1100, "height": 1500},
        )
        ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            page.goto("https://gemini.google.com/app", wait_until="domcontentloaded")
            try:
                page.locator('[data-test-id="temp-chat-button"]').click(timeout=8000)
                page.wait_for_selector("text=Temporary chat", timeout=6000)
            except Exception:
                pass
            tb = _gemini_prompt_box(page)
            tb.click()
            page.keyboard.type(prompt, delay=1)
            time.sleep(1)
            page.keyboard.press("Enter")
            time.sleep(4)
            # Poll the last response until its text stops changing (stable ~2s).
            deadline = time.time() + timeout
            prev, stable_since = "", None
            while time.time() < deadline:
                try:
                    cur = page.evaluate(
                        """() => {
                            const mr = document.querySelectorAll('model-response');
                            const last = mr[mr.length - 1];
                            if (!last) return '';
                            return (last.querySelector('.markdown') || last).innerText || '';
                        }"""
                    ) or ""
                except Exception:
                    cur = ""
                low = cur.lower()
                # don't accept Gemini's web-search / thinking PLACEHOLDERS as the reply
                placeholder = (("searching the web" in low or "just a sec" in low) and len(cur) < 200) \
                    or low.strip() in ("gemini said", "")
                if cur and cur == prev and not placeholder:
                    if stable_since is None:
                        stable_since = time.time()
                    elif time.time() - stable_since >= 3.0:   # web answers stream slowly
                        reply = cur
                        break
                else:
                    stable_since = None
                    prev = cur
                time.sleep(0.5)
            if not reply:
                reply = prev
        finally:
            ctx.close()
    reply = (reply or "").strip()
    if not reply:
        raise RuntimeError("browser chat returned empty reply")
    return reply


def _locate_gemini(image_path, words):
    """Ask Gemini (headless, Temporary Chat) for one normalized box per word.

    Returns a list of {x,y,w,h} normalized dicts (same order as ``words``) or None.
    Uses the same persistent profile + temp-chat recipe as ``generate``.
    """
    import json as _json
    from playwright.sync_api import sync_playwright

    instruction = (
        "This image contains exactly one short phrase rendered as the bright, "
        "glowing text. For EACH word below, give its tight bounding box around that "
        "word's glyphs, NORMALIZED to the image (x,y = top-left as fractions 0..1; "
        "w,h = width,height as fractions 0..1). Return STRICT JSON only, no prose, "
        'of the shape {"boxes":[{"text":"<word>","x":..,"y":..,"w":..,"h":..}, ...]}, '
        "one entry per word, in this exact order:\n"
        + _json.dumps([str(w) for w in words], ensure_ascii=False)
    )

    out_boxes = None
    _clear_singleton_locks()
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            USER_DATA, channel="chrome", headless=_HEADLESS, device_scale_factor=2,
            args=["--disable-blink-features=AutomationControlled", "--no-first-run",
                  "--no-default-browser-check"],
            viewport={"width": 1100, "height": 1500},
        )
        ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            page.goto("https://gemini.google.com/app", wait_until="domcontentloaded")
            try:
                page.locator('[data-test-id="temp-chat-button"]').click(timeout=8000)
                page.wait_for_selector("text=Temporary chat", timeout=6000)
            except Exception:
                pass
            # attach the image, then the instruction
            try:
                page.set_input_files('input[type="file"]', str(image_path))
                time.sleep(3)
            except Exception:
                pass
            tb = page.get_by_role("textbox", name="Enter a prompt for Gemini")
            tb.wait_for(timeout=20000)
            tb.click()
            page.keyboard.type(instruction, delay=2)
            time.sleep(1)
            page.keyboard.press("Enter")
            time.sleep(4)
            deadline = time.time() + 120
            text = ""
            while time.time() < deadline:
                try:
                    text = page.evaluate(
                        """() => {
                            const mr = document.querySelectorAll('model-response');
                            const last = mr[mr.length - 1];
                            return last ? last.innerText : '';
                        }"""
                    ) or ""
                except Exception:
                    text = ""
                if "}" in text and "x" in text:
                    break
                time.sleep(2)
        finally:
            ctx.close()

    if not text:
        return None
    import re as _re
    m = _re.search(r"\{.*\}", text, _re.DOTALL)
    if not m:
        return None
    try:
        data = _json.loads(m.group(0))
    except Exception:
        return None
    boxes = data.get("boxes") if isinstance(data, dict) else data
    if not isinstance(boxes, list):
        return None
    return boxes


def _cli(argv):
    """CLI used both directly AND as the runner re-entry point:

      generate:  python -m pipeline.providers.browser "<prompt>" <out_path> [WxH]
      locate:    python -m pipeline.providers.browser --locate <image_path> '<json words>'
                 -> prints a line 'LOCATE_JSON <normalized boxes JSON>'

    When invoked under the GEO runner venv, Playwright IS importable, so the
    real generate()/locate() bodies run here (no infinite re-entry).
    """
    if argv and argv[0] == "--chat":
        if len(argv) < 2:
            print("usage: --chat '<prompt>'", file=sys.stderr)
            return 2
        import base64 as _b64
        reply = chat(argv[1])
        # base64 so multi-line replies survive the runner's line-based stdout parse.
        print("CHAT_TEXT " + _b64.b64encode(reply.encode("utf-8")).decode("ascii"), flush=True)
        return 0

    if argv and argv[0] == "--locate":
        if len(argv) < 3:
            print("usage: --locate <image_path> '<json words>'", file=sys.stderr)
            return 2
        image_path = argv[1]
        words = json.loads(argv[2])
        # Ask Gemini for normalized boxes (this process has Playwright). Emit the
        # raw normalized dicts so the caller can scale to its own image size.
        try:
            norm = _locate_gemini(image_path, words)
        except Exception as e:  # noqa: BLE001
            print(f"LOCATE_ERR {e}", file=sys.stderr)
            norm = None
        print("LOCATE_JSON " + json.dumps(norm if norm is not None else []), flush=True)
        return 0

    args = list(argv)
    ref = None
    if "--ref" in args:
        i = args.index("--ref")
        ref = args[i + 1]
        del args[i:i + 2]
    if len(args) < 2:
        print(
            'usage: python -m pipeline.providers.browser "<prompt>" '
            "<out_path> [WxH] [--ref <image>]   |   --locate <image_path> '<json words>'",
            file=sys.stderr,
        )
        return 2
    prompt = args[0]
    out_path = args[1]
    size = args[2] if len(args) > 2 else DEFAULT_SIZE
    path = generate(prompt, out_path, size=size, ref=ref)
    print(f"OK {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli(sys.argv[1:]))
