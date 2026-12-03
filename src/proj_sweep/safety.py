"""The single gate every destructive operation goes through.

The rules are deliberately conservative: a false refusal costs the user a manual `rm`, a
false acceptance costs a broken repository.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Sequence
from pathlib import Path

from .fsops import long_path, resolve_existing
from .rules import ARTIFACT_NAMES


class UnsafePathError(Exception):
    """Raised when a path must not be deleted, with a human-readable reason."""


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def validate_target(target: Path, roots: Sequence[Path], kind: str) -> Path:
    """Validate *target* for deletion and return its resolved path.

    Refuses, in this order:
    - a missing target;
    - a target that is itself a symlink;
    - a target equal to, or outside of, every declared root (after resolution);
    - a path containing a ``.git`` component;
    - a name that is not a known artifact directory (``go-binary`` excepted).

    Stats and resolutions go through :func:`proj_sweep.fsops.long_path`, so an artifact
    nested past ``MAX_PATH`` is validated instead of being refused with ``[WinError 206]``.
    """
    if not roots:
        raise UnsafePathError("no scan root is declared")

    try:
        target_stat = os.lstat(long_path(target))
    except FileNotFoundError as exc:
        raise UnsafePathError(f"target does not exist: {target}") from exc
    except OSError as exc:
        raise UnsafePathError(f"cannot stat target {target}: {exc}") from exc

    if stat.S_ISLNK(target_stat.st_mode):
        raise UnsafePathError(f"target is a symlink, refusing to follow it: {target}")

    try:
        resolved = resolve_existing(target)
    except OSError as exc:
        raise UnsafePathError(f"cannot resolve target {target}: {exc}") from exc

    resolved_roots: list[Path] = []
    for root in roots:
        try:
            resolved_roots.append(resolve_existing(root))
        except OSError as exc:
            raise UnsafePathError(f"cannot resolve root {root}: {exc}") from exc

    owner = next((root for root in resolved_roots if _is_within(resolved, root)), None)
    if owner is None:
        raise UnsafePathError(f"target resolves outside the declared roots: {resolved}")
    if resolved == owner:
        raise UnsafePathError(f"target is a declared root itself: {resolved}")

    relative_parts = resolved.relative_to(owner).parts
    if any(part == ".git" for part in relative_parts):
        raise UnsafePathError(f"target is inside a .git directory: {resolved}")

    if kind != "go-binary" and resolved.name not in ARTIFACT_NAMES:
        raise UnsafePathError(f"target name {resolved.name!r} is not a known artifact directory")

    return resolved
