"""Configuration loading (TOML) and parsing of human-friendly durations/sizes."""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

APP_NAME = "proj-sweep"
DEFAULT_MAX_DEPTH = 4
DEFAULT_STALE_DAYS = 30


class ConfigError(Exception):
    """Invalid configuration or unusable command-line value."""


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / APP_NAME


def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / APP_NAME


def default_config_path() -> Path:
    override = os.environ.get("PROJ_SWEEP_CONFIG")
    if override:
        return Path(override).expanduser()
    return config_dir() / "config.toml"


@dataclass(slots=True)
class Config:
    roots: list[Path] = field(default_factory=list)
    max_depth: int = DEFAULT_MAX_DEPTH
    stale_days: int = DEFAULT_STALE_DAYS
    journal_path: Path = field(default_factory=lambda: state_dir() / "journal.jsonl")
    trash_dir: Path = field(default_factory=lambda: state_dir() / "trash")
    dry_run: bool = True

    def resolved_roots(self) -> list[Path]:
        return [root.expanduser().resolve() for root in self.roots]


def _as_path(value: Any, key: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{key} must be a non-empty string")
    return Path(value).expanduser()


def _as_positive_int(value: Any, key: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ConfigError(f"{key} must be a positive integer")
    return value


def load_config(path: Path | None = None) -> Config:
    """Load the TOML config. A missing file yields defaults (with no roots)."""
    config_path = path if path is not None else default_config_path()
    if not config_path.exists():
        return Config()

    try:
        with config_path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {config_path}: {exc}") from exc

    raw_roots = data.get("roots", [])
    if not isinstance(raw_roots, list) or not all(isinstance(r, str) for r in raw_roots):
        raise ConfigError("roots must be a list of strings")
    roots = [Path(r).expanduser() for r in raw_roots]

    config = Config(roots=roots)
    if "max_depth" in data:
        config.max_depth = _as_positive_int(data["max_depth"], "max_depth")
    if "stale_days" in data:
        config.stale_days = _as_positive_int(data["stale_days"], "stale_days")
    if "journal" in data:
        config.journal_path = _as_path(data["journal"], "journal")
    if "trash_dir" in data:
        config.trash_dir = _as_path(data["trash_dir"], "trash_dir")
    if "dry_run" in data:
        if not isinstance(data["dry_run"], bool):
            raise ConfigError("dry_run must be a boolean")
        config.dry_run = data["dry_run"]
    return config


CONFIG_TEMPLATE = """\
# proj-sweep configuration
# Roots are the only places this tool will ever delete inside.
roots = []
# roots = ["~/projects", "~/work"]

# Project discovery depth (root itself is depth 0).
max_depth = 4

# An artifact is "stale" after this many days without source changes.
stale_days = 30

# dry_run = true

# Append-only journal of executed deletions (JSON Lines).
# journal = "~/.local/state/proj-sweep/journal.jsonl"

# Quarantine directory used by `sweep clean --trash`.
# trash_dir = "~/.local/state/proj-sweep/trash"
"""


def write_template(path: Path | None = None, *, force: bool = False) -> Path:
    """Write a commented config template. Refuses to overwrite unless *force*."""
    target = path if path is not None else default_config_path()
    if target.exists() and not force:
        raise ConfigError(f"{target} already exists (use --force to overwrite)")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(CONFIG_TEMPLATE, encoding="utf-8")
    return target


_DURATION_RE = re.compile(r"^\s*(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>[dhw]?)\s*$", re.IGNORECASE)
_DURATION_FACTORS = {"": 1.0, "d": 1.0, "h": 1 / 24, "w": 7.0}


def parse_duration(text: str) -> float:
    """Parse ``30d``, ``12h``, ``2w`` or a bare number of days into days."""
    match = _DURATION_RE.match(text)
    if not match:
        raise ConfigError(f"invalid duration {text!r} (expected e.g. 30d, 12h, 2w)")
    value = float(match.group("value"))
    if value <= 0:
        raise ConfigError(f"duration must be positive: {text!r}")
    return value * _DURATION_FACTORS[match.group("unit").lower()]


_SIZE_RE = re.compile(r"^\s*(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>[kmgt]?i?b?)\s*$", re.IGNORECASE)
_SIZE_FACTORS = {
    "": 1,
    "b": 1,
    "k": 1024,
    "kb": 1024,
    "kib": 1024,
    "m": 1024**2,
    "mb": 1024**2,
    "mib": 1024**2,
    "g": 1024**3,
    "gb": 1024**3,
    "gib": 1024**3,
    "t": 1024**4,
    "tb": 1024**4,
    "tib": 1024**4,
}


def parse_size(text: str) -> int:
    """Parse ``10MB``, ``512K``, ``1.5GiB`` or plain bytes into bytes (binary multiples)."""
    match = _SIZE_RE.match(text)
    if not match:
        raise ConfigError(f"invalid size {text!r} (expected e.g. 10MB, 512K, 1048576)")
    value = float(match.group("value"))
    return int(value * _SIZE_FACTORS[match.group("unit").lower()])
