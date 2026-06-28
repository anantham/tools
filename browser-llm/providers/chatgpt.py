"""ChatGPT (GPT-image) browser provider — logged-in profile, HEADED (Cloudflare
blocks headless). Generates a full-res image and saves it.

CURRENT flow (re-probed 2026-06-13, post-Pulse UI — see comic/tools/probe_chatgpt_ui.py):
  open chatgpt.com -> (force base chat if stuck in a custom GPT) -> type a prompt
  that LEADS WITH an image directive ("Create a tall portrait 3:4 image: ...") so
  GPT-image generates inline -> wait for a NEW large image to appear -> the inline
  <img> src IS the full-res file (backend-api/estuary/content, ~1086x1448) -> fetch
  its bytes. No "Create an image" chip, no aspect dropdown, no viewer Save button,
  no reload — all of those broke or vanished in the Pulse redesign.

Robustness rules learned the hard way:
  - aspect is set in PROMPT TEXT, never via a UI dropdown (selectors churn).
  - the generated image is detected as a NEW image src that appeared AFTER we sent
    (snapshot-before-send): this excludes Pulse home-feed cards AND an uploaded
    reference image, without depending on a DOM message-role (the gen img's role
    is 'none' in the new UI).
  - mode picker (the composer's High/Instant/etc) is BEST-EFFORT, never blocks.

  uv run --project <GEO_RUNNER> python -m pipeline.providers.chatgpt "<prompt>" /abs/out.png [profile] [aspect] [ref|-] [mode]
"""
import os, sys, time, re, base64, pathlib, hashlib
from playwright.sync_api import sync_playwright

DEFAULT_PROFILE = "chatgpt.com"
DEFAULT_ASPECT = "Portrait 3:4"

# Large, non-avatar images currently on the page (candidate generations/previews).
GEN_SRCS = ("()=>[...document.querySelectorAll('main img, img')]"
            ".filter(im=>im.naturalWidth>=400 && !/avatar|profile/i.test(im.src||''))"
            ".map(im=>im.src)")
# The generation lands inside an ASSISTANT turn. An attached reference is echoed back
# inside a USER turn at a fresh url within ~1s (the generation takes ~40s), and is
# served from the SAME oaiusercontent/backend-api hosts as a real output — so URL
# alone cannot tell them apart. Role can. Scope capture to assistant turns and exclude
# user-turn images, else we grab our own uploaded reference back (the ref-capture bug).
ASSIST_SRCS = ("()=>[...document.querySelectorAll('[data-message-author-role=assistant] img')]"
               ".filter(im=>im.naturalWidth>=400 && !/avatar|profile/i.test(im.src||''))"
               ".map(im=>im.src)")
USER_SRCS = ("()=>[...document.querySelectorAll('[data-message-author-role=user] img')]"
             ".filter(im=>im.naturalWidth>=64).map(im=>im.src)")
# Candidates WITH dims, so we can drop the echoed reference by its native size. The
# echo always arrives at the ref's exact pixel dimensions (ChatGPT re-encodes it, so
# bytes differ but dims don't); a real generation is a different, larger size.
CANDS_JS = """(before)=>{
    const userset=new Set([...document.querySelectorAll('[data-message-author-role=user] img')].map(i=>i.src));
    let pool=[...document.querySelectorAll('[data-message-author-role=assistant] img')];
    if(!pool.length) pool=[...document.querySelectorAll('main img, img')];
    return pool.filter(im=>im.naturalWidth>=400 && !/avatar|profile/i.test(im.src||'')
                && !before.includes(im.src) && !userset.has(im.src))
               .map(im=>({src:im.src,w:im.naturalWidth,h:im.naturalHeight}));}"""


