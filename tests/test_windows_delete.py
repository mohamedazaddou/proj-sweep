"""Windows deletion traps: read-only files, paths past MAX_PATH, transient locks.

The first three tests are the reproduction of the reported bug: on Windows a tree that
contains a read-only file fails with ``[WinError 5]`` under a plain ``shutil.rmtree``, a tree
nesting past 260 characters fails with ``[WinError 206]``, and a handle held for a moment
fails with ``[WinError 32]``. They pass on POSIX either way (unlinking a read-only file only
needs a writable directory), so the ``windows-latest`` CI job is what makes them meaningful.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from proj_sweep.cleaner import clean_artifacts
from proj_sweep.scanner import scan


@pytest.fixture
def journal(tmp_path: Path) -> Path:
    return tmp_path / "state" / "journal.jsonl"


@pytest.fixture
def trash_dir(tmp_path: Path) -> Path:
    return tmp_path / "state" / "trash"


def test_readonly_file_does_not_block_deletion(tree, journal) -> None:
    report = scan([tree.root], now=tree.now)
    target = tree.artifact("web-app/node_modules")
    (target / "a" / "index.js").chmod(0o444)

    result = clean_artifacts(report.artifacts, [tree.root], dry_run=False, journal_path=journal)

    assert not target.exists()
    statuses = {Path(r.path).name: r.status for r in result.results}
    assert statuses["node_modules"] == "deleted"
    assert result.freed_bytes == report.total_size


def test_readonly_file_does_not_block_quarantine(tree, journal, trash_dir) -> None:
    report = scan([tree.root], now=tree.now)
    target = tree.artifact("svc/target")
    (target / "svc-1.0.jar").chmod(0o444)

    result = clean_artifacts(
        report.artifacts,
        [tree.root],
        dry_run=False,
        trash=True,
        journal_path=journal,
        trash_dir=trash_dir,
    )

    assert not target.exists()
    trashed = next(r for r in result.results if Path(r.path) == target)
    assert trashed.status == "trashed"
    assert (Path(trashed.trash_path or "") / "svc-1.0.jar").exists()


def test_deletion_works_past_max_path(tmp_path: Path, journal: Path) -> None:
    """A tree nested past 260 characters: ``node_modules`` does this on Windows."""
    root = tmp_path / "projects"
    project = root / "web-app"
    project.mkdir(parents=True)
    (project / "package.json").write_text("{}")
    artifact = project / "node_modules"
    deep = artifact
    while len(str(deep)) < 300:
        deep = deep / "nested-dir"
    # The fixture itself needs the extended form to exist past MAX_PATH on Windows; this
    # deliberately does not call the helper under test, so the reproduction stays honest.
    create = str(deep) if os.name != "nt" else "\\\\?\\" + str(deep)
    os.makedirs(create)
    (Path(create) / "index.js").write_text("x")

    report = scan([root], now=1700000000.0)
    assert len(report.artifacts) == 1
    assert Path(report.artifacts[0].path).name == "node_modules"

    result = clean_artifacts(report.artifacts, [root], dry_run=False, journal_path=journal)

    assert result.results[0].status == "deleted", result.results[0].reason
    assert not artifact.exists()


def test_transient_lock_is_retried_then_succeeds(tree, journal, monkeypatch) -> None:
    report = scan([tree.root], now=tree.now)
    target = tree.artifact("svc/target")
    real_rmtree = shutil.rmtree
    calls = {"n": 0}

    def flaky_rmtree(path, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise PermissionError(32, "The process cannot access the file", str(path))
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", flaky_rmtree)

    result = clean_artifacts(report.artifacts, [tree.root], dry_run=False, journal_path=journal)

    assert calls["n"] >= 2
    assert not target.exists()
    assert {Path(r.path): r.status for r in result.results}[target] == "deleted"


def test_persistent_failure_is_reported_and_does_not_stop_the_rest(
    tree, journal, monkeypatch
) -> None:
    report = scan([tree.root], now=tree.now)
    blocked = tree.artifact("svc/target")
    real_rmtree = shutil.rmtree

    def failing_rmtree(path, *args, **kwargs):
        if Path(path).name == "target":
            raise PermissionError(5, "Access is denied", str(path))
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", failing_rmtree)

    result = clean_artifacts(report.artifacts, [tree.root], dry_run=False, journal_path=journal)

    statuses = {Path(r.path): r.status for r in result.results}
    assert statuses[blocked] == "failed"
    assert blocked.exists()
    assert sum(1 for status in statuses.values() if status == "deleted") == len(statuses) - 1
    failed = next(r for r in result.results if Path(r.path) == blocked)
    # OSError.__str__ repr-escapes the filename on Windows, so compare on the leaf name.
    assert "target" in (failed.reason or "")
    assert "Access is denied" in (failed.reason or "")


def test_failure_reason_reaches_the_json_payload(tree, journal, monkeypatch) -> None:
    """``clean --json`` serialises the reason, so a failed artifact is never silent."""
    report = scan([tree.root], now=tree.now)
    blocked = tree.artifact("py-tool/.venv")
    item = next(a for a in report.artifacts if Path(a.path) == blocked)

    def failing_rmtree(path, *args, **kwargs):
        raise PermissionError(5, "Access is denied", str(path))

    monkeypatch.setattr(shutil, "rmtree", failing_rmtree)

    result = clean_artifacts([item], [tree.root], dry_run=False, journal_path=journal)

    entry = result.to_dict()["results"][0]
    assert entry["status"] == "failed"
    assert "Access is denied" in entry["reason"]
    assert result.to_dict()["totals"]["failed"] == 1
