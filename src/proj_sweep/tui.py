"""Textual TUI: browse, filter, select and delete artifacts after confirmation."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    ProgressBar,
    Select,
    Static,
    Tree,
)

from .cleaner import CleanReport, CleanResult, clean_artifacts
from .config import Config, ConfigError, parse_size
from .export import human_size
from .models import Artifact, ScanReport
from .rules import ECOSYSTEMS
from .scanner import ScanError, scan

SORT_KEYS: tuple[str, ...] = ("size", "age", "project", "kind", "ecosystem")


class ConfirmScreen(ModalScreen[bool]):
    """Modal confirmation showing exactly what will be removed and the total."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, count: int, total_bytes: int, *, dry_run: bool, trash: bool) -> None:
        super().__init__()
        self.count = count
        self.total_bytes = total_bytes
        self.dry_run = dry_run
        self.trash = trash

    def compose(self) -> ComposeResult:
        action = "quarantine" if self.trash else "delete"
        if self.dry_run:
            title = f"DRY-RUN: would {action} {self.count} artifact(s)"
        else:
            title = f"{action.capitalize()} {self.count} artifact(s)?"
        with Vertical(id="confirm-dialog"):
            yield Static(title, id="confirm-title")
            yield Static(
                f"{human_size(self.total_bytes)} reclaimable\n"
                "Only the selected artifacts are affected; .git and sources are never touched.",
                id="confirm-body",
            )
            with Horizontal(id="confirm-buttons"):
                yield Button("Confirm", variant="error", id="confirm-yes")
                yield Button("Cancel", variant="default", id="confirm-no")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm-yes")

    def action_cancel(self) -> None:
        self.dismiss(False)


