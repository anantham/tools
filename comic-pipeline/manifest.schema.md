# The storyboard manifest

One JSON file *is* your comic's storyboard-as-data. All three tools (`render.py`, `board.py`,
`pdf.py`) read it. Either a top-level object with a `panels` array, or just a bare array.

```json
{
  "title": "My Comic — draft",
  "panels": [ { ...panel... }, ... ]
}
```

## Panel fields

| field | required | what |
|---|---|---|
| `prompt` | **yes** | the image description sent to the model. End with `No text.` — lettering is added later, not generated. |
| `out` | **yes** | output filename, e.g. `"p1-1.png"`. Becomes `out/p1-1.png`. Use subfolders freely (`"act1/p1.png"`). |
| `id` | no | short label, e.g. `"1.1"` (shown on the board/PDF). |
| `page` | no | groups panels into pages on the board/PDF (e.g. `"1"`). |
| `section` | no | a page heading, e.g. `"Page 1 — the morning"` (overrides `page` for the heading). |
| `aspect` | no | `"portrait"` (default) · `"square"` · `"landscape"`. |
| `provider` | no | force a service: `"gemini"` · `"chatgpt"` · `"grok"`. Omit to let the server load-balance. |
| `account` | no | force an exact lane, e.g. `"chatgpt-2"` (from your `accounts.json`). |
| `ref` | no | a reference image path for character/style consistency (gemini & chatgpt only; **not** grok). |
| `mode` | no | chatgpt model mode, e.g. `"Instant"` / `"Thinking"`. |
| `caption` | no | the **copy/lettering** to set in layout. Prefix `machine`/`ui`/`screen` to render it in a mono UI style. |
| `note` | no | director's "what this panel shows" — appears under the image on the board/PDF, not in the art. |

## The loop

```bash
# 1. browser-llm running (see ../browser-llm)
python render.py storyboard.json     # -> out/<each panel.out>
python board.py  storyboard.json     # -> board.html   (scroll + zoom to review)
python pdf.py    storyboard.json     # -> draft.pdf    (flip through / share)
# fix prompts on the panels that missed, re-run render.py (it only renders what's absent)
```

**Character consistency:** render a character once you like, save it (e.g. `refs/hero.png`), then put
`"ref": "refs/hero.png"` on later panels so the model keeps the same face. One ref per panel.
