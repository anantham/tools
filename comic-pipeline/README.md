# comic-pipeline

The thin layer that turns [`browser-llm`](../browser-llm) (the image engine) into a comic
**pipeline**: write your storyboard as one JSON manifest, render every panel, and review the
whole thing as a scrollable board or a flippable PDF.

```
write storyboard.json  →  python render.py  →  python board.py / pdf.py  →  review  →  fix prompts  →  repeat
```

- **`render.py`** — submits every panel in the manifest to a running browser-llm and downloads
  the finished PNGs into `out/` (monitors by file, re-fires misses, drops the ref on the last try).
- **`board.py`** — manifest + `out/` → `board.html` (every panel, caption, note; click to zoom).
- **`pdf.py`** — manifest + `out/` → `draft.pdf` (cover, page dividers, one panel per page).
- **`manifest.schema.md`** — the panel format. **`example/storyboard.json`** — a 3-panel demo.

Requirements: Python 3.10+, `pillow` (`pip install pillow`) for board/pdf, and a running
browser-llm (which brings `playwright`). Env: `BROWSER_LLM_URL` (default `http://localhost:8777`),
`COMIC_OUT` (default `./out`).

---

# SETUP GUIDE — for the coding agent doing this for its human

**You are an AI coding agent. Your human wants to make comics using their own AI image
subscriptions. Set up this two-part toolchain for them.** Work through these steps; a few of
them only the human can do (the interactive logins) — guide them, don't try to do those yourself.

### What this is
Two folders: **`browser-llm/`** drives the human's *logged-in* Gemini / ChatGPT / Grok browser
sessions through Playwright (no API keys — their own subscriptions). **`comic-pipeline/`** (here)
runs a storyboard through it and assembles the review. The human supplies three things you cannot:
the **subscriptions**, the **one-time logins**, and the **creative work** (story, prompts, art
direction). You supply the wiring and the iteration.

### Step 1 — install
```bash
pip install -r ../browser-llm/requirements.txt   # fastapi, uvicorn, playwright, pillow
playwright install chromium
```
macOS is the smoothest host (Gemini's image creation requires a *headed* Chrome window; headless
servers are awkward for that). If the human is on Linux/Windows, tell them Gemini lanes may need a
real desktop session.

### Step 2 — find out which subscriptions they have, then write `accounts.json`
**Ask the human which they pay for / can log into:** ChatGPT (Plus or free), Gemini, SuperGrok.
Then create `../browser-llm/accounts.json` (copy `accounts.example.json`) with one entry per lane
they actually have. Notes you must apply:
- **Gemini lanes need `"env": {"BLLM_BROWSER_HEADLESS": "0"}`** (a Chrome window will appear).
- They can have **multiple accounts per provider** — use distinct `profile` names (`chatgpt.com`,
  `chatgpt.com-2`); more lanes = more throughput and fewer rate-limit stalls.
- `label` is just a human-readable tag. Don't put emails or anything private in there.
Don't invent accounts they don't have — only list lanes they'll actually log in.

### Step 3 — the human logs each account in ONCE (interactive — you cannot do this for them)
For each lane, run its provider once; a real Chrome window opens; **the human signs in** (and
clears any captcha), then presses **Ctrl-C**. The login persists in `~/.atlas/browser-state/<profile>`.
```bash
cd ../browser-llm
python -m providers.chatgpt "hello" /tmp/x.png chatgpt.com Square      # log in, then Ctrl-C
BLLM_GEMINI_PROFILE=~/.atlas/browser-state/gemini.google.com \
  python -m providers.browser "draw a red circle" /tmp/y.png 1024x1024  # gemini, headed
python -m providers.grok_browser "a red circle" /tmp/z.png grok.com
```
Walk them through this lane by lane. Re-do it whenever a lane later reports `needs_relogin`.

### Step 4 — start the engine
```bash
cd ../browser-llm && python server.py            # http://127.0.0.1:8777  (live job table)
```
Confirm `GET /accounts` lists their lanes with no `needs_relogin`.

### Step 5 — turn their story into a manifest
Read `manifest.schema.md`. Help the human convert their script/storyboard into a
`storyboard.json` (you can draft it from their outline — one panel object per shot, with a
`prompt`, an `out` filename, and a `caption`). Keep prompts ending in `No text.` (lettering is
added in layout, not generated). For recurring characters, render one good version, save it as a
`ref`, and add `"ref": "refs/<name>.png"` to later panels.

### Step 6 — render and review
```bash
cd ../comic-pipeline
python render.py example/storyboard.json     # smoke-test on the demo first
python board.py  example/storyboard.json     # open board.html
python render.py storyboard.json             # then their real one
python board.py storyboard.json && python pdf.py storyboard.json
```
`render.py` only renders panels whose file is missing, so fixing a few prompts and re-running is
cheap. Re-run `board.py`/`pdf.py` to refresh the review.

### Gotchas to expect (so you don't misdiagnose)
- **Browser lanes are slow and flaky** — minutes per image, occasional failures; the server
  auto-retries on another lane. Be patient; don't treat a single failure as broken.
- **Gemini** must run headed (Step 2) or it silently refuses image creation.
- **Grok** can't do `landscape` and has no `ref` support — the server routes around both.
- **Reference uploads are the flakiest step** (a file-input that sometimes times out); `render.py`
  drops the ref on its final round so a panel still lands (re-add the ref and re-render for the
  locked face once the lane's behaving).
- **Monitor by output file**, not job status — a lane often reports done only once the PNG lands;
  `render.py` already does this.
- **Rate limits / sign-outs** put a lane on a ~30-min cooldown (visible in `GET /accounts`); more
  accounts per provider smooths this.

### What you must NOT do
- Don't log into the human's accounts for them or handle their credentials — the logins are
  interactive and theirs.
- Don't commit `~/.atlas/browser-state/`, their `accounts.json`, or `out/` (all gitignored).
- Don't promise the tooling makes the comic — it executes a storyboard. The story, the prompt
  craft, and the art direction are the human's.

> ⚠️ This automates logged-in third-party accounts, which may conflict with those services' terms
> of use. The human uses their own accounts at their own risk.
