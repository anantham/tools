#!/usr/bin/env python3
"""Parse a verbatim thread into structured posts, and merge with the production record.

    python3 tools/parse_thread.py threads/non-euclidean

Reads   <slug>.source.md   — the author's text, `---` separated, never edited by tooling
Reads   <slug>.json        — the production record (beats, reels), hand-authored
Writes  <slug>.json        — with `posts[]` refreshed from source and integrity checked

The split is deliberate. The source file is evidence; the JSON is judgement. Keeping the
verbatim text out of the JSON means a re-parse can never silently rewrite what the author
actually wrote, and a diff on the source file is always a real edit by a human.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def parse_source(path):
    txt = path.read_text(encoding="utf-8")
    # Drop the explanatory header: everything before the first standalone '---' fence
    # that follows a blank line. The header itself ends with the first fence.
    parts = re.split(r"\n---\n", txt)
    if parts and not parts[0].lstrip().startswith(("Euclid", "1", "So", "we", "because")):
        parts = parts[1:]                       # discard header block
    posts = []
    for i, p in enumerate(parts, 1):
        body = p.strip()
        if not body:
            continue
        posts.append({
            "n": len(posts) + 1,
            "text": body,
            "chars": len(body),
            "words": len(body.split()),
            "sha1": hashlib.sha1(body.encode()).hexdigest()[:12],
        })
    return posts


def main():
    if len(sys.argv) < 2:
        print("usage: parse_thread.py <path-without-extension>")
        return 2
    stem = ROOT / sys.argv[1] if not Path(sys.argv[1]).is_absolute() else Path(sys.argv[1])
    src, js = Path(f"{stem}.source.md"), Path(f"{stem}.json")
    if not src.exists():
        print(f"missing source: {src}")
        return 1

    posts = parse_source(src)
    data = json.loads(js.read_text()) if js.exists() else {"slug": stem.name, "reels": []}
    prev = {p["n"]: p.get("sha1") for p in data.get("posts", [])}
    data["posts"] = posts
    data["source_file"] = str(src.relative_to(ROOT))

    # Integrity: flag any reel pointing at a post that no longer exists, or whose text
    # changed since the reel was written — a reel derived from text that has since been
    # edited is silently stale, which is the failure this whole file exists to prevent.
    ns = {p["n"] for p in posts}
    issues = []
    for r in data.get("reels", []):
        pn = r.get("post")
        if pn is None:
            continue
        if pn not in ns:
            issues.append(f"reel {r.get('id')} -> post {pn} does not exist")
        elif prev.get(pn) and prev[pn] != next(p["sha1"] for p in posts if p["n"] == pn):
            issues.append(f"reel {r.get('id')} -> post {pn} TEXT CHANGED since the reel was written")
    data["integrity"] = issues or ["ok"]

    js.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    covered = {r.get("post") for r in data.get("reels", [])}
    print(f"{js.relative_to(ROOT)}")
    print(f"  {len(posts)} posts · {sum(p['words'] for p in posts)} words")
    print(f"  {len(data.get('reels', []))} reels covering posts {sorted(x for x in covered if x)}")
    print(f"  uncovered posts: {sorted(ns - covered)}")
    for i in issues:
        print(f"  ISSUE: {i}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
