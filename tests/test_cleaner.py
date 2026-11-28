"""Deletion engine: dry-run, journal, quarantine, refusals."""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

import pytest

from proj_sweep.cleaner import clean_artifacts, read_journal
from proj_sweep.scanner import scan


def walk_size(path: Path) -> int:
    """Independent measurement: plain os.walk, no code shared with the scanner."""
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path, followlinks=False):
        for name in filenames:
            total += (Path(dirpath) / name).lstat().st_size
    return total


@pytest.fixture
def journal(tmp_path: Path) -> Path:
    return tmp_path / "state" / "journal.jsonl"


@pytest.fixture
def trash_dir(tmp_path: Path) -> Path:
    return tmp_path / "state" / "trash"


def test_dry_run_changes_nothing(tree, snapshot, journal, trash_dir) -> None:
    report = scan([tree.root], now=tree.now)
    before = snapshot(tree.root)

    result = clean_artifacts(
        report.artifacts,
        [tree.root],
        dry_run=True,
        journal_path=journal,
        trash_dir=trash_dir,
    )

    assert snapshot(tree.root) == before
    assert not journal.exists()
    assert not trash_dir.exists()
    assert all(r.status == "planned" for r in result.results)
    assert result.freed_bytes == report.total_size


def test_real_delete_frees_exactly_the_announced_total(tree, journal) -> None:
    report = scan([tree.root], now=tree.now)
    announced = report.total_size
    independent = sum(walk_size(path) for path in tree.paths.values())
    assert independent == announced

    result = clean_artifacts(report.artifacts, [tree.root], dry_run=False, journal_path=journal)

    assert result.freed_bytes == announced
    assert all(not path.exists() for path in tree.paths.values())
    assert scan([tree.root], now=tree.now).total_size == 0
    # Sources and Git history are untouched.
    assert (tree.root / "web-app" / "src" / "index.js").exists()
    assert (tree.root / "web-app" / ".git" / "config").exists()
    assert (tree.root / "svc" / "pom.xml").exists()


def test_announced_total_matches_post_clean_measure(tree, journal) -> None:
    report = scan([tree.root], now=tree.now)
    measured_before = sum(walk_size(Path(a.path)) for a in report.artifacts)

    result = clean_artifacts(report.artifacts, [tree.root], dry_run=False, journal_path=journal)

    gap = abs(result.freed_bytes - measured_before) / max(1, measured_before)
    assert gap <= 0.01
    assert result.freed_bytes == measured_before


def test_journal_is_jsonl_with_one_line_per_action(tree, journal) -> None:
    report = scan([tree.root], now=tree.now)

    result = clean_artifacts(report.artifacts, [tree.root], dry_run=False, journal_path=journal)

    records = read_journal(journal)
    assert len(records) == len(report.artifacts)
    assert {r["run_id"] for r in records} == {result.run_id}
    assert all(r["status"] == "deleted" for r in records)
    assert all(r["mode"] == "delete" for r in records)
    assert all(r["schema"] == 1 for r in records)
    assert all(r["root"] == str(tree.root) for r in records)
    total = sum(r["size_bytes"] for r in records)
    assert total == result.freed_bytes


def test_journal_is_append_only(tree, journal) -> None:
    report = scan([tree.root], now=tree.now)
    first = report.artifacts[0]
    second = report.artifacts[1]

    clean_artifacts([first], [tree.root], dry_run=False, journal_path=journal)
    lines_after_first = journal.read_text().splitlines()
    clean_artifacts([second], [tree.root], dry_run=False, journal_path=journal)
    lines_after_second = journal.read_text().splitlines()

    assert len(lines_after_first) == 1
    assert len(lines_after_second) == 2
    assert lines_after_second[0] == lines_after_first[0]


def test_trash_moves_artifact_with_relative_structure(tree, journal, trash_dir) -> None:
    report = scan([tree.root], now=tree.now)
    target = tree.artifact("py-tool/.venv")

    result = clean_artifacts(
        report.artifacts,
        [tree.root],
        dry_run=False,
        trash=True,
        journal_path=journal,
        trash_dir=trash_dir,
    )

    assert not target.exists()
    trashed = [r for r in result.results if r.path == str(target)]
    assert len(trashed) == 1
    assert trashed[0].status == "trashed"
    destination = Path(trashed[0].trash_path or "")
    assert destination.exists()
    assert destination.relative_to(trash_dir / result.run_id) == Path("py-tool/.venv")
    assert (destination / "lib" / "python3.12" / "site-packages" / "pkg" / "x.py").exists()
    record = next(r for r in read_journal(journal) if r["path"] == str(target))
    assert record["mode"] == "trash"
    assert record["trash_path"] == str(destination)


def test_refused_artifact_is_not_deleted_and_does_not_stop_the_rest(
    tree, journal, tmp_path
) -> None:
    report = scan([tree.root], now=tree.now)
    outside = tmp_path / "outside" / "node_modules"
    outside.mkdir(parents=True)
    (outside / "keep.js").write_text("keep me")
    rogue = dataclasses.replace(
        report.artifacts[0],
        path=str(outside),
        project_root=str(tmp_path / "outside"),
    )

    result = clean_artifacts(
        [rogue, *report.artifacts],
        [tree.root],
        dry_run=False,
        journal_path=journal,
    )

    assert (outside / "keep.js").exists()
    refused = [r for r in result.results if r.status == "refused"]
    assert len(refused) == 1
    assert "outside the declared roots" in (refused[0].reason or "")
    assert result.freed_bytes == report.total_size
    assert len(read_journal(journal)) == len(report.artifacts) + 1


def test_missing_artifact_is_refused_not_fatal(tree, journal) -> None:
    report = scan([tree.root], now=tree.now)
    ghost = dataclasses.replace(
        report.artifacts[0], path=str(tree.root / "web-app" / "node_modules-ghost")
    )

    result = clean_artifacts([ghost], [tree.root], dry_run=False, journal_path=journal)

    assert result.results[0].status == "refused"
    assert result.freed_bytes == 0
    assert json.loads(journal.read_text().splitlines()[0])["status"] == "refused"


def test_dry_run_with_trash_creates_nothing(tree, journal, trash_dir) -> None:
    report = scan([tree.root], now=tree.now)

    clean_artifacts(
        report.artifacts,
        [tree.root],
        dry_run=True,
        trash=True,
        journal_path=journal,
        trash_dir=trash_dir,
    )

    assert all(path.exists() for path in tree.paths.values())
    assert not trash_dir.exists()
    assert not journal.exists()


def test_clean_without_resolvable_root_raises(tree) -> None:
    report = scan([tree.root], now=tree.now)
    from proj_sweep.safety import UnsafePathError

    with pytest.raises(UnsafePathError, match="can be resolved"):
        clean_artifacts(report.artifacts, [tree.root / "gone"], dry_run=False)
