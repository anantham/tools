# tools

Small standalone tools. `session-planner` is a single self-contained file with no build step
(open and use); `browser-llm` is a Python service with a setup step of its own, and
`comic-pipeline` is a thin layer on top of it.

## session-planner

A week (Mon–Sun) time-blocking planner. Drag colour-coded session cards from a tray onto
open time; block off recurring commitments (sleep, meals, breaks); everything snaps to 5 min.

- **Open:** `session-planner/index.html` — just double-click it (self-contained HTML, no server/build).
- **Sessions:** `+ Session` makes a card (name, colour, duration) → drag it onto a free slot.
  Move it, resize via the bottom handle, double-click to edit, or drag it back to the tray to
  un-place it. Drops onto blocked time or another session are rejected.
- **Block off time:** drag down on empty grid to paint a busy region. On a block: **↻** repeats it
  every day, **✕** unblocks, the bottom edge resizes, drag the body to move it, double-click to rename.
- **Persistence:** auto-saves to your browser's `localStorage`. Use Export / Import (JSON) to move a
  plan between machines or back it up.

## browser-llm

A tiny FastAPI factory that turns a prompt into a PNG by driving **logged-in Gemini / ChatGPT / Grok
web sessions** through Playwright (no API keys — your own browser logins). Load-balances across
accounts with per-lane queues, auto-retry, sign-out / rate-limit cooldowns, and self-sharpening ETAs.

- **Setup:** `pip install -r browser-llm/requirements.txt && playwright install chromium`, then
  `cp accounts.example.json accounts.json`, log each profile in once, and `python server.py`.
- See `browser-llm/README.md` for the API, config, and the per-provider gotchas.
- ⚠️ Automates logged-in third-party accounts (possible ToS conflict) — your own accounts, your own
  risk; sessions live in `~/.atlas/browser-state/` and are never committed.

## comic-pipeline

A thin layer that turns `browser-llm` (the image engine) into a comic **pipeline**: write your
storyboard as one JSON manifest, render every panel, and review the whole thing as a scrollable
board or a flippable PDF.

```
write storyboard.json  →  python render.py  →  python board.py / pdf.py  →  review  →  fix prompts  →  repeat
```

- **`render.py`** — submits every panel in the manifest to a running browser-llm and downloads the
  finished PNGs into `out/`.
- **`board.py`** — manifest + `out/` → `board.html` (every panel, caption, note; click to zoom).
- **`pdf.py`** — manifest + `out/` → `draft.pdf` (cover, page dividers, one panel per page).
- **`manifest.schema.md`** is the panel format; **`example/storyboard.json`** is a 3-panel demo.
- Requirements: Python 3.10+, `pillow`, and a running browser-llm. See `comic-pipeline/README.md`.

## threadreels

Tweet thread → narrated, captioned 9:16 video. Ten plain-Python tools around one idea:
**write and record the narration first, then build the edit against its word timings.**
Forced alignment (`plan_timeline.py`) converts the VO into the source clip's clock;
`build_sequence.py` cuts passages from many AI-generated takes via a text EDL ("there
are no failed takes, only passages"); `reel_finish.py` piecewise-retimes so each visual
lands on the phrase that names it, burns captions, normalises loudness, and refuses to
render a picture shorter than its narration. Plus: a shot library and a prompt-forensics
page (every instruction scored against the footage it produced), a generated arc
document that cannot go stale, and a localhost voice-enrollment page with a
transcript-match score. See `threadreels/README.md` for the layout contract and deps
(ffmpeg, mlx-audio, stable-ts).

The reusable engine is now being consolidated behind an installable Python package and
reviewed public/private boundary. The original scripts remain available while subsystems
move incrementally; see `threadreels/EXTRACTION.md` for status and safety rules.