def _dims_from_bytes(b):
    """(w,h) of PNG/JPEG bytes without PIL; None if unknown."""
    try:
        if b[:8] == b"\x89PNG\r\n\x1a\n":
            return (int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big"))
        if b[:2] == b"\xff\xd8":  # JPEG: scan SOF markers
            i = 2
            while i < len(b) - 9:
                if b[i] != 0xFF: i += 1; continue
                m = b[i + 1]
                if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                    return (int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big"))
                i += 2 + int.from_bytes(b[i + 2:i + 4], "big")
    except Exception: pass
    return None


def _img_dims(path):
    """(w,h) of a PNG/JPEG file without PIL; None if unknown."""
    try: return _dims_from_bytes(pathlib.Path(path).read_bytes())
    except Exception: return None


class ChatGPTLimit(RuntimeError):
    """Rate/usage limit — caller should back off / switch accounts / resume."""
class ChatGPTContent(RuntimeError):
    """Content-policy refusal (copyright/policy). NOT a limit — reword / other account."""


def _clear_locks(ud):
    for n in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        try: os.unlink(os.path.join(ud, n))
        except OSError: pass


def _debug_dir():
    d = os.environ.get("BLLM_DEBUG_DIR") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "debug", "chatgpt")
    os.makedirs(d, exist_ok=True)
    return d


def _debug_capture(page, tag):
    """On ANY failure, save a screenshot + a dump of visible controls so a future UI
    shift is traceable. Best-effort; never raises."""
    import json as _j
    try:
        base = os.path.join(_debug_dir(), time.strftime("%Y%m%d-%H%M%S") + "_" + tag)
        try: page.screenshot(path=base + ".png", full_page=True)
        except Exception:
            try: page.screenshot(path=base + ".png")
            except Exception: pass
        info = {"tag": tag, "url": getattr(page, "url", "")}
        try:
            info["controls"] = page.evaluate(
                """()=>[...document.querySelectorAll('button,[role=button],[role=menuitem],a[href],[aria-label],[data-testid]')]
                    .filter(e=>e.offsetParent!==null).slice(0,90)
                    .map(e=>({t:e.tagName.toLowerCase(), aria:e.getAttribute('aria-label')||'',
                              test:e.getAttribute('data-testid')||'', text:(e.innerText||'').trim().slice(0,40)}))""")
        except Exception as e:
            info["controls_error"] = str(e)[:200]
        with open(base + ".json", "w") as f:
            _j.dump(info, f, indent=2)
        print(f"  [chatgpt] DEBUG capture -> {base}.png", flush=True)
    except Exception as e:
        print(f"  [chatgpt] debug capture failed: {str(e)[:140]}", flush=True)


def _big_img_count(page):
    try:
        return page.evaluate("()=>[...document.querySelectorAll('main img, img')]"
                             ".filter(i=>i.naturalWidth>=400 && !/avatar|profile/i.test(i.src||'')).length")
    except Exception:
        return 0


def _ensure_temporary(page):
    """Keep the user's ChatGPT history CLEAN by running every render in Temporary Chat
    (the parallel of Gemini's temp-chat). We navigate with ?temporary-chat=true; confirm
    the UI honored it, and if not, click the temp toggle. Logs ON/OFF loudly so a silent
    fall-back to a persisted chat is never invisible."""
    def _on():
        try:
            return bool(page.evaluate(
                """() => [...document.querySelectorAll('[aria-label],[data-testid],h1,h2,div,span,p')]
                    .some(e => /temporary chat/i.test((e.getAttribute&&e.getAttribute('aria-label'))||'')
                            || /temporary chat/i.test((e.getAttribute&&e.getAttribute('data-testid'))||'')
                            || /temporary chat/i.test(e.textContent||''))"""))
        except Exception:
            return False
    if _on():
        print("  [chatgpt] temporary chat: ON (history not persisted)", flush=True)
        return True
    for sel in ('button[aria-label*="Temporary" i]', '[data-testid*="temporary" i]', 'button:has-text("Temporary")'):
        try:
            el = page.locator(sel).first
            if el.count() and el.is_visible():
                el.click(); time.sleep(1.5); break
        except Exception:
            pass
    on = _on()
    print(f"  [chatgpt] temporary chat: {'ON (history not persisted)' if on else 'OFF — could NOT confirm; history MAY persist'}", flush=True)
    return on


def _ensure_clean_chat(page):
    """Guarantee a BLANK new chat. ChatGPT restores the last conversation, which may
    be (a) a custom GPT (.../g/g-...) that can't gen images, or (b) an OLD chat whose
    images get mistaken for our generation (observed 2026-06-13: repub restored a
    prior Meera chat and we captured that old render). Open fresh chats until the
    canvas has zero large images and we're on the base assistant."""
    for _ in range(4):
        has_box = page.locator("#prompt-textarea, div[contenteditable=true]").first.count() > 0
        if has_box and "/g/" not in page.url and _big_img_count(page) == 0:
            return True
        opened = False
        for sel in ('[data-testid="create-new-chat-button"]', 'a[href="/"]', 'button[aria-label*="New chat" i]'):
            try:
                el = page.locator(sel).first
                if el.count() and el.is_visible():
                    el.click(); opened = True; time.sleep(1.5); break
            except Exception:
                pass
        if not opened:
            try: page.keyboard.press("Meta+Shift+O"); time.sleep(1.5)
            except Exception: pass
        for _ in range(8):
            time.sleep(1)
            if page.locator("#prompt-textarea, div[contenteditable=true]").first.count() > 0: break
    return _big_img_count(page) == 0


def _aspect_directive(aspect):
    a = (aspect or "").lower()
    if "land" in a or "16:9" in a or "3:2" in a or "wide" in a:
        return "a wide landscape 16:9"
    if "squ" in a or "1:1" in a:
        return "a square 1:1"
    if "9:16" in a or "story" in a or "vert" in a:
        return "a tall vertical 9:16"
    return "a tall portrait 3:4"   # default — matches the comic baseline


def _lead_with_directive(prompt, aspect):
    """GPT-image generates only when the message reads as an image request. Prepend
    'Create <ar> image: ' unless the prompt already opens with a create-verb."""
    if re.match(r"\s*(create|generate|make|draw|paint)\b", prompt, re.I):
        return prompt
    return f"Create {_aspect_directive(aspect)} image: {prompt}"


def generate(prompt, out_path, profile=DEFAULT_PROFILE, aspect=DEFAULT_ASPECT, timeout=780,
             ref=None, mode=None):
    """Generate one image and save the full-res file to ``out_path``. ``ref``:
    optional reference image attached before the prompt. Returns True on success.
    HEADED (a Chrome window appears)."""
    ud = os.path.expanduser(f"~/.atlas/browser-state/{profile}")
    _clear_locks(ud)
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            ud, channel="chrome", headless=False, accept_downloads=True, device_scale_factor=2,
            args=["--disable-blink-features=AutomationControlled", "--no-first-run", "--no-default-browser-check"],
            viewport={"width": 1280, "height": 1600})   # tall: a long prompt must not push the SEND button below the fold
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            return _run(page, prompt, out_path, aspect, timeout, ref=ref, mode=mode)
        finally:
            ctx.close()


