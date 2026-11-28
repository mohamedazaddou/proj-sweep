"""Safety gate: everything that must be refused before a destructive call."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from proj_sweep.safety import UnsafePathError, validate_target


@pytest.fixture
def root(tmp_path: Path) -> Path:
    base = tmp_path / "root"
    base.mkdir()
    return base


def make_artifact(root: Path, name: str = "node_modules") -> Path:
    artifact = root / "app" / name
    artifact.mkdir(parents=True)
    (artifact / "index.js").write_text("x")
    return artifact


def test_accepts_artifact_inside_root(root: Path) -> None:
    artifact = make_artifact(root)
    assert validate_target(artifact, [root], "node_modules") == artifact.resolve()


def test_refuses_path_outside_root(root: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside" / "node_modules"
    outside.mkdir(parents=True)
    (outside / "x.js").write_text("x")

    with pytest.raises(UnsafePathError, match="outside the declared roots"):
        validate_target(outside, [root], "node_modules")


def test_refuses_dotdot_escape(root: Path) -> None:
    escaped = root / "app" / ".." / ".." / "node_modules"
    (root / "app").mkdir()
    (root.parent / "node_modules").mkdir()

    with pytest.raises(UnsafePathError, match="outside the declared roots"):
        validate_target(escaped, [root], "node_modules")


def test_refuses_symlink_artifact(root: Path, tmp_path: Path) -> None:
    target = tmp_path / "real-node-modules"
    target.mkdir()
    (target / "index.js").write_text("x")
    link = root / "app" / "node_modules"
    link.parent.mkdir()
    os.symlink(target, link)

    with pytest.raises(UnsafePathError, match="symlink"):
        validate_target(link, [root], "node_modules")


def test_refuses_symlinked_parent_escaping_root(root: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    (outside / "node_modules").mkdir(parents=True)
    link = root / "app"
    link.mkdir()
    os.symlink(outside, link / "vendor-link")

    with pytest.raises(UnsafePathError, match="outside the declared roots"):
        validate_target(link / "vendor-link" / "node_modules", [root], "node_modules")


def test_refuses_git_directory(root: Path) -> None:
    artifact = root / "app" / ".git" / "node_modules"
    artifact.mkdir(parents=True)

    with pytest.raises(UnsafePathError, match=r"\.git"):
        validate_target(artifact, [root], "node_modules")


def test_refuses_declared_root_itself(root: Path) -> None:
    with pytest.raises(UnsafePathError, match="root itself"):
        validate_target(root, [root], "node_modules")


def test_refuses_unknown_artifact_name(root: Path) -> None:
    artifact = root / "app" / "src"
    artifact.mkdir(parents=True)

    with pytest.raises(UnsafePathError, match="not a known artifact"):
        validate_target(artifact, [root], "src")


def test_refuses_missing_target(root: Path) -> None:
    with pytest.raises(UnsafePathError, match="does not exist"):
        validate_target(root / "app" / "node_modules", [root], "node_modules")


def test_refuses_without_any_root(root: Path) -> None:
    artifact = make_artifact(root)
    with pytest.raises(UnsafePathError, match="no scan root"):
        validate_target(artifact, [], "node_modules")


def test_go_binary_is_allowed_by_kind(root: Path) -> None:
    binary = root / "go-app" / "app"
    binary.parent.mkdir()
    binary.write_bytes(b"\x7fELF")
    assert validate_target(binary, [root], "go-binary") == binary.resolve()
