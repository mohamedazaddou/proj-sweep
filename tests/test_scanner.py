"""Scan engine: detection, measurement, stale scoring, pruning."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from proj_sweep.models import filter_report
from proj_sweep.scanner import ScanError, measure_tree, scan


def test_detects_projects_by_marker_not_by_name(tree) -> None:
    report = scan([tree.root], now=tree.now)

    projects = {Path(p.path).name for p in report.projects}
    assert projects == {"web-app", "svc", "py-tool"}
    # The decoy holds node_modules/ and dist/ but no marker: it must stay invisible.
    assert "decoy" not in projects
    assert all("decoy" not in a.path for a in report.artifacts)


def test_artifact_sizes_are_exact(tree) -> None:
    report = scan([tree.root], now=tree.now)
    measured = {a.path: a.size_bytes for a in report.artifacts}

    for key, expected in tree.sizes.items():
        assert measured[str(tree.artifact(key))] == expected, key

    assert len(report.artifacts) == len(tree.sizes)
    assert report.total_size == sum(tree.sizes.values())


def test_file_counts_and_kinds(tree) -> None:
    report = scan([tree.root], now=tree.now)
    by_path = {a.path: a for a in report.artifacts}

    node_modules = by_path[str(tree.artifact("web-app/node_modules"))]
    assert node_modules.kind == "node_modules"
    assert node_modules.ecosystem == "node"
    assert node_modules.file_count == 3

    target = by_path[str(tree.artifact("svc/target"))]
    assert target.ecosystem == "maven"
    assert target.file_count == 2


def test_stale_requires_old_artifact_and_inert_sources(tree) -> None:
    report = scan([tree.root], now=tree.now, stale_days=30)
    by_path = {a.path: a for a in report.artifacts}

    assert by_path[str(tree.artifact("svc/target"))].stale is True
    assert by_path[str(tree.artifact("py-tool/.venv"))].stale is True
    # web-app sources changed after the build: node_modules is old but not stale.
    assert by_path[str(tree.artifact("web-app/node_modules"))].stale is False
    assert by_path[str(tree.artifact("web-app/node_modules"))].age_days == pytest.approx(
        40, abs=0.1
    )


def test_stale_threshold_is_configurable(tree) -> None:
    report = scan([tree.root], now=tree.now, stale_days=60)
    assert all(not a.stale for a in report.artifacts)


def test_max_depth_limits_project_discovery(tmp_path: Path) -> None:
    nested = tmp_path / "deep" / "a" / "b" / "proj"
    (nested / "node_modules").mkdir(parents=True)
    (nested / "package.json").write_text("{}")
    (nested / "node_modules" / "x.js").write_text("x" * 10)

    assert scan([tmp_path / "deep"], max_depth=2, now=1_800_000_000.0).artifacts == []
    found = scan([tmp_path / "deep"], max_depth=3, now=1_800_000_000.0)
    assert [a.kind for a in found.artifacts] == ["node_modules"]


def test_symlinked_artifact_is_skipped(tmp_path: Path) -> None:
    project = tmp_path / "app"
    project.mkdir()
    (project / "package.json").write_text("{}")
    real = tmp_path / "elsewhere"
    real.mkdir()
    (real / "payload.js").write_text("x" * 100)
    os.symlink(real, project / "node_modules")

    report = scan([tmp_path], now=1_800_000_000.0)

    assert report.artifacts == []
    assert any("symlinked artifact" in warning for warning in report.warnings)


def test_measure_does_not_follow_symlinks(tmp_path: Path) -> None:
    artifact = tmp_path / "node_modules"
    artifact.mkdir()
    (artifact / "real.js").write_text("x" * 100)
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"y" * 12_345)
    link = artifact / "link"
    os.symlink(outside, link)

    measured = measure_tree(artifact)

    # The link is counted as one entry at its own size (the target path length on POSIX,
    # 0 on Windows reparse points) and its 12 KB target is never walked.
    assert measured.file_count == 2
    assert measured.size_bytes == 100 + link.lstat().st_size
    assert measured.size_bytes < outside.stat().st_size


def test_symlinked_project_directory_is_not_followed(tmp_path: Path) -> None:
    real = tmp_path / "real-project"
    (real / "node_modules").mkdir(parents=True)
    (real / "package.json").write_text("{}")
    (real / "node_modules" / "x.js").write_text("x" * 10)
    scan_root = tmp_path / "scan"
    scan_root.mkdir()
    os.symlink(real, scan_root / "linked")

    assert scan([scan_root], now=1_800_000_000.0).artifacts == []


def test_gradle_build_is_attributed_to_gradle(tmp_path: Path) -> None:
    project = tmp_path / "gradle-app"
    (project / "build").mkdir(parents=True)
    (project / "build.gradle.kts").write_text("plugins {}")
    (project / "build" / "libs" / "app.jar").parent.mkdir(parents=True)
    (project / "build" / "libs" / "app.jar").write_bytes(b"j" * 2048)

    report = scan([tmp_path], now=1_800_000_000.0)

    assert len(report.artifacts) == 1
    artifact = report.artifacts[0]
    assert (artifact.kind, artifact.ecosystem, artifact.size_bytes) == ("build", "gradle", 2048)


@pytest.mark.skipif(
    os.name == "nt",
    reason="Windows has no executable bit: go-binary detection is POSIX-only (see limits)",
)
def test_go_binaries_detected_by_magic_only(tmp_path: Path) -> None:
    project = tmp_path / "go-app"
    project.mkdir()
    (project / "go.mod").write_text("module example.com/app\n\ngo 1.22\n")
    (project / "main.go").write_text("package main\n")
    binary = project / "app"
    binary.write_bytes(b"\x7fELF" + b"\x00" * 500)
    binary.chmod(0o755)
    script = project / "deploy.sh"
    script.write_text("#!/bin/sh\necho hi\n")
    script.chmod(0o755)

    report = scan([tmp_path], now=1_800_000_000.0)

    assert [(a.kind, a.ecosystem) for a in report.artifacts] == [("go-binary", "go")]
    assert report.artifacts[0].size_bytes == 504


def test_overlapping_roots_do_not_duplicate(tmp_path: Path, tree) -> None:
    report = scan([tree.root, tree.artifact("web-app/node_modules")], now=tree.now)

    assert len(report.artifacts) == len(tree.sizes)
    assert len({a.path for a in report.artifacts}) == len(report.artifacts)


def test_missing_root_raises(tmp_path: Path) -> None:
    with pytest.raises(ScanError, match="does not exist"):
        scan([tmp_path / "nope"], now=1_800_000_000.0)


def test_no_root_raises() -> None:
    with pytest.raises(ScanError, match="no scan root"):
        scan([], now=1_800_000_000.0)


def test_report_serialises_to_stable_json(tree) -> None:
    import json

    report = scan([tree.root], now=tree.now)
    payload = json.loads(report.to_json())

    assert payload["schema_version"] == 1
    assert payload["totals"]["size_bytes"] == sum(tree.sizes.values())
    assert payload["totals"]["artifacts"] == len(tree.sizes)
    assert {a["kind"] for a in payload["artifacts"]} >= {"node_modules", "target", ".venv"}
    assert all(a["path"].startswith(str(tree.root)) for a in payload["artifacts"])


def test_filter_report_keeps_projects_consistent(tree) -> None:
    report = scan([tree.root], now=tree.now)
    only_python = filter_report(report, ecosystems=frozenset({"python"}))

    assert {a.ecosystem for a in only_python.artifacts} == {"python"}
    assert [Path(p.path).name for p in only_python.projects] == ["py-tool"]
    assert only_python.totals()["artifacts"] == 3
