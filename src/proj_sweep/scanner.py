"""Discovery, measurement and stale scoring. Nothing in this module writes to disk."""

from __future__ import annotations

import os
import stat
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .models import Artifact, Project, ScanReport
from .rebuild import offline_rebuild
from .rules import (
    ARTIFACT_NAMES,
    PRUNE_DIRS,
    RULES,
    artifact_owner,
    ecosystems_for,
)

# Magic bytes of executables Go may leave in a project root.
EXECUTABLE_MAGIC: tuple[bytes, ...] = (
    b"\x7fELF",  # ELF (Linux, BSD)
    b"MZ",  # PE (Windows)
    b"\xfe\xed\xfa\xce",  # Mach-O 32-bit
    b"\xce\xfa\xed\xfe",  # Mach-O 32-bit, swapped
    b"\xfe\xed\xfa\xcf",  # Mach-O 64-bit
    b"\xcf\xfa\xed\xfe",  # Mach-O 64-bit, swapped
    b"\xca\xfe\xba\xbe",  # Mach-O universal
)


class ScanError(Exception):
    """A scan root is missing, not a directory, or no root is configured."""


@dataclass(frozen=True, slots=True)
class TreeSize:
    size_bytes: int
    file_count: int
    mtime: float


def measure_tree(path: Path) -> TreeSize:
    """Sum apparent sizes under *path* with ``os.scandir``, never following symlinks."""
    try:
        root_stat = path.lstat()
    except OSError:
        return TreeSize(0, 0, 0.0)

    if not stat.S_ISDIR(root_stat.st_mode):
        return TreeSize(root_stat.st_size, 1, root_stat.st_mtime)

    total = 0
    files = 0
    newest = root_stat.st_mtime
    stack = [str(path)]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        entry_stat = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    newest = max(newest, entry_stat.st_mtime)
                    if stat.S_ISDIR(entry_stat.st_mode):
                        stack.append(entry.path)
                    else:
                        files += 1
                        total += entry_stat.st_size
        except OSError:
            continue
    return TreeSize(total, files, newest)


def source_mtime(project_root: Path) -> float:
    """Newest mtime of the project sources, ignoring artifacts, VCS and dot-directories."""
    newest = 0.0
    stack = [str(project_root)]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    name = entry.name
                    try:
                        entry_stat = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISDIR(entry_stat.st_mode):
                        if name in PRUNE_DIRS or name.startswith("."):
                            continue
                        stack.append(entry.path)
                        continue
                    newest = max(newest, entry_stat.st_mtime)
        except OSError:
            continue
    return newest


def _markers_present(directory: Path) -> frozenset[str]:
    found: set[str] = set()
    for rule in RULES:
        for marker in rule.markers:
            try:
                if (directory / marker).is_file():
                    found.add(marker)
            except OSError:
                continue
    return frozenset(found)


def _iter_dirs(root: Path, max_depth: int, warnings: list[str]) -> Iterator[tuple[Path, int]]:
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack:
        path, depth = stack.pop()
        yield path, depth
        if depth >= max_depth:
            continue
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    try:
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    name = entry.name
                    if name in PRUNE_DIRS or name.startswith("."):
                        continue
                    stack.append((Path(entry.path), depth + 1))
        except OSError as exc:
            warnings.append(f"cannot read {path}: {exc}")


def _is_executable_binary(path: Path) -> bool:
    try:
        file_stat = path.lstat()
    except OSError:
        return False
    if not stat.S_ISREG(file_stat.st_mode) or not file_stat.st_mode & 0o111:
        return False
    try:
        with path.open("rb") as handle:
            head = handle.read(4)
    except OSError:
        return False
    return any(head.startswith(magic) for magic in EXECUTABLE_MAGIC)


def _go_binaries(project_root: Path) -> list[Path]:
    binaries: list[Path] = []
    try:
        with os.scandir(project_root) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    continue
                candidate = Path(entry.path)
                if _is_executable_binary(candidate):
                    binaries.append(candidate)
    except OSError:
        return []
    return sorted(binaries)


