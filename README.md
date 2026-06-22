# tools

Small standalone tools — mostly single self-contained files, no build step. Open and use.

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
