"""Command-line interface (Typer). The engine stays free of Typer imports."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer

from . import __version__
from .cleaner import CleanReport, clean_artifacts, read_journal
from .config import (
    Config,
    ConfigError,
    load_config,
    parse_duration,
    parse_size,
    write_template,
)
from .export import render_clean, render_scan, write_csv, write_json
from .models import ScanReport, filter_report
from .rules import ECOSYSTEMS
from .scanner import ScanError, scan

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Audit and reclaim disk space from stale build artifacts.",
)

RootOption = Annotated[
    list[Path] | None,
    typer.Option("--root", "-r", help="Scan root (repeatable). Overrides the config."),
]
ConfigOption = Annotated[Path | None, typer.Option("--config", help="Config file path.")]
DepthOption = Annotated[int | None, typer.Option("--max-depth", help="Project depth.")]
StaleOption = Annotated[int | None, typer.Option("--stale-days", help="Stale threshold.")]
OnlyOption = Annotated[
    str | None, typer.Option("--only", help="Comma-separated ecosystems (node,maven,...).")
]
OlderOption = Annotated[
    str | None, typer.Option("--older-than", help="Minimum age, e.g. 30d, 12h, 2w.")
]
SizeOption = Annotated[
    str | None, typer.Option("--min-size", help="Minimum artifact size, e.g. 10MB.")
]
JsonOption = Annotated[bool, typer.Option("--json", help="Print machine-readable JSON.")]


def _fail(message: str, code: int = 1) -> typer.Exit:
    typer.echo(f"error: {message}", err=True)
    return typer.Exit(code)


def _parse_only(value: str | None) -> frozenset[str] | None:
    if not value:
        return None
    names = {part.strip().lower() for part in value.split(",") if part.strip()}
    unknown = names - set(ECOSYSTEMS)
    if unknown:
        raise ConfigError(
            f"unknown ecosystem(s): {', '.join(sorted(unknown))} (known: {', '.join(ECOSYSTEMS)})"
        )
    return frozenset(names)


@dataclass(slots=True)
class Prepared:
    config: Config
    roots: list[Path]
    report: ScanReport


def _prepare(
    *,
    root: list[Path] | None,
    config_path: Path | None,
    max_depth: int | None,
    stale_days: int | None,
    only: str | None,
    older_than: str | None,
    min_size: str | None,
) -> Prepared:
    config = load_config(config_path)
    roots = [Path(p).expanduser() for p in root] if root else config.resolved_roots()
    if not roots:
        raise ConfigError(
            "no scan root: pass --root PATH or set roots in the config (see `sweep init`)"
        )
    report = scan(
        roots,
        max_depth=max_depth if max_depth is not None else config.max_depth,
        stale_days=stale_days if stale_days is not None else config.stale_days,
    )
    filtered = filter_report(
        report,
        ecosystems=_parse_only(only),
        older_than_days=parse_duration(older_than) if older_than else None,
        min_size_bytes=parse_size(min_size) if min_size else 0,
    )
    return Prepared(config=config, roots=roots, report=filtered)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"proj-sweep {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show version and exit.",
    ),
) -> None:
    """proj-sweep: find and remove stale build artifacts, safely."""


@app.command("scan")
def scan_command(
    root: RootOption = None,
    config_path: ConfigOption = None,
    max_depth: DepthOption = None,
    stale_days: StaleOption = None,
    only: OnlyOption = None,
    older_than: OlderOption = None,
    min_size: SizeOption = None,
    json_output: JsonOption = False,
    export_json: Annotated[Path | None, typer.Option("--export-json")] = None,
    export_csv: Annotated[Path | None, typer.Option("--export-csv")] = None,
) -> None:
    """Scan roots and report reclaimable artifacts (read-only)."""
    try:
        prepared = _prepare(
            root=root,
            config_path=config_path,
            max_depth=max_depth,
            stale_days=stale_days,
            only=only,
            older_than=older_than,
            min_size=min_size,
        )
    except (ConfigError, ScanError) as exc:
        raise _fail(str(exc)) from exc

    report = prepared.report
    if export_json is not None:
        write_json(report, export_json)
    if export_csv is not None:
        write_csv(report, export_csv)
    if json_output:
        typer.echo(report.to_json(), nl=False)
    else:
        typer.echo(render_scan(report))


@app.command()
def clean(
    root: RootOption = None,
    config_path: ConfigOption = None,
    max_depth: DepthOption = None,
    stale_days: StaleOption = None,
    only: OnlyOption = None,
    older_than: OlderOption = None,
    min_size: SizeOption = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run/--no-dry-run", help="Plan only (default: on).")
    ] = True,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Required to really delete.")] = False,
    trash: Annotated[bool, typer.Option("--trash", help="Quarantine instead of deleting.")] = False,
    json_output: JsonOption = False,
) -> None:
    """Delete (or quarantine) matching artifacts. Dry-run unless --no-dry-run --yes."""
    if not dry_run and not yes:
        raise _fail("refusing to delete without --yes (use --dry-run to plan)")
    try:
        prepared = _prepare(
            root=root,
            config_path=config_path,
            max_depth=max_depth,
            stale_days=stale_days,
            only=only,
            older_than=older_than,
            min_size=min_size,
        )
        report: CleanReport = clean_artifacts(
            prepared.report.artifacts,
            prepared.roots,
            dry_run=dry_run,
            trash=trash,
            journal_path=prepared.config.journal_path,
            trash_dir=prepared.config.trash_dir,
        )
    except (ConfigError, ScanError) as exc:
        raise _fail(str(exc)) from exc

    if json_output:
        typer.echo(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        typer.echo(render_clean(report))
    if report.refused:
        raise typer.Exit(3)


@app.command()
def tui(
    root: RootOption = None,
    config_path: ConfigOption = None,
    max_depth: DepthOption = None,
    stale_days: StaleOption = None,
    only: OnlyOption = None,
    older_than: OlderOption = None,
    min_size: SizeOption = None,
    dry_run: Annotated[
        bool | None,
        typer.Option("--dry-run/--no-dry-run", help="Override the config dry_run setting."),
    ] = None,
    trash: Annotated[bool, typer.Option("--trash", help="Quarantine instead of deleting.")] = False,
) -> None:
    """Open the interactive TUI (read-only until a confirmation)."""
    try:
        prepared = _prepare(
            root=root,
            config_path=config_path,
            max_depth=max_depth,
            stale_days=stale_days,
            only=only,
            older_than=older_than,
            min_size=min_size,
        )
    except (ConfigError, ScanError) as exc:
        raise _fail(str(exc)) from exc

    from .tui import SweepApp  # imported here so the CLI works without a terminal stack

    SweepApp(
        report=prepared.report,
        roots=prepared.roots,
        config=prepared.config,
        dry_run=prepared.config.dry_run if dry_run is None else dry_run,
        trash=trash,
    ).run()


@app.command()
def journal(
    config_path: ConfigOption = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Last N entries.")] = 20,
    json_output: JsonOption = False,
) -> None:
    """Print the append-only deletion journal."""
    config = load_config(config_path)
    records = read_journal(config.journal_path, limit=limit)
    if json_output:
        typer.echo(json.dumps(records, indent=2, ensure_ascii=False))
        return
    if not records:
        typer.echo(f"no entry in {config.journal_path}")
        return
    for record in records:
        typer.echo(
            f"{record.get('ts', '?')}  {record.get('status', '?'):<8}  "
            f"{record.get('size_bytes', 0):>12}  {record.get('path', '?')}"
        )


@app.command("init")
def init_config(
    config_path: ConfigOption = None,
    force: Annotated[bool, typer.Option("--force", help="Overwrite an existing config.")] = False,
) -> None:
    """Write a commented configuration template."""
    try:
        written = write_template(config_path, force=force)
    except ConfigError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"wrote {written}")


if __name__ == "__main__":  # pragma: no cover
    sys.exit(app())
