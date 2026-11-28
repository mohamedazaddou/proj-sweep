"""Read-only probe: can an artifact be reinstalled without network access?"""

from __future__ import annotations

import os
from pathlib import Path

# Local package caches that make a reinstall possible offline. Read-only probing: these
# paths are never scanned for artifacts and never deleted (global caches are out of scope).
CACHES: dict[str, tuple[str, ...]] = {
    "node": ("~/.npm/_cacache",),
    "maven": ("~/.m2/repository",),
    "gradle": ("~/.gradle/caches/modules-2",),
    "python": ("~/.cache/pip",),
    "rust": ("~/.cargo/registry",),
    "go": ("~/go/pkg/mod",),
}


def _non_empty_dir(path: Path) -> bool:
    try:
        with os.scandir(path) as entries:
            return next(entries, None) is not None
    except OSError:
        return False


def offline_rebuild(ecosystem: str, kind: str, *, home: Path | None = None) -> tuple[bool, str]:
    """Return ``(offline_possible, human_note)`` for one artifact.

    A cache counts as usable only when it exists and is non-empty. The result is a hint
    (a cache can be incomplete); it never gates a deletion.
    """
    if kind == "go-binary":
        return True, "rebuildable from sources with the local Go toolchain"

    base = home if home is not None else Path.home()
    candidates = CACHES.get(ecosystem, ())
    if not candidates:
        return False, f"no known cache for ecosystem {ecosystem!r}"

    for raw in candidates:
        path = Path(raw).expanduser() if home is None else base / raw.removeprefix("~/")
        if _non_empty_dir(path):
            # Report the canonical ``~``-relative location: an absolute home path in a
            # report (or a screenshot) is noise, and needlessly exposes the user's tree.
            return True, f"local cache present ({raw})"
    return False, "no local cache, a network fetch is required (" + ", ".join(candidates) + ")"
