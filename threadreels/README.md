# threadreels — tweet thread → narrated vertical video

> **Migration status:** the flat scripts below are the original public extraction. A
> package foundation now lives in `src/threadreels/`; current private improvements are
> being promoted into it one reviewed subsystem at a time. See `EXTRACTION.md` for the
> boundary. The package contains no production scripts, prompts, voices or account data.

Ten small tools that together turn a written thread into captioned, voice-narrated
9:16 video, using AI video generation for footage and forced alignment to keep
words and pictures in lockstep. Extracted from a working pipeline (the living copy
develops in a private repo); everything here is plain Python + ffmpeg, no framework.

The design lessons these encode, hard-won:

- **The narration decides the shot plan, not the other way round.** Write and record
  the VO first; `plan_timeline.py` converts its word timings into the clock of the
  source clip, and the edit is built against those numbers.
- **Video models draw nouns, not verbs.** They render states and sets reliably, and
  sequences/processes/emptiness almost never. So sequencing lives in the edit:
  `build_sequence.py` cuts passages out of many generations (there are no failed
  takes, only passages) and `reel_finish.py` piecewise-retimes them so each visual
  event lands on the phrase that names it.
- **Every claim gets verified at the artifact.** TTS output is STT round-tripped;
  finished video is probed for duration/loudness; the docs are generated from the
  canonical files so they cannot drift.

## The tools

| tool | job |
|---|---|
| `reel_finish.py` | finish a reel: retime (uniform or `--anchor src:final` piecewise), burn forced-aligned captions (Pillow plates — works on ffmpeg builds without libass), normalise to −16 LUFS, refuse to render if the picture would be shorter than the narration |
| `build_sequence.py` | EDL (`clip in out` lines) → trim/scale/concat passages from many clips → hand to `reel_finish.py` |
| `plan_timeline.py` | force-align a VO against its authoritative script → phrase times in both the finished-reel clock and the source-clip clock (this is the anchor math) |
| `caption_render.py` | align + render per-phrase caption PNGs for overlay burn-in |
| `gen_cards.py` | end cards / annotation plates, letterspaced serif, auto-fit to frame width |
| `build_shot_library.py` | every clip you own → one browsable page: 16 timecoded frames per clip + notes on which passage is good for what |
| `build_forensics_page.py` | every prompt instruction scored against the footage it produced; the derived rules become the style law for the next prompt |
| `build_arc_doc.py` | compile the whole arc (scripts, prompts, EDLs, sourced descriptions) into one document from the canonical files — generated, never hand-edited, never stale |
| `parse_thread.py` | split a verbatim thread into posts, hash them, flag reels built on since-edited text |
| `enroll_voices.py` | localhost voice-recording page: teleprompter with script picker, record/review/keep in the browser, takes converted to 24 kHz WAV with an STT transcript-match score |

## Package foundation

Python 3.11+ projects can install this subdirectory as a package. The first public API
defines a safe project configuration and a provider interface; the media tools above
will move behind that API incrementally.

```bash
python -m pip install -e ./threadreels
threadreels validate threadreels/example/threadreels.toml
```

`threadreels.toml` owns reel identity, ordering and project paths. Private productions
keep their scripts, shot plans and provider credentials in their own repositories.

## Expected layout

The tools assume they sit in `tools/` under a working directory:

```
project/
├── tools/          ← these files
├── vo/             narration scripts (.txt) + takes (.wav)
├── prompts/        one generation prompt per clip
├── raw/            generated footage (+ derived/ crops, sheets/ thumbnails)
├── edls/           edit decisions: clip, in, out
├── cards/          end cards + annotations
├── captions/       a venv with stable-ts (`captions/.venv`) + plates/ cache
├── reels/ parts/ publish/   intermediates → deliverables
└── threads/        the verbatim source thread + the generated arc doc
```

## Dependencies

- `ffmpeg` / `ffprobe` (no libass needed — captions are Pillow overlays)
- [`mlx-audio`](https://github.com/Blaizzy/mlx-audio) for TTS (Apple Silicon; Qwen3-TTS, Kokoro, CSM-1B with `--ref_audio` voice anchoring)
- a venv at `captions/.venv` with `stable-ts[mlx]` + `Pillow` for forced alignment
- optionally a local OpenAI-compatible STT endpoint for transcript verification
  (any `POST /v1/audio/transcriptions`; the scripts default to `127.0.0.1:5095`)
