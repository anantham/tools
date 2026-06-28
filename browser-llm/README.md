# browser-llm

A tiny FastAPI factory that turns a text prompt into a PNG by driving **logged-in Gemini /
ChatGPT / Grok web sessions** through Playwright — no API keys, just your own browser logins.
You sign each account in once; the server load-balances across them with per-lane queues,
auto-retry, sign-out / rate-limit cooldowns, and ETAs that sharpen as jobs complete.

> ⚠️ **Read before using.** This automates **logged-in accounts on third-party services**, which
> may violate those services' terms of use. Use **your own** accounts, at your own risk. The browser
> profiles (cookies/sessions) live under `~/.atlas/browser-state/` — **never commit them**, and never
> commit your real `accounts.json`. Both are gitignored here. No keys or credentials are stored in
> this repo; you log in interactively in a real browser.

## Quick start

```bash
pip install -r requirements.txt
playwright install chromium

cp accounts.example.json accounts.json     # edit to your lanes (see below)

# Log each profile in ONCE — a real Chrome window opens; sign in, then Ctrl-C:
python -m providers.chatgpt "hello" /tmp/x.png chatgpt.com Square
python -m providers.browser  "draw a square red circle" /tmp/y.png 1024x1024   # BLLM_GEMINI_PROFILE=...
python -m providers.grok_browser "a red circle" /tmp/z.png grok.com

python server.py            # -> http://127.0.0.1:8777  (live job table)
```

```bash
# one image, with internal lane choice + failover:
curl -s -X POST localhost:8777/image -H 'content-type: application/json' \
  -d '{"prompt":"a watercolor sparrow on a wet traffic light","aspect":"landscape"}' -o out.png

# fire a batch (async; poll GET /jobs or watch the home page):
curl -s -X POST localhost:8777/batch -H 'content-type: application/json' \
  -d '{"jobs":[{"prompt":"...","account":"gemini-2","aspect":"portrait","out":"a.png"},
               {"prompt":"...","provider":"chatgpt","aspect":"square","out":"b.png","ref":"face.png"}]}'
```

## Accounts (`accounts.json`)

A list of lanes. `profile` is a folder name under `~/.atlas/browser-state/`; reuse the same profile
across lanes to share a login, or use suffixed profiles (`chatgpt.com-2`) for separate accounts.

```json
[{"id":"gemini-1","provider":"gemini","profile":"gemini.google.com","label":"acct-a","env":{"BLLM_BROWSER_HEADLESS":"0"}},
 {"id":"chatgpt-1","provider":"chatgpt","profile":"chatgpt.com","label":"acct-a"}]
```

## API

| route | what |
|---|---|
| `POST /generate` | `{prompt, provider?, account?, aspect:"portrait\|square\|landscape", out?, ref?, mode?}` → queued job |
| `POST /batch` | `{jobs:[<generate bodies>]}` |
| `POST /image` | `{prompt, aspect, attempts}` → long-polls, returns PNG bytes (handles cross-lane failover) |
| `GET /jobs`, `/jobs/{id}` | job state + elapsed/eta |
| `GET /accounts` | per-lane pending count, ETA, cooldown, `needs_relogin` |
| `GET /status`, `/failures`, `/files/<path>` | net status · last failures · serve an output file |

`ref` is a reference image for character/style consistency (gemini & chatgpt only — grok has no ref).
`mode` (chatgpt) selects the model mode, e.g. `Instant` / `Thinking`.

## Config (env)

| var | default | |
|---|---|---|
| `BROWSER_LLM_ACCOUNTS` | `./accounts.json` (else `accounts.example.json`) | lane config |
| `BROWSER_LLM_OUT` | `./out` | output dir (all `out` paths are confined here) |
| `BROWSER_LLM_STATE` | `~/.atlas/browser-state` | persistent browser profiles |
| `BROWSER_LLM_PORT` | `8777` | |
| `BLLM_BROWSER_HEADLESS` | `1` | set `0` **per lane** to force a headed Chrome |

## Notes & gotchas (learned the hard way)

- **Gemini image creation needs a headed (non-headless) Chrome** — run gemini lanes with
  `BLLM_BROWSER_HEADLESS=0` (a window appears) or it silently refuses.
- **Grok** can't capture landscape (its filter only accepts `h≥w`) and has no reference-image support.
- **`/batch` is async** — a job often reports `done` only after the file lands; monitor by the **output
  file** (size + mtime), not just status. A browser sometimes writes the image and *then* hangs at
  close; the server detects that (image-on-disk after a timeout) and counts it as success.
- **Reference-image uploads are flaky** (the provider waits on a file-input that occasionally times
  out); the server auto-retries on another lane.
- Providers are invoked as subprocesses (`python -m providers.<name>`), so each render gets a fresh
  browser — which doubles as the recovery for "the image didn't load."

## License

MIT — see [LICENSE](LICENSE) (fill in the copyright holder).
