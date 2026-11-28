"""Report rendering and export (text table, JSON, CSV)."""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from .cleaner import CleanReport
from .models import ScanReport

_SIZE_UNITS = ("B", "KiB", "MiB", "GiB", "TiB", "PiB")


def human_size(value: int) -> str:
    size = float(value)
    for unit in _SIZE_UNITS:
        if size < 1024 or unit == _SIZE_UNITS[-1]:
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{value} B"


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=UTC).isoformat(timespec="seconds")


def _display_path(path: str, roots: Sequence[Path]) -> str:
    candidate = Path(path)
    for root in roots:
        try:
            return str(candidate.relative_to(root))
        except ValueError:
            continue
    return path


def _table(headers: Sequence[str], rows: Sequence[Sequence[str]], aligns: Sequence[str]) -> str:
    widths = [len(h) for h in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    lines = []
    header = "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers))
    lines.append(header.rstrip())
    lines.append("  ".join("-" * widths[i] for i in range(len(headers))).rstrip())
    for row in rows:
        cells = []
        for index, cell in enumerate(row):
            cells.append(
                cell.rjust(widths[index]) if aligns[index] == "r" else cell.ljust(widths[index])
            )
        lines.append("  ".join(cells).rstrip())
    return "\n".join(lines)


def render_scan(report: ScanReport) -> str:
    roots = [Path(root) for root in report.roots]
    rows: list[list[str]] = []
    for artifact in report.artifacts:
        rows.append(
            [
                _display_path(artifact.project_root, roots),
                artifact.kind,
                artifact.ecosystem,
                human_size(artifact.size_bytes),
                f"{artifact.age_days:.0f}d",
                "yes" if artifact.stale else "no",
                "yes" if artifact.rebuild_offline else "no",
            ]
        )
    header = (
        f"Scan {report.generated_at} · {len(report.roots)} root(s) · depth {report.max_depth}"
        f" · stale >= {report.stale_days}d"
    )
    parts = [header]
    if rows:
        parts.append(
            _table(
                ("PROJECT", "KIND", "ECO", "SIZE", "AGE", "STALE", "OFFLINE"),
                rows,
                ("l", "l", "l", "r", "r", "l", "l"),
            )
        )
    else:
        parts.append("No artifact found.")
    totals = report.totals()
    parts.append(
        f"TOTAL {totals['artifacts']} artifact(s) · {human_size(report.total_size)}"
        f" · stale {human_size(report.stale_size)} · {totals['projects']} project(s)"
    )
    for warning in report.warnings:
        parts.append(f"WARN {warning}")
    return "\n".join(parts)


def render_clean(report: CleanReport) -> str:
    totals = report.totals()
    mode = "DRY-RUN" if report.dry_run else ("TRASH" if report.trash else "DELETE")
    verb = "would be freed" if report.dry_run else "freed"
    parts = [f"{mode} · run {report.run_id} · {totals['artifacts']} artifact(s)"]
    rows = [
        [result.status, human_size(result.size_bytes), result.path] for result in report.results
    ]
    if rows:
        parts.append(_table(("STATUS", "SIZE", "ARTIFACT"), rows, ("l", "r", "l")))
    parts.append(f"TOTAL {human_size(report.freed_bytes)} {verb}")
    for result in report.refused:
        parts.append(f"{result.status.upper()} {result.path}: {result.reason}")
    if not report.dry_run:
        parts.append(f"journal: {report.journal_path}")
    return "\n".join(parts)


def write_json(report: ScanReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report.to_json(), encoding="utf-8")


def write_clean_json(report: CleanReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


CSV_FIELDS = (
    "path",
    "kind",
    "ecosystem",
    "project_root",
    "size_bytes",
    "file_count",
    "mtime",
    "sources_mtime",
    "age_days",
    "stale",
    "rebuild_offline",
    "rebuild_note",
)


def write_csv(report: ScanReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(CSV_FIELDS))
        writer.writeheader()
        for artifact in report.artifacts:
            row = artifact.to_dict()
            row["mtime"] = _iso(artifact.mtime)
            row["sources_mtime"] = _iso(artifact.sources_mtime)
            writer.writerow({field: row[field] for field in CSV_FIELDS})