def _build_artifact(
    path: Path,
    *,
    kind: str,
    ecosystem: str,
    project_root: Path,
    sources_mtime: float,
    now: float,
    stale_days: int,
    home: Path | None,
) -> Artifact:
    measured = measure_tree(path)
    age_days = max(0.0, (now - measured.mtime) / 86400.0)
    stale = age_days >= stale_days and sources_mtime <= measured.mtime
    offline, note = offline_rebuild(ecosystem, kind, home=home)
    return Artifact(
        path=str(path),
        kind=kind,
        ecosystem=ecosystem,
        project_root=str(project_root),
        size_bytes=measured.size_bytes,
        file_count=measured.file_count,
        mtime=measured.mtime,
        sources_mtime=sources_mtime,
        age_days=age_days,
        stale=stale,
        rebuild_offline=offline,
        rebuild_note=note,
    )


def scan(
    roots: Sequence[Path],
    *,
    max_depth: int = 4,
    stale_days: int = 30,
    now: float | None = None,
    home: Path | None = None,
) -> ScanReport:
    """Discover projects under *roots* and measure their artifacts.

    Raises :class:`ScanError` when no root is configured or a root is unusable: silently
    scanning nothing would look like "nothing to clean" and hide a configuration mistake.
    """
    if not roots:
        raise ScanError("no scan root configured (see `sweep init` or use --root)")
    if max_depth < 0:
        raise ScanError("max_depth must be >= 0")
    if stale_days < 0:
        raise ScanError("stale_days must be >= 0")

    now_ts = time.time() if now is None else now
    resolved_roots: list[Path] = []
    for raw in roots:
        root = Path(raw).expanduser()
        if not root.exists():
            raise ScanError(f"scan root does not exist: {root}")
        if not root.is_dir():
            raise ScanError(f"scan root is not a directory: {root}")
        resolved_roots.append(root.resolve())

    warnings: list[str] = []
    projects: list[Project] = []
    artifacts: list[Artifact] = []
    seen_projects: set[str] = set()
    seen_artifacts: set[str] = set()

    for root in resolved_roots:
        for directory, _depth in _iter_dirs(root, max_depth, warnings):
            markers = _markers_present(directory)
            if not markers:
                continue
            project_key = str(directory)
            if project_key in seen_projects:
                continue
            seen_projects.add(project_key)

            ecosystems = ecosystems_for(markers)
            project = Project(
                path=project_key,
                ecosystems=ecosystems,
                markers=tuple(sorted(markers)),
            )
            sources_mtime = source_mtime(directory)

            candidates: list[str] = []
            for ecosystem in ecosystems:
                for rule in RULES:
                    if rule.ecosystem == ecosystem:
                        candidates.extend(rule.artifacts)

            for name in dict.fromkeys(candidates):
                candidate = directory / name
                if candidate.is_symlink():
                    warnings.append(f"skipped symlinked artifact: {candidate}")
                    continue
                try:
                    if not candidate.is_dir():
                        continue
                except OSError:
                    continue
                artifact_key = str(candidate)
                if artifact_key in seen_artifacts:
                    continue
                seen_artifacts.add(artifact_key)
                owner = artifact_owner(name, ecosystems) or ecosystems[0]
                artifact = _build_artifact(
                    candidate,
                    kind=name,
                    ecosystem=owner,
                    project_root=directory,
                    sources_mtime=sources_mtime,
                    now=now_ts,
                    stale_days=stale_days,
                    home=home,
                )
                project.artifacts.append(artifact)
                artifacts.append(artifact)

            if "go" in ecosystems:
                for binary in _go_binaries(directory):
                    artifact_key = str(binary)
                    if artifact_key in seen_artifacts:
                        continue
                    seen_artifacts.add(artifact_key)
                    artifact = _build_artifact(
                        binary,
                        kind="go-binary",
                        ecosystem="go",
                        project_root=directory,
                        sources_mtime=sources_mtime,
                        now=now_ts,
                        stale_days=stale_days,
                        home=home,
                    )
                    project.artifacts.append(artifact)
                    artifacts.append(artifact)

            if project.artifacts:
                projects.append(project)

    projects.sort(key=lambda p: p.path)
    artifacts.sort(key=lambda a: (-a.size_bytes, a.path))

    return ScanReport(
        generated_at=datetime.fromtimestamp(now_ts, tz=UTC).isoformat(timespec="seconds"),
        roots=[str(root) for root in resolved_roots],
        max_depth=max_depth,
        stale_days=stale_days,
        projects=projects,
        artifacts=artifacts,
        warnings=warnings,
    )


def artifact_names() -> frozenset[str]:
    """Expose the deletion allowlist for callers that need to display it."""
    return ARTIFACT_NAMES
