"""CLI contract: JSON output, exit codes, dry-run default, filters, exports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from proj_sweep import __version__
from proj_sweep.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def isolated_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("PROJ_SWEEP_CONFIG", raising=False)


def output(result: Any) -> str:
    return str(result.stdout) + str(getattr(result, "stderr", ""))


def test_scan_json_returns_exact_sizes(tree) -> None:
    result = runner.invoke(app, ["scan", "--root", str(tree.root), "--json"])

    assert result.exit_code == 0, output(result)
    payload = json.loads(result.stdout)
    sizes = {a["path"]: a["size_bytes"] for a in payload["artifacts"]}
    for key, expected in tree.sizes.items():
        assert sizes[str(tree.artifact(key))] == expected
    assert payload["totals"]["size_bytes"] == sum(tree.sizes.values())


def test_scan_requires_a_root(tmp_path: Path) -> None:
    result = runner.invoke(app, ["scan"])

    assert result.exit_code == 1
    assert "no scan root" in output(result)


def test_scan_rejects_unknown_ecosystem(tree) -> None:
    result = runner.invoke(app, ["scan", "--root", str(tree.root), "--only", "docker"])

    assert result.exit_code == 1
    assert "unknown ecosystem" in output(result)


def test_scan_rejects_invalid_duration(tree) -> None:
    result = runner.invoke(app, ["scan", "--root", str(tree.root), "--older-than", "3x"])

    assert result.exit_code == 1
    assert "invalid duration" in output(result)


def test_clean_is_dry_run_by_default(tree, snapshot) -> None:
    before = snapshot(tree.root)

    result = runner.invoke(app, ["clean", "--root", str(tree.root)])

    assert result.exit_code == 0, output(result)
    assert "DRY-RUN" in result.stdout
    assert snapshot(tree.root) == before


def test_clean_refuses_without_yes(tree, snapshot) -> None:
    before = snapshot(tree.root)

    result = runner.invoke(app, ["clean", "--root", str(tree.root), "--no-dry-run"])

    assert result.exit_code == 1
    assert "without --yes" in output(result)
    assert snapshot(tree.root) == before


def test_clean_only_python_older_than_30d(tree) -> None:
    result = runner.invoke(
        app,
        [
            "clean",
            "--root",
            str(tree.root),
            "--no-dry-run",
            "--yes",
            "--only",
            "python",
            "--older-than",
            "30d",
        ],
    )

    assert result.exit_code == 0, output(result)
    assert not tree.artifact("py-tool/.venv").exists()
    assert not tree.artifact("py-tool/__pycache__").exists()
    assert tree.artifact("svc/target").exists()
    assert tree.artifact("web-app/node_modules").exists()
    assert "freed" in result.stdout


def test_clean_older_than_skips_recent_artifacts(tree) -> None:
    result = runner.invoke(
        app,
        [
            "clean",
            "--root",
            str(tree.root),
            "--no-dry-run",
            "--yes",
            "--older-than",
            "30d",
        ],
    )

    assert result.exit_code == 0, output(result)
    # web-app artifacts are 40 days old too: age alone selects them.
    assert not tree.artifact("web-app/node_modules").exists()
    assert (tree.root / "web-app" / "src" / "index.js").exists()


def test_scan_exports_json_and_csv(tree, tmp_path: Path) -> None:
    json_path = tmp_path / "report.json"
    csv_path = tmp_path / "report.csv"

    result = runner.invoke(
        app,
        [
            "scan",
            "--root",
            str(tree.root),
            "--export-json",
            str(json_path),
            "--export-csv",
            str(csv_path),
        ],
    )

    assert result.exit_code == 0, output(result)
    payload = json.loads(json_path.read_text())
    assert payload["totals"]["artifacts"] == len(tree.sizes)
    header = csv_path.read_text().splitlines()[0]
    assert header.startswith("path,kind,ecosystem,project_root,size_bytes")
    assert len(csv_path.read_text().splitlines()) == len(tree.sizes) + 1


def test_scan_uses_configured_roots(tree, tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    # json.dumps escapes backslashes: a Windows root pasted raw would be read as TOML
    # escapes ("\Users" -> invalid \U hex value).
    roots = json.dumps(str(tree.root))
    config.write_text(f"roots = [{roots}]\nmax_depth = 4\nstale_days = 30\n")

    result = runner.invoke(app, ["scan", "--config", str(config), "--json"])

    assert result.exit_code == 0, output(result)
    payload = json.loads(result.stdout)
    assert payload["totals"]["artifacts"] == len(tree.sizes)


def test_init_writes_template_and_scan_then_fails(tmp_path: Path) -> None:
    config = tmp_path / "conf" / "config.toml"

    result = runner.invoke(app, ["init", "--config", str(config)])
    assert result.exit_code == 0, output(result)
    assert config.exists()
    assert "roots = []" in config.read_text()

    again = runner.invoke(app, ["init", "--config", str(config)])
    assert again.exit_code == 1
    assert "already exists" in output(again)

    scan_result = runner.invoke(app, ["scan", "--config", str(config)])
    assert scan_result.exit_code == 1
    assert "no scan root" in output(scan_result)


def test_journal_command_prints_entries(tree) -> None:
    clean = runner.invoke(
        app, ["clean", "--root", str(tree.root), "--no-dry-run", "--yes", "--only", "maven"]
    )
    assert clean.exit_code == 0, output(clean)

    result = runner.invoke(app, ["journal", "--json"])

    assert result.exit_code == 0, output(result)
    records = json.loads(result.stdout)
    assert len(records) == 1
    assert records[0]["status"] == "deleted"
    assert Path(records[0]["path"]).parts[-2:] == ("svc", "target")


def test_version_flag() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert f"proj-sweep {__version__}" in result.stdout
