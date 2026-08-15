#!/usr/bin/env python3
"""Fail CI when the public package accidentally contains private/project artifacts."""

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
SCAN = [ROOT / "src", ROOT / "tests", ROOT / "example"]
MEDIA = {".wav", ".mp3", ".m4a", ".mp4", ".mov", ".webm", ".png", ".jpg", ".jpeg"}
PATTERNS = {
    "absolute macOS home path": re.compile(r"/Users/[^/\s]+/"),
    "private Lyra provider import": re.compile(r"(?:from|import)\s+pipeline\.providers"),
    "credential-shaped token": re.compile(r"(?:sk-|gh[opusr]_|AIza)[A-Za-z0-9_-]{16,}"),
    "private voice library": re.compile(r"vo/reference/"),
}


def main() -> int:
    errors: list[str] = []
    for base in SCAN:
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            if "__pycache__" in path.parts or path.suffix.lower() in {".pyc", ".pyo"}:
                continue
            rel = path.relative_to(ROOT)
            if path.suffix.lower() in MEDIA:
                errors.append(f"{rel}: media is not allowed in the public package boundary")
                continue
            if path.stat().st_size > 512_000:
                errors.append(f"{rel}: file exceeds the 500 KiB public boundary")
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                errors.append(f"{rel}: unexpected binary file")
                continue
            for label, pattern in PATTERNS.items():
                if pattern.search(text):
                    errors.append(f"{rel}: {label}")
    if errors:
        print("public boundary check failed:")
        print("\n".join(f"  - {error}" for error in errors))
        return 1
    print("public boundary check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