def _run(page, prompt, out_path, aspect, timeout, ref=None, mode=None):
    page.goto("https://chatgpt.com/", wait_until="domcontentloaded")
    for _ in range(15):
        time.sleep(2)
        if page.locator("#prompt-textarea, div[contenteditable=true]").first.count() > 0:
            break
    # IMPORTANT: ChatGPT image-gen does NOT work in Temporary Chat — it refuses and writes a text
    # prompt instead. So we MUST use a regular chat. (To keep history clean: delete-after-capture,
    # not temp chat — see _delete_current_chat, a TODO.)
    # CLEAN CANVAS: blank new chat with no restored images (custom GPT or old convo).
    if not _ensure_clean_chat(page):
        print("  [chatgpt] could not reach a blank chat (restored images persist) -> ABORT", flush=True)
        _debug_capture(page, "dirty_canvas")
        return False

    box = page.locator("#prompt-textarea, div[contenteditable=true]").first
    if box.count() == 0:
        print("  [chatgpt] SIGNED OUT or Cloudflare challenge — composer not found; lane needs re-login", flush=True)
        _debug_capture(page, "no_composer")
        return False

    # mode picker (composer shows High/Instant/etc — vocab changes): BEST-EFFORT only.
    if mode:
        try:
            btn = page.get_by_role("button", name=re.compile(rf"\b{re.escape(mode)}\b", re.I)).last
            if btn.count() and btn.is_visible():
                btn.click(); time.sleep(0.6)
                item = page.locator(f'[role=menuitem]:has-text("{mode}"), [role=menuitemradio]:has-text("{mode}"), [role=option]:has-text("{mode}")').first
                if item.count(): item.click(timeout=3000); time.sleep(0.5)
                print(f"  [chatgpt] mode -> {mode}", flush=True)
        except Exception:
            print("  [chatgpt] mode set skipped (selector moved); account default applies", flush=True)

    if ref:
        # Attach the reference BEFORE the prompt; verify the upload settled (a blind
        # sleep sent prompts mid-upload -> off-character output). Abort if unconfirmed.
        try:
            page.set_input_files('input[type="file"]', str(ref))
            deadline = time.time() + 60; settled = False
            while time.time() < deadline:
                time.sleep(0.5)
                state = page.evaluate("""()=>{
                    const prog=document.querySelector('[role=progressbar]');
                    const up=[...document.querySelectorAll('div,span')].some(e=>/uploading/i.test(e.textContent||'')&&e.offsetParent!==null);
                    const thumb=document.querySelector('[data-testid*="attachment"], img[alt*="attach" i], button[aria-label*="remove" i], input[type=file]~* img');
                    return {busy:!!prog||up, thumb:!!thumb};}""")
                if state["thumb"] and not state["busy"]: settled = True; break
            if not settled:
                print("  [chatgpt] ref upload did not settle in 60s -> ABORT", flush=True)
                _debug_capture(page, "ref_upload_stuck"); return False
            time.sleep(1)
            print(f"  [chatgpt] ref uploaded + settled: {ref}", flush=True)
        except Exception as e:
            print(f"  [chatgpt] ref attach FAILED ({str(e)[:100]}) -> ABORT", flush=True)
            _debug_capture(page, "ref_attach_fail"); return False

    ref_dims = _img_dims(ref) if ref else None  # the size the echoed reference will be
    def _is_echo(c):  # drop any candidate that is the reference echoed back
        return ref_dims is not None and (c.get("w"), c.get("h")) == ref_dims

    # SNAPSHOT existing large-image srcs (Pulse cards, an attached ref) so we only
    # ever accept an image that appears AFTER we send.
    try: before = set(page.evaluate(GEN_SRCS) or [])
    except Exception: before = set()

    typed = _lead_with_directive(prompt, aspect)

    def _composer_text():
        try:
            return (page.evaluate("()=>{const b=document.querySelector('#prompt-textarea, div[contenteditable=true]');"
                                  "return b?(b.innerText||b.value||''):''}") or "").strip()
        except Exception:
            return ""

    # CLEAR the composer robustly + VERIFY empty (stale text was concatenating into a DOUBLED prompt).
    box.click(); time.sleep(0.2)
    for _ in range(5):
        page.keyboard.press("Meta+A"); page.keyboard.press("Backspace"); time.sleep(0.2)
        if len(_composer_text()) < 5: break
    # type, then verify it's our prompt ONCE (not doubled / not truncated); re-clear+retype once if off
    page.keyboard.type(typed, delay=1); time.sleep(0.6)
    if not (0.8 * len(typed) <= len(_composer_text()) <= 1.4 * len(typed)):
        box.click()
        for _ in range(5):
            page.keyboard.press("Meta+A"); page.keyboard.press("Backspace"); time.sleep(0.2)
            if len(_composer_text()) < 5: break
        page.keyboard.type(typed, delay=1); time.sleep(0.6)

    # SEND — scroll the composer + send button into view (a long prompt drops the button below the fold),
    # click it (Enter + JS-dispatch fallbacks), then VERIFY GENERATION ACTUALLY STARTED (a stop/streaming
    # control appears, or composer empties AND an assistant turn shows). Do NOT assume the click worked:
    # if generation never begins, re-send; abort loudly (with a screenshot) if it never starts.
    def _generating():
        try:
            return bool(page.evaluate("""()=>!!document.querySelector(
                '[data-testid="stop-button"], button[aria-label*="Stop" i], .result-streaming, [data-testid*="stop"]')"""))
        except Exception:
            return False
    def _assistant_started():
        try:
            return bool(page.evaluate("()=>document.querySelectorAll('[data-message-author-role=assistant]').length>0"))
        except Exception:
            return False

    started = False
    for attempt in range(4):
        try: box.scroll_into_view_if_needed(timeout=2000)
        except Exception: pass
        clicked = False
        for sel in ('[data-testid="send-button"]', '[data-testid="composer-send-button"]',
                    'button#composer-submit-button', 'button[aria-label*="Send" i]'):
            try:
                b = page.locator(sel).last
                if b.count():
                    try: b.scroll_into_view_if_needed(timeout=1500)
                    except Exception: pass
                    if b.is_visible() and b.is_enabled():
                        b.click(timeout=2000); clicked = True; break
            except Exception:
                pass
        if not clicked:
            try: page.keyboard.press("Enter")
            except Exception: pass
            try: page.evaluate("""()=>{const b=document.querySelector('[data-testid="send-button"],button[aria-label*="Send" i]'); if(b) b.click();}""")
            except Exception: pass
        for _ in range(8):                       # up to ~12s for generation to actually begin
            time.sleep(1.5)
            if _generating() or (len(_composer_text()) < 5 and _assistant_started()):
                started = True; break
        if started: break
        print(f"  [chatgpt] send attempt {attempt+1}: generation did NOT start; re-sending", flush=True)
    if not started:
        print("  [chatgpt] FAILED — generation never started (send button off-screen / unclickable) -> ABORT", flush=True)
        _debug_capture(page, "send_no_generation"); return False
    print(f"  [chatgpt] sent + GENERATION CONFIRMED started ({_aspect_directive(aspect)})", flush=True)

    # Wait for a NEW large image, bailing early on a refusal/limit text reply.
    _REFUSE = ("content polic", "copyright", "verbatim", "can't create", "cannot create", "can't generate",
               "cannot generate", "violate", "won't be able", "not able to create", "rate limit",
               "too many", "try again later", "limit reached", "more images", "usage limit")
    def _assistant_msg():
        try:
            return page.evaluate("""()=>{const a=[...document.querySelectorAll('[data-message-author-role=assistant]')];
                const l=a[a.length-1]; return l?(l.innerText||'').trim().slice(0,400):'';}""") or ""
        except Exception: return ""
    deadline = time.time() + timeout
    new_src = None; msg = ""
    while time.time() < deadline:
        # Candidates with dims; drop the echoed reference (== ref dims). Never break on
        # an echo — keep waiting for the real, differently-sized generation.
        try: cands = page.evaluate(CANDS_JS, list(before)) or []
        except Exception: cands = []
        fresh = [c for c in cands if c.get("src") and not _is_echo(c)]
        if fresh:
            fresh.sort(key=lambda c: c.get("w", 0), reverse=True)  # real gen is the larger image
            pref = [c for c in fresh if any(k in c["src"] for k in ("backend-api", "oaiusercontent", "/content"))]
            new_src = (pref[0] if pref else fresh[0])["src"]
            break
        msg = _assistant_msg()
        if msg and any(k in msg.lower() for k in _REFUSE):
            break
        time.sleep(3)

    if not new_src:
        low = (msg or _assistant_msg()).lower()
        if any(k in low for k in ("lyric", "verbatim", "copyright", "can't generate", "cannot generate",
                                  "can't create", "cannot create", "content polic", "violate", "won't be able")):
            print(f"  [chatgpt] CONTENT REFUSAL: {msg!r}", flush=True)
            _debug_capture(page, "content_refusal"); raise ChatGPTContent(msg or "content refusal")
        if re.search(r"\b(rate limit|too many|try again|upgrade|reached|temporarily|come back|more images|usage limit)\b", low):
            print(f"  [chatgpt] RATE LIMIT: {msg!r}", flush=True)
            _debug_capture(page, "rate_limit"); raise ChatGPTLimit(msg or "limit")
        print(f"  [chatgpt] no image within {timeout}s. said: {msg!r}", flush=True)
        _debug_capture(page, "no_image"); return False

    time.sleep(2)  # let the full-res settle
    # Re-resolve to the LARGEST current new image that is NOT the echoed reference.
    try:
        cands2 = [c for c in (page.evaluate(CANDS_JS, list(before)) or []) if not _is_echo(c)]
        cands2.sort(key=lambda c: c.get("w", 0), reverse=True)
        best = cands2[0] if cands2 else None
    except Exception: best = None
    src = (best or {}).get("src") or new_src

    # Fetch the bytes same-origin (carries session cookies) — this is the full file.
    data = page.evaluate("""async(u)=>{try{const r=await fetch(u);const b=await r.blob();
        return await new Promise(s=>{const f=new FileReader();f.onload=()=>s(f.result);f.readAsDataURL(b);});}
        catch(e){return null;}}""", src)
    if data and isinstance(data, str) and data.startswith("data:image"):
        captured = base64.b64decode(data.split(",", 1)[1])
        # Bulletproof ref-echo guard, on the SAVED BYTES (the DOM naturalWidth lies — it
        # reports a display size while the fetched blob is the reference's true size). If
        # the decoded image is the reference's exact dimensions, we grabbed our own
        # attachment back; fail so the caller's auto-retry re-attempts.
        if ref_dims and _dims_from_bytes(captured) == ref_dims:
            print(f"  [chatgpt] captured image is ref-sized {ref_dims} (ref-echo) -> FAIL for retry", flush=True)
            _debug_capture(page, "ref_echo"); return False
        pathlib.Path(out_path).write_bytes(captured)
        dims = f"{best['w']}x{best['h']}" if best else "?"
        print(f"  [chatgpt] saved full-res via inline src ({dims})", flush=True)
        return True
    # last resort: screenshot the element
    try:
        page.evaluate(f"""(u)=>{{const i=[...document.querySelectorAll('img')].find(x=>x.src===u); if(i) i.scrollIntoView();}}""", src)
        el = page.locator(f'img[src="{src}"]').first
        el.screenshot(path=str(out_path))
        print("  [chatgpt] saved via element screenshot (fetch failed)", flush=True)
        return True
    except Exception as e:
        print(f"  [chatgpt] could not extract image bytes ({str(e)[:80]})", flush=True)
        _debug_capture(page, "capture_fail"); return False


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print('usage: python -m pipeline.providers.chatgpt "<prompt>" <out_path> [profile] [aspect] [ref|-] [mode]')
        sys.exit(2)
    p = sys.argv[1]; out = sys.argv[2]
    prof = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_PROFILE
    asp = sys.argv[4] if len(sys.argv) > 4 else DEFAULT_ASPECT
    refimg = sys.argv[5] if len(sys.argv) > 5 and sys.argv[5] != "-" else None
    md = sys.argv[6] if len(sys.argv) > 6 else None
    ok = generate(p, out, prof, asp, ref=refimg, mode=md)
    print("OK" if ok else "FAIL", out)
