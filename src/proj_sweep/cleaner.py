"""Safe deletion: dry-run, quarantine, append-only journal."""

from __future__ import annotations

import json
import os
import secrets
import shutil
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import state_dir
from .models import Artifact
from .safety import UnsafePathError, validate_target

PLANNED = "planned"
DELETED = "deleted"
TRASHED = "trashed"
REFUSED = "refused"
FAILED = "failed"


@dataclass(frozen=True, slots=True)
class CleanResult:
    path: str
    kind: str
    ecosystem: str
    size_bytes: int
    file_count: int
    status: str
    reason: str | None = None
    trash_path: str | None = None

    @property
    def removed(self) -> bool:
        return self.status in {DELETED, TRASHED}

    @property
    def counted(self) -> bool:
        """True when the artifact's bytes are (or would be) actually reclaimed."""
        return self.status in {PLANNED, DELETED, TRASHED}

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "kind": self.kind,
            "ecosystem": self.ecosystem,
            "size_bytes": self.size_bytes,
            "file_count": self.file_count,
            "status": self.status,
            "reason": self.reason,
            "trash_path": self.trash_path,
        }


@dataclass(slots=True)
class CleanReport:
    run_id: str
    dry_run: bool
    trash: bool
    results: list[CleanResult] = field(default_factory=list)
    journal_path: str | None = None

    @property
    def freed_bytes(self) -> int:
        return sum(r.size_bytes for r in self.results if r.counted)

    @property
    def refused(self) -> list[CleanResult]:
        return [r for r in self.results if r.status in {REFUSED, FAILED}]

    def totals(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "dry_run": self.dry_run,
            "trash": self.trash,
            "artifacts": len(self.results),
            "freed_bytes": self.freed_bytes,
            "deleted": sum(1 for r in self.results if r.status == DELETED),
            "trashed": sum(1 for r in self.results if r.status == TRASHED),
            "planned": sum(1 for r in self.results if r.status == PLANNED),
            "refused": sum(1 for r in self.results if r.status == REFUSED),
            "failed": sum(1 for r in self.results if r.status == FAILED),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "run_id": self.run_id,
            "dry_run": self.dry_run,
            "trash": self.trash,
            "journal_path": self.journal_path,
            "results": [r.to_dict() for r in self.results],
            "totals": self.totals(),
        }


def new_run_id(now: datetime | None = None) -> str:
    moment = now if now is not None else datetime.now(UTC)
    return moment.strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(2)


def _owner_root(path: Path, roots: Sequence[Path]) -> Path | None:
    for root in roots:
        try:
            path.relative_to(root)
        except ValueError:
            continue
        return root
    return None


def _trash_destination(trash_dir: Path, run_id: str, root: Path, resolved: Path) -> Path:
    relative = resolved.relative_to(root)
    destination = trash_dir / run_id / relative
    if not destination.exists():
        return destination
    suffix = 1
    while True:
        candidate = destination.with_name(f"{destination.name}.{suffix}")
        if not candidate.exists():
            return candidate
        suffix += 1


