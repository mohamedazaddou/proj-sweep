"""Deletion mechanics: read-only flags, long-path prefix, cross-volume quarantine."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from proj_sweep import fsops
from proj_sweep.fsops import delete_path, long_path, move_path, strip_long_prefix


@pytest.fixture(autouse=True)
def no_retry_sleep(monkeypatch) -> None:
    """Exercise the retry logic without paying the backoff delay."""
    monkeypatch.setattr(fsops, "RETRY_DELAY", 0.0)


def test_readonly_tree_is_deleted(tmp_path: Path) -> None:
    victim = tmp_path / "node_modules"
    (victim / "pkg").mkdir(parents=True)
    (victim / "pkg" / "index.js").write_text("x")
    (victim / "pkg" / "index.js").chmod(0o444)

    delete_path(victim)

    assert not victim.exists()


def test_delete_path_reports_the_underlying_error(tmp_path: Path, monkeypatch) -> None:
    victim = tmp_path / "node_modules"
    victim.mkdir()
    (victim / "index.js").write_text("x")

    def always_denied(path, *args, **kwargs):
        raise PermissionError(5, "Access is denied", str(path))

    monkeypatch.setattr(shutil, "rmtree", always_denied)

    with pytest.raises(PermissionError) as caught:
        delete_path(victim)
    assert "Access is denied" in str(caught.value)


def test_delete_path_accepts_a_missing_target(tmp_path: Path) -> None:
    delete_path(tmp_path / "already-gone")


def test_move_path_falls_back_to_copy_when_rename_fails(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "src" / "target"
    (source / "classes").mkdir(parents=True)
    (source / "classes" / "App.class").write_bytes(b"x" * 10)

    def cross_device(*args, **kwargs):
        raise OSError(18, "Invalid cross-device link")

    monkeypatch.setattr(os, "rename", cross_device)
    destination = tmp_path / "trash" / "run1" / "target"

    move_path(source, destination)

    assert not source.exists()
    assert (destination / "classes" / "App.class").read_bytes() == b"x" * 10


def test_move_path_keeps_the_source_when_the_copy_fails(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "src" / "target"
    source.mkdir(parents=True)
    (source / "keep.bin").write_text("important")

    def cross_device(*args, **kwargs):
        raise OSError(18, "Invalid cross-device link")

    def broken_copytree(*args, **kwargs):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(os, "rename", cross_device)
    monkeypatch.setattr(shutil, "copytree", broken_copytree)

    with pytest.raises(OSError):
        move_path(source, tmp_path / "trash" / "run1" / "target")
    assert (source / "keep.bin").read_text() == "important"


def test_long_path_prefix_round_trip(tmp_path: Path) -> None:
    plain = tmp_path / "node_modules"
    extended = long_path(plain)

    assert strip_long_prefix(extended) == str(plain)
    if os.name == "nt":
        assert extended.startswith("\\\\?\\")
    else:
        assert extended == str(plain)


def test_delete_path_calls_the_os_in_the_extended_form(tmp_path: Path, monkeypatch) -> None:
    """The prefix must reach the syscall, not only the helper: that is what lifts MAX_PATH."""
    seen: list[str] = []
    real_lstat = os.lstat

    def spy(path, *args, **kwargs):
        seen.append(str(path))
        return real_lstat(path, *args, **kwargs)

    victim = tmp_path / "node_modules"
    victim.mkdir()
    (victim / "index.js").write_text("x")

    monkeypatch.setattr(os, "lstat", spy)
    delete_path(victim)

    assert seen, "the deletion path never stat'ed the target"
    if os.name == "nt":
        assert seen[0].startswith("\\\\?\\")
    else:
        assert seen[0] == str(victim)