class SweepApp(App[None]):
    """Interactive review of a scan report."""

    TITLE = "proj-sweep"
    SUB_TITLE = "review, select, confirm — nothing is removed without a confirmation"

    CSS = """
    Screen { layout: vertical; }
    #body { height: 1fr; }
    #tree { width: 40; border: round $panel; }
    #right { width: 1fr; }
    #filters { height: 3; padding: 0 1; }
    #filters Select { width: 22; }
    #filters Input { width: 26; margin-left: 1; }
    #artifacts { height: 1fr; }
    #detail { height: 7; border-top: solid $panel; padding: 0 1; }
    #progress { height: 1; display: none; }
    #status { height: 1; padding: 0 1; }
    #confirm-dialog {
        width: 70; height: auto; padding: 1 2;
        border: thick $error; background: $surface;
    }
    ConfirmScreen { align: center middle; }
    #confirm-title { text-style: bold; }
    #confirm-buttons { height: auto; align-horizontal: right; }
    #confirm-buttons Button { margin-left: 2; }
    """

    BINDINGS = [
        Binding("space", "toggle_selection", "Select"),
        Binding("d", "delete", "Delete"),
        Binding("a", "select_all", "All"),
        Binding("n", "clear_selection", "None"),
        Binding("s", "cycle_sort", "Sort"),
        Binding("r", "rescan", "Rescan"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(
        self,
        report: ScanReport,
        roots: list[Path],
        config: Config,
        *,
        dry_run: bool = True,
        trash: bool = False,
    ) -> None:
        super().__init__()
        self.report = report
        self.roots = [Path(root) for root in roots]
        self.config = config
        self.dry_run = dry_run
        self.trash = trash
        self.artifacts: list[Artifact] = list(report.artifacts)
        self.selected: set[str] = set()
        self.sort_key = "size"
        self.sort_reverse = True
        self.eco_filter = "all"
        self.min_size_bytes = 0
        self.min_age_days = 0.0
        self._visible: list[Artifact] = []
        self._clean_total = 0

    # ---------------------------------------------------------------- composition
    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="body"):
            yield Tree("projects", id="tree")
            with Vertical(id="right"):
                with Horizontal(id="filters"):
                    yield Select.from_values(
                        ("all", *ECOSYSTEMS),
                        value="all",
                        allow_blank=False,
                        id="eco-filter",
                    )
                    yield Input(placeholder="min size (10MB)", id="size-filter")
                    yield Input(placeholder="min age (days)", id="age-filter")
                yield DataTable(id="artifacts", cursor_type="row", zebra_stripes=True)
                yield Static("", id="detail")
                yield ProgressBar(total=None, show_eta=False, id="progress")
                yield Static("", id="status")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#artifacts", DataTable)
        table.add_column("sel", key="sel", width=3)
        table.add_column("project", key="project")
        table.add_column("kind", key="kind")
        table.add_column("eco", key="eco", width=7)
        table.add_column("size", key="size", width=10)
        table.add_column("age", key="age", width=6)
        table.add_column("stale", key="stale", width=5)
        table.add_column("offline", key="offline", width=7)
        self._rebuild_tree()
        self.refresh_rows()
        table.focus()

    # ------------------------------------------------------------------- helpers
    def _display_path(self, path: str) -> str:
        candidate = Path(path)
        for root in self.roots:
            try:
                return str(candidate.relative_to(root))
            except ValueError:
                continue
        return path

    def _filtered(self) -> list[Artifact]:
        artifacts = [
            artifact
            for artifact in self.artifacts
            if (self.eco_filter == "all" or artifact.ecosystem == self.eco_filter)
            and artifact.size_bytes >= self.min_size_bytes
            and artifact.age_days >= self.min_age_days
        ]
        key = {
            "size": lambda a: a.size_bytes,
            "age": lambda a: a.age_days,
            "project": lambda a: a.project_root,
            "kind": lambda a: a.kind,
            "ecosystem": lambda a: a.ecosystem,
        }[self.sort_key]
        return sorted(artifacts, key=key, reverse=self.sort_reverse)

    def refresh_rows(self) -> None:
        table = self.query_one("#artifacts", DataTable)
        table.clear()
        self._visible = self._filtered()
        for artifact in self._visible:
            table.add_row(
                "✓" if artifact.path in self.selected else " ",
                self._display_path(artifact.project_root),
                artifact.kind,
                artifact.ecosystem,
                human_size(artifact.size_bytes),
                f"{artifact.age_days:.0f}d",
                "yes" if artifact.stale else "no",
                "yes" if artifact.rebuild_offline else "no",
                key=artifact.path,
            )
        self._update_status()

    def _update_status(self) -> None:
        selected = [a for a in self.artifacts if a.path in self.selected]
        mode = "DRY-RUN" if self.dry_run else ("TRASH" if self.trash else "DELETE")
        arrow = "↓" if self.sort_reverse else "↑"
        self.query_one("#status", Static).update(
            f"{mode} · {len(self._visible)} shown / {len(self.artifacts)} artifact(s)"
            f" · {human_size(sum(a.size_bytes for a in self._visible))}"
            f" · selected {len(selected)} ({human_size(sum(a.size_bytes for a in selected))})"
            f" · sort {self.sort_key}{arrow}"
        )

    def _rebuild_tree(self) -> None:
        tree = self.query_one("#tree", Tree)
        tree.clear()
        tree.root.expand()
        for project in self.report.projects:
            node = tree.root.add(self._display_path(project.path), expand=False)
            for artifact in project.artifacts:
                node.add_leaf(
                    f"{artifact.kind} · {human_size(artifact.size_bytes)}",
                    data=artifact.path,
                )

    def _show_detail(self, artifact: Artifact | None) -> None:
        detail = self.query_one("#detail", Static)
        if artifact is None:
            detail.update("no artifact selected")
            return
        mtime = datetime.fromtimestamp(artifact.mtime, tz=UTC).isoformat(timespec="seconds")
        sources = datetime.fromtimestamp(artifact.sources_mtime, tz=UTC).isoformat(
            timespec="seconds"
        )
        detail.update(
            f"{artifact.path}\n"
            f"{artifact.ecosystem}/{artifact.kind} · {human_size(artifact.size_bytes)}"
            f" · {artifact.file_count} file(s) · built {mtime} · age {artifact.age_days:.1f}d\n"
            f"sources last changed {sources} · stale: {'yes' if artifact.stale else 'no'}\n"
            f"reinstallable offline: {'yes' if artifact.rebuild_offline else 'no'}"
            f" — {artifact.rebuild_note}"
        )

    # -------------------------------------------------------------------- events
    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        index = event.cursor_row
        if 0 <= index < len(self._visible):
            self._show_detail(self._visible[index])

    def on_tree_node_selected(self, event: Tree.NodeSelected[str]) -> None:
        path = event.node.data
        if not isinstance(path, str):
            return
        self.focus_artifact(path)

    def on_select_changed(self, event: Select.Changed) -> None:
        value = event.value
        if isinstance(value, str):
            self.eco_filter = value
            self.refresh_rows()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "size-filter":
            try:
                self.min_size_bytes = parse_size(event.value) if event.value.strip() else 0
            except ConfigError:
                return
        elif event.input.id == "age-filter":
            try:
                self.min_age_days = float(event.value) if event.value.strip() else 0.0
            except ValueError:
                return
        else:
            return
        self.refresh_rows()

    def focus_artifact(self, path: str) -> None:
        """Move the table cursor to *path*, clearing filters if it is hidden."""
        table = self.query_one("#artifacts", DataTable)
        if path not in {a.path for a in self._visible}:
            self.eco_filter = "all"
            self.min_size_bytes = 0
            self.min_age_days = 0.0
            self.query_one("#eco-filter", Select).value = "all"
            self.query_one("#size-filter", Input).value = ""
            self.query_one("#age-filter", Input).value = ""
            self.refresh_rows()
        for index, artifact in enumerate(self._visible):
            if artifact.path == path:
                table.move_cursor(row=index)
                self._show_detail(artifact)
                table.focus()
                return

    # ------------------------------------------------------------------ actions
    def action_toggle_selection(self) -> None:
        table = self.query_one("#artifacts", DataTable)
        index = table.cursor_row
        if not (0 <= index < len(self._visible)):
            return
        artifact = self._visible[index]
        if artifact.path in self.selected:
            self.selected.discard(artifact.path)
            marker = " "
        else:
            self.selected.add(artifact.path)
            marker = "✓"
        table.update_cell(artifact.path, "sel", marker)
        self._update_status()

    def action_select_all(self) -> None:
        self.selected.update(artifact.path for artifact in self._visible)
        self.refresh_rows()

    def action_clear_selection(self) -> None:
        self.selected.clear()
        self.refresh_rows()

    def action_cycle_sort(self) -> None:
        index = SORT_KEYS.index(self.sort_key)
        if self.sort_reverse:
            self.sort_reverse = False
        else:
            self.sort_key = SORT_KEYS[(index + 1) % len(SORT_KEYS)]
            self.sort_reverse = True
        self.refresh_rows()

    def action_rescan(self) -> None:
        try:
            self.report = scan(
                self.roots,
                max_depth=self.config.max_depth,
                stale_days=self.config.stale_days,
            )
        except ScanError as exc:
            self.query_one("#status", Static).update(f"rescan failed: {exc}")
            return
        self.artifacts = list(self.report.artifacts)
        self.selected = {p for p in self.selected if p in {a.path for a in self.artifacts}}
        self._rebuild_tree()
        self.refresh_rows()

    def action_delete(self) -> None:
        targets = [artifact for artifact in self.artifacts if artifact.path in self.selected]
        if not targets:
            self.query_one("#status", Static).update("nothing selected: move and press space")
            return
        total = sum(artifact.size_bytes for artifact in targets)
        self.push_screen(
            ConfirmScreen(len(targets), total, dry_run=self.dry_run, trash=self.trash),
            callback=lambda confirmed: self._start_clean(targets) if confirmed else None,
        )

    def _start_clean(self, targets: list[Artifact]) -> None:
        self._clean_total = len(targets)
        progress = self.query_one("#progress", ProgressBar)
        progress.display = True
        progress.update(total=len(targets), progress=0)
        self.query_one("#status", Static).update(f"processing {len(targets)} artifact(s)...")
        self.run_worker(lambda: self._clean_worker(targets), thread=True, exclusive=True)

    def _clean_worker(self, targets: list[Artifact]) -> None:
        report = clean_artifacts(
            targets,
            self.roots,
            dry_run=self.dry_run,
            trash=self.trash,
            journal_path=self.config.journal_path,
            trash_dir=self.config.trash_dir,
            on_progress=self._progress,
        )
        self.call_from_thread(self._clean_done, report)

    def _progress(self, index: int, artifact: Artifact, result: CleanResult) -> None:
        self.call_from_thread(self._update_progress, index, result)

    def _update_progress(self, index: int, result: CleanResult) -> None:
        self.query_one("#progress", ProgressBar).update(progress=index)
        self.query_one("#status", Static).update(
            f"[{index}/{self._clean_total}] {result.status} {result.path}"
        )

    def _clean_done(self, report: CleanReport) -> None:
        removed = {r.path for r in report.results if r.removed}
        self.artifacts = [a for a in self.artifacts if a.path not in removed]
        self.selected -= removed
        projects = []
        for project in self.report.projects:
            project.artifacts = [a for a in project.artifacts if a.path not in removed]
            if project.artifacts:
                projects.append(project)
        self.report.projects = projects
        self._rebuild_tree()
        self.refresh_rows()
        verb = "would free" if report.dry_run else "freed"
        summary = (
            f"{report.totals()['artifacts']} artifact(s) · {human_size(report.freed_bytes)} {verb}"
            f" · run {report.run_id}"
        )
        if report.refused:
            summary += f" · {len(report.refused)} refused/failed"
        self.query_one("#status", Static).update(summary)
        # A refusal or a failed deletion must say why, not only how many: on Windows this
        # is where the user sees [WinError 5]/[WinError 32] and the path that blocked it.
        reasons = [
            f"{r.status.upper()} {r.path}: {r.reason or 'no reason recorded'}"
            for r in report.refused
        ]
        self.query_one("#detail", Static).update("\n".join([summary, *reasons]))


def run_tui(
    report: ScanReport, roots: list[Path], config: Config, *, dry_run: bool, trash: bool
) -> None:
    SweepApp(report, roots, config, dry_run=dry_run, trash=trash).run()


__all__ = ["SweepApp", "ConfirmScreen", "run_tui"]