def _append_journal(path: Path, records: Iterable[dict[str, Any]]) -> None:
    """Append JSON Lines and fsync, so a crash cannot lose the record of a deletion."""
    lines = [json.dumps(record, ensure_ascii=False) for record in records]
    if not lines:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def read_journal(path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    """Read journal entries, newest last. Unparsable lines (crash mid-write) are skipped."""
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    if limit is not None:
        return records[-limit:]
    return records


def _remove(resolved: Path) -> None:
    if resolved.is_symlink():
        raise UnsafePathError(f"target became a symlink: {resolved}")
    if resolved.is_dir():
        shutil.rmtree(resolved)
    else:
        resolved.unlink()


def clean_artifacts(
    artifacts: Sequence[Artifact],
    roots: Sequence[Path],
    *,
    dry_run: bool = True,
    trash: bool = False,
    journal_path: Path | None = None,
    trash_dir: Path | None = None,
    now: datetime | None = None,
    on_progress: Callable[[int, Artifact, CleanResult], None] | None = None,
) -> CleanReport:
    """Delete (or quarantine) the given artifacts, after validating each one.

    ``dry_run`` is the default: nothing is touched and nothing is written, not even the
    journal. A refusal on one artifact never aborts the others.
    """
    run_id = new_run_id(now)
    resolved_roots: list[Path] = []
    for root in roots:
        try:
            resolved_roots.append(Path(root).expanduser().resolve(strict=True))
        except OSError:
            continue
    if not resolved_roots:
        raise UnsafePathError("none of the declared roots can be resolved")

    journal = journal_path if journal_path is not None else state_dir() / "journal.jsonl"
    quarantine = trash_dir if trash_dir is not None else state_dir() / "trash"
    report = CleanReport(
        run_id=run_id,
        dry_run=dry_run,
        trash=trash,
        journal_path=str(journal),
    )
    timestamp = datetime.now(UTC).isoformat(timespec="seconds")
    records: list[dict[str, Any]] = []

    for index, artifact in enumerate(artifacts, start=1):
        target = Path(artifact.path)
        result: CleanResult
        if dry_run:
            result = CleanResult(
                path=artifact.path,
                kind=artifact.kind,
                ecosystem=artifact.ecosystem,
                size_bytes=artifact.size_bytes,
                file_count=artifact.file_count,
                status=PLANNED,
            )
        else:
            try:
                resolved = validate_target(target, resolved_roots, artifact.kind)
            except UnsafePathError as exc:
                result = CleanResult(
                    path=artifact.path,
                    kind=artifact.kind,
                    ecosystem=artifact.ecosystem,
                    size_bytes=artifact.size_bytes,
                    file_count=artifact.file_count,
                    status=REFUSED,
                    reason=str(exc),
                )
            else:
                owner_root = _owner_root(resolved, resolved_roots)
                if owner_root is None:  # validate_target guarantees this, kept for mypy
                    result = CleanResult(
                        path=artifact.path,
                        kind=artifact.kind,
                        ecosystem=artifact.ecosystem,
                        size_bytes=artifact.size_bytes,
                        file_count=artifact.file_count,
                        status=REFUSED,
                        reason="target is outside every declared root",
                    )
                elif trash:
                    try:
                        destination = _trash_destination(quarantine, run_id, owner_root, resolved)
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(resolved), str(destination))
                    except OSError as exc:
                        result = CleanResult(
                            path=artifact.path,
                            kind=artifact.kind,
                            ecosystem=artifact.ecosystem,
                            size_bytes=artifact.size_bytes,
                            file_count=artifact.file_count,
                            status=FAILED,
                            reason=str(exc),
                        )
                    else:
                        result = CleanResult(
                            path=artifact.path,
                            kind=artifact.kind,
                            ecosystem=artifact.ecosystem,
                            size_bytes=artifact.size_bytes,
                            file_count=artifact.file_count,
                            status=TRASHED,
                            trash_path=str(destination),
                        )
                else:
                    try:
                        _remove(resolved)
                    except (OSError, UnsafePathError) as exc:
                        result = CleanResult(
                            path=artifact.path,
                            kind=artifact.kind,
                            ecosystem=artifact.ecosystem,
                            size_bytes=artifact.size_bytes,
                            file_count=artifact.file_count,
                            status=FAILED,
                            reason=str(exc),
                        )
                    else:
                        result = CleanResult(
                            path=artifact.path,
                            kind=artifact.kind,
                            ecosystem=artifact.ecosystem,
                            size_bytes=artifact.size_bytes,
                            file_count=artifact.file_count,
                            status=DELETED,
                        )

        report.results.append(result)
        if not dry_run and result.status in {DELETED, TRASHED, REFUSED, FAILED}:
            records.append(
                {
                    "schema": 1,
                    "ts": timestamp,
                    "run_id": run_id,
                    "mode": "trash" if trash else "delete",
                    "status": result.status,
                    "path": artifact.path,
                    "root": str(_owner_root(Path(artifact.path), resolved_roots) or ""),
                    "kind": artifact.kind,
                    "ecosystem": artifact.ecosystem,
                    "size_bytes": artifact.size_bytes,
                    "file_count": artifact.file_count,
                    "trash_path": result.trash_path,
                    "error": result.reason,
                }
            )
        if on_progress is not None:
            on_progress(index, artifact, result)

    if records:
        _append_journal(journal, records)
    return report
