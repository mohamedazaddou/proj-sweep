"""Piloted TUI tests: selection + confirmation must only affect the checked artifacts."""

from __future__ import annotations

from pathlib import Path

from proj_sweep.config import Config
from proj_sweep.scanner import scan
from proj_sweep.tui import SweepApp


def make_app(tree, tmp_path: Path, *, dry_run: bool) -> SweepApp:
    report = scan([tree.root], now=tree.now)
    config = Config(
        roots=[tree.root],
        journal_path=tmp_path / "journal.jsonl",
        trash_dir=tmp_path / "trash",
    )
    return SweepApp(report, [tree.root], config, dry_run=dry_run)


async def test_confirmation_deletes_only_selected_artifacts(tree, tmp_path) -> None:
    app = make_app(tree, tmp_path, dry_run=False)
    targets = [tree.artifact("svc/target"), tree.artifact("py-tool/__pycache__")]
    untouched = [
        tree.artifact("web-app/node_modules"),
        tree.artifact("py-tool/.venv"),
        tree.artifact("web-app/dist"),
    ]

    async with app.run_test() as pilot:
        for target in targets:
            app.focus_artifact(str(target))
            await pilot.pause()
            await pilot.press("space")
            await pilot.pause()
        assert app.selected == {str(path) for path in targets}

        await pilot.press("d")
        await pilot.pause()
        await pilot.click("#confirm-yes")
        await app.workers.wait_for_complete()
        await pilot.pause()

    assert all(not target.exists() for target in targets)
    assert all(path.exists() for path in untouched)
    assert (tree.root / "web-app" / ".git" / "config").exists()
    assert (tmp_path / "journal.jsonl").exists()


async def test_cancel_keeps_everything(tree, tmp_path) -> None:
    app = make_app(tree, tmp_path, dry_run=False)
    target = tree.artifact("web-app/node_modules")

    async with app.run_test() as pilot:
        app.focus_artifact(str(target))
        await pilot.pause()
        await pilot.press("space")
        await pilot.press("d")
        await pilot.pause()
        await pilot.click("#confirm-no")
        await pilot.pause()

    assert target.exists()
    assert not (tmp_path / "journal.jsonl").exists()


async def test_dry_run_never_deletes(tree, tmp_path) -> None:
    app = make_app(tree, tmp_path, dry_run=True)
    target = tree.artifact("svc/target")

    async with app.run_test() as pilot:
        app.focus_artifact(str(target))
        await pilot.pause()
        await pilot.press("space")
        await pilot.press("d")
        await pilot.pause()
        await pilot.click("#confirm-yes")
        await app.workers.wait_for_complete()
        await pilot.pause()

    assert target.exists()
    assert not (tmp_path / "journal.jsonl").exists()


async def test_trash_mode_quarantines_instead_of_deleting(tree, tmp_path) -> None:
    report = scan([tree.root], now=tree.now)
    config = Config(
        roots=[tree.root],
        journal_path=tmp_path / "journal.jsonl",
        trash_dir=tmp_path / "trash",
    )
    app = SweepApp(report, [tree.root], config, dry_run=False, trash=True)
    target = tree.artifact("svc/target")

    async with app.run_test() as pilot:
        app.focus_artifact(str(target))
        await pilot.pause()
        await pilot.press("space")
        await pilot.press("d")
        await pilot.pause()
        await pilot.click("#confirm-yes")
        await app.workers.wait_for_complete()
        await pilot.pause()

    assert not target.exists()
    trashed = list((tmp_path / "trash").rglob("svc-1.0.jar"))
    assert len(trashed) == 1


async def test_filters_hide_artifacts(tree, tmp_path) -> None:
    app = make_app(tree, tmp_path, dry_run=True)

    async with app.run_test() as pilot:
        app.eco_filter = "python"
        app.refresh_rows()
        await pilot.pause()

        visible = {artifact.ecosystem for artifact in app._visible}
        assert visible == {"python"}
        assert len(app._visible) == 3

        app.min_size_bytes = 5000
        app.refresh_rows()
        await pilot.pause()
        assert [a.kind for a in app._visible] == [".venv"]
