"""Project configuration with path confinement and no production-specific defaults."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tomllib


class ConfigError(ValueError):
    """The project file is missing required data or escapes its project root."""


DEFAULT_PATHS = {
    "voice": "vo",
    "prompts": "prompts",
    "raw": "raw",
    "edls": "edls",
    "captions": "captions",
    "output": "publish",
}


@dataclass(frozen=True)
class ReelConfig:
    id: str
    title: str
    script: Path
    arc: str = "default"
    order: int = 0


@dataclass(frozen=True)
class ProjectConfig:
    name: str
    root: Path
    paths: dict[str, Path]
    reels: tuple[ReelConfig, ...]

    def path(self, name: str) -> Path:
        try:
            return self.paths[name]
        except KeyError as exc:
            raise ConfigError(f"unknown project path: {name}") from exc


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{field} must be a non-empty string")
    return value.strip()


def _inside(root: Path, value: object, field: str) -> Path:
    raw = Path(_text(value, field))
    if raw.is_absolute():
        raise ConfigError(f"{field} must be relative to the project root")
    resolved = (root / raw).resolve()
    if resolved != root and root not in resolved.parents:
        raise ConfigError(f"{field} escapes the project root: {raw}")
    return resolved


def load_project(path: str | Path) -> ProjectConfig:
    """Load ``threadreels.toml`` and reject ambiguous or unsafe project state."""

    source = Path(path).resolve()
    if not source.is_file():
        raise ConfigError(f"project file does not exist: {source}")
    try:
        data = tomllib.loads(source.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {source.name}: {exc}") from exc

    project = data.get("project")
    if not isinstance(project, dict):
        raise ConfigError("missing [project] table")
    name = _text(project.get("name"), "project.name")
    root = source.parent

    configured_paths = data.get("paths", {})
    if not isinstance(configured_paths, dict):
        raise ConfigError("[paths] must be a table")
    unknown = sorted(set(configured_paths) - set(DEFAULT_PATHS))
    if unknown:
        raise ConfigError(f"unknown path keys: {', '.join(unknown)}")
    paths = {
        key: _inside(root, configured_paths.get(key, default), f"paths.{key}")
        for key, default in DEFAULT_PATHS.items()
    }

    rows = data.get("reels", [])
    if not isinstance(rows, list) or not rows:
        raise ConfigError("at least one [[reels]] entry is required")
    reels: list[ReelConfig] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ConfigError(f"reels entry {index} must be a table")
        reel_id = _text(row.get("id"), f"reels[{index}].id")
        if reel_id in seen:
            raise ConfigError(f"duplicate reel id: {reel_id}")
        seen.add(reel_id)
        order = row.get("order", index)
        if not isinstance(order, int):
            raise ConfigError(f"reels[{index}].order must be an integer")
        reels.append(ReelConfig(
            id=reel_id,
            title=_text(row.get("title", reel_id), f"reels[{index}].title"),
            script=_inside(root, row.get("script"), f"reels[{index}].script"),
            arc=_text(row.get("arc", "default"), f"reels[{index}].arc"),
            order=order,
        ))

    reels.sort(key=lambda reel: (reel.arc, reel.order, reel.id))
    return ProjectConfig(name=name, root=root, paths=paths, reels=tuple(reels))
