# TUI guide

```bash
sweep tui
sweep tui --only node --older-than 30d
sweep tui --trash          # quarantine instead of deleting
```

`sweep tui` opens a read-only browser of the scan report. Nothing is removed until you
select artifacts, press `d`, and confirm in the modal.

![proj-sweep TUI](assets/tui.png)

## Layout

| Area | Content |
|---|---|
| header | app name and the reminder that nothing is removed without a confirmation |
| left tree | project → artifact tree; selecting a leaf focuses it in the table |
| filter bar | ecosystem select, minimum size (`10MB`), minimum age in days |
| table | one row per artifact: selection, project, kind, ecosystem, size, age, stale, offline |
| detail panel | absolute path, kind, size, file count, build time, source mtime, stale flag, offline-rebuild note |
| progress bar | appears only while a clean is running |
| status bar | mode (`DRY-RUN` / `TRASH` / `DELETE`), visible / total artifacts, total size, selection, current sort |

Rows are sorted by size, largest first, on open. The table uses the absolute artifact path
as its row key, so a selection survives a rescan of the same artifacts.

## Keyboard

| Key | Action |
|---|---|
| `↑` / `↓` | move the cursor in the table |
| `space` | toggle the selection on the current row |
| `a` | select all **visible** rows (filters apply) |
| `n` | clear the selection |
| `s` | cycle sort: size → age → project → kind → ecosystem (and toggle the direction) |
| `r` | rescan the roots with the current config |
| `d` | open the confirmation modal for the selection |
| `q` | quit |
| `escape` | close the modal without doing anything |

Selecting a node in the tree moves the table cursor to that artifact; if a filter hides
it, the filters are reset so the row is visible.

## Filters

- The ecosystem select lists `all` plus every supported ecosystem.
- Minimum size uses the same syntax as `--min-size` (`10MB`, `512K`, `1.5GiB`, bytes).
- Minimum age is a number of days (`30`). Empty means no filter.

Filtering never changes the selection: rows hidden by a filter stay selected, and the
status bar keeps counting them.

## Confirmation

Press `d` with at least one artifact selected. If nothing is selected, the status bar says
`nothing selected: move and press space` and no modal opens.

![Confirmation modal: DRY-RUN, number of artifacts and total size](assets/tui-confirm.png)

The modal states the mode and the exact payload:

- **DRY-RUN** — `DRY-RUN: would delete 2 artifact(s)`; nothing is touched, nothing is
  journaled.
- **DELETE** — `Delete 2 artifact(s)?`; artifacts are removed after validation.
- **TRASH** — `Quarantine 2 artifact(s)?`; artifacts are moved to the quarantine.

A progress bar then walks the selection; the status line names each result as it is
processed, and the final line summarises `N artifact(s) · size freed · run <run_id>`, plus
`N refused/failed` when the safety gate rejected something.

Deleted artifacts disappear from the table and the tree immediately; refused ones stay
visible with the reason in the status line.

## Modes

| Mode | How to get it | Effect |
|---|---|---|
| DRY-RUN | default (`dry_run = true` in the config) | plan only, no filesystem change |
| DELETE | `--no-dry-run` | validated recursive deletion |
| TRASH | `--trash` | validated move to the quarantine directory |

`--trash` does not imply `--no-dry-run`: `sweep tui --trash` still starts in dry-run mode
and reports what it *would* quarantine. Combine both for real quarantine:
`sweep tui --trash --no-dry-run`.

## What the TUI does not do

- It does not edit the configuration (no in-app root picker).
- It does not restore from the quarantine.
- It does not detect artifacts after the initial scan unless you press `r`.
