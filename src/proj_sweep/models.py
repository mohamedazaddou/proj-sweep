"""Data model of a scan. Everything here is plain data, serialisable to JSON."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class Artifact:
    """A build artifact detected inside a project."""

    path: str
    kind: str
    ecosystem: str
    project_root: str
    size_bytes: int
    file_count: int
    mtime: float
    sources_mtime: float
    age_days: float
    stale: bool
    rebuild_offline: bool
    rebuild_note: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "kind": self.kind,
            "ecosystem": self.ecosystem,
            "project_root": self.project_root,
            "size_bytes": self.size_bytes,
            "file_count": self.file_count,
            "mtime": round(self.mtime, 3),
            "sources_mtime": round(self.sources_mtime, 3),
            "age_days": round(self.age_days, 2),
            "stale": self.stale,
            "rebuild_offline": self.rebuild_offline,
            "rebuild_note": self.rebuild_note,
        }


@dataclass(slots=True)
class Project:
    """A directory carrying at least one project marker."""

    path: str
    ecosystems: tuple[str, ...]
    markers: tuple[str, ...]
    artifacts: list[Artifact] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "ecosystems": list(self.ecosystems),
            "markers": list(self.markers),
            "artifact_count": len(self.artifacts),
            "size_bytes": sum(a.size_bytes for a in self.artifacts),
        }


@dataclass(slots=True)
class ScanReport:
    """Result of one scan over one or more roots."""

    generated_at: str
    roots: list[str]
    max_depth: int
    stale_days: int
    projects: list[Project]
    artifacts: list[Artifact]
    warnings: list[str] = field(default_factory=list)

    @property
    def total_size(self) -> int:
        return sum(a.size_bytes for a in self.artifacts)

    @property
    def stale_size(self) -> int:
        return sum(a.size_bytes for a in self.artifacts if a.stale)

    def totals(self) -> dict[str, Any]:
        return {
            "projects": len(self.projects),
            "artifacts": len(self.artifacts),
            "size_bytes": self.total_size,
            "stale_size_bytes": self.stale_size,
            "stale_artifacts": sum(1 for a in self.artifacts if a.stale),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "generated_at": self.generated_at,
            "roots": list(self.roots),
            "max_depth": self.max_depth,
            "stale_days": self.stale_days,
            "projects": [p.to_dict() for p in self.projects],
            "artifacts": [a.to_dict() for a in self.artifacts],
            "totals": self.totals(),
            "warnings": list(self.warnings),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n"


def filter_report(
    report: ScanReport,
    *,
    ecosystems: frozenset[str] | None = None,
    older_than_days: float | None = None,
    min_size_bytes: int = 0,
) -> ScanReport:
    """Return a copy of *report* restricted to the matching artifacts.

    Projects are kept only when they still have at least one artifact, and their
    aggregates are recomputed so the JSON stays consistent.
    """

    def keep(a: Artifact) -> bool:
        if ecosystems and a.ecosystem not in ecosystems:
            return False
        if older_than_days is not None and a.age_days < older_than_days:
            return False
        return a.size_bytes >= min_size_bytes

    artifacts = [a for a in report.artifacts if keep(a)]
    kept_paths = {a.path for a in artifacts}
    projects: list[Project] = []
    for project in report.projects:
        own = [a for a in project.artifacts if a.path in kept_paths]
        if own:
            projects.append(
                Project(
                    path=project.path,
                    ecosystems=project.ecosystems,
                    markers=project.markers,
                    artifacts=own,
                )
            )
    return ScanReport(
        generated_at=report.generated_at,
        roots=list(report.roots),
        max_depth=report.max_depth,
        stale_days=report.stale_days,
        projects=projects,
        artifacts=artifacts,
        warnings=list(report.warnings),
    )
