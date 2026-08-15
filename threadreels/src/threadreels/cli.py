"""Public CLI surface; production-specific commands are added only after extraction."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys

from .config import ConfigError, load_project


def _validate(path: str) -> int:
    project = load_project(path)
    print(f"{project.name}: {len(project.reels)} reel(s)")
    for reel in project.reels:
        state = "present" if reel.script.is_file() else "MISSING"
        print(f"  {reel.arc}/{reel.order}: {reel.id} — script {state}")
    return 0 if all(reel.script.is_file() for reel in project.reels) else 1


def _doctor(path: str) -> int:
    project = load_project(path)
    problems: list[str] = []
    for binary in ("ffmpeg", "ffprobe"):
        found = shutil.which(binary)
        print(f"  {binary}: {found or 'MISSING'}")
        if not found:
            problems.append(binary)
    for name in ("voice", "raw", "edls"):
        target = project.path(name)
        print(f"  {name}: {target} ({'present' if target.exists() else 'MISSING'})")
        if not target.exists():
            problems.append(name)
    return 1 if problems else 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="threadreels")
    sub = ap.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("validate", "validate a project file and its reel scripts"),
        ("doctor", "check external tools and required project directories"),
    ):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("config", nargs="?", default="threadreels.toml")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return _validate(args.config) if args.command == "validate" else _doctor(args.config)
    except ConfigError as exc:
        print(f"threadreels: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
