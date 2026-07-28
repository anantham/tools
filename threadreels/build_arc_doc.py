#!/usr/bin/env python3
"""Compile the arc's master document from the canonical files — never hand-edit it.

    python3 tools/build_arc_doc.py   ->  threads/ARC1.md

The previous master doc went stale twice because it DUPLICATED the VO scripts and
prompts. This one quotes them from disk: vo/*.txt is the truth for narration,
prompts/*.txt for generation, edls/*.edl for assembly, publish/*-description.txt
for the sourced descriptions. Change those files, re-run this, the doc is current.
"""
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "threads" / "ARC1.md"

# part -> (title, vo chunks in order, prompts used, edls, description)
PARTS = [
    ("Part I — The Problem",
     ["vo/r1a.txt", "vo/r1b.txt", "vo/r1c.txt", "vo/r2-enthroned.txt"],
     ["prompts/reel01-measurement.txt", "prompts/reel01a-flood.txt",
      "prompts/reel01b-demonstrations.txt", "prompts/reel02-loop.txt"],
     ["edls/reel01-story.edl"],
     "publish/part1-description.txt"),
    ("Part II — The Silence",
     ["vo/part2-silence.txt"],
     ["prompts/reel03-refusal.txt", "prompts/reel04-silences.txt", "prompts/reel05-unheard.txt"],
     ["edls/part2-the-silence.edl"],
     "publish/part2-description.txt"),
    ("Part III — The Break",
     ["vo/part3-break.txt"],
     ["prompts/reel06-defiance.txt", "prompts/reel07-veto.txt"],
     ["edls/part3-the-break.edl"],
     "publish/part3-description.txt"),
]


def read(rel):
    p = ROOT / rel
    return p.read_text().strip() if p.exists() else f"(missing: {rel})"


def main():
    L = [f"# Arc 1 — The Fifth Postulate  ·  compiled {date.today()} from canonical files",
         "",
         "GENERATED — do not edit. Edit the quoted files and re-run tools/build_arc_doc.py.",
         "Register rule: the VO carries the FELT version; the description carries the",
         "precise, sourced version. Historical quotes stay verbatim in both.",
         ""]
    for title, vos, prompts, edls, desc in PARTS:
        L += [f"\n---\n\n## {title}", ""]
        L += ["### Voiceover (spoken text, in order)", ""]
        for v in vos:
            L += [f"**`{v}`**", "", "> " + read(v).replace("\n", "\n> "), ""]
        L += ["### Generation prompts", ""]
        for p in prompts:
            L += [f"<details><summary><code>{p}</code></summary>", "",
                  "```", read(p), "```", "", "</details>", ""]
        L += ["### Assembly (EDL — clip, in, out, seconds into that clip)", ""]
        for e in edls:
            L += [f"**`{e}`**", "", "```", read(e), "```", ""]
        L += ["### Publish description (the precise layer, with sources)", "",
              "```", read(desc), "```", ""]
    OUT.write_text("\n".join(L))
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
