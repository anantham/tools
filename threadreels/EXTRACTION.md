# Public extraction boundary

The public package is the future source of truth for reusable reel machinery. Private
projects consume a pinned release; they do not maintain a second editable copy.

## Initial audit

| Area | Decision | Required work |
|---|---|---|
| `caption_render`, `reel_finish`, `build_sequence`, `plan_timeline`, `parse_thread` | extract | port current fixes behind package APIs and synthetic tests |
| `burn_subs`, `qa_reel`, `stills_to_shots`, `ledger` | extract | remove working-directory assumptions |
| `enroll_voices`, `narrate`, `make_edls`, `make_arc`, `studio`, `publish_youtube` | refactor then extract | read the project registry instead of importing private constants |
| `gen_clips`, `gen_stills` | refactor then extract | use the public provider protocol / browser-llm API |
| `build_arc_doc`, `shot_plan`, `facets`, card dictionaries | split | public renderer/schema; private production data |
| `login_lane`, `clone_sweep` | keep private | contains operator/account or voice-specific assumptions |
| scripts, prompts, EDLs, sources, voices, logs, generated media | keep private | project content, personal data or production evidence |

## Promotion rule

No automation pushes private files into this repository. Generic changes are developed
on a public branch, tested against synthetic fixtures here and optionally exercised by a
private integration checkout. Publication always goes through a reviewed pull request.

The CI boundary scan rejects private imports, credential-shaped tokens, personal voice
paths, absolute macOS home paths, large files and media inside the package/example tree.
