# Quickstart

Five commands from zero to a clean machine. Nothing is deleted until you ask for it
explicitly.

## 1. Declare the roots you allow proj-sweep to touch

```bash
sweep init
$EDITOR ~/.config/proj-sweep/config.toml
```

```toml
roots = ["~/projects", "~/work"]
max_depth = 4
stale_days = 30
```

The declared roots are the **only** places this tool will ever delete inside. A path that
resolves outside them is refused, even if it looks like an artifact.

## 2. Scan (read-only)

```bash
sweep scan
```

```
Scan 2026-11-28T12:00:00+00:00 · 1 root(s) · depth 4 · stale >= 30d
PROJECT              KIND          ECO     SIZE      AGE  STALE  OFFLINE
svc                  target        maven   1.2 GiB    73d  yes    no
rs-app               target        rust    620.0 MiB  55d  yes    no
web-app              node_modules  node    412.0 MiB  41d  no     yes
TOTAL 3 artifact(s) · 2.2 GiB · stale 1.8 GiB · 3 project(s)
```

`scan` never writes anything, not even the journal. It reports apparent size, age, stale
flag and an offline-rebuild hint.

Narrow it down with the filters:

```bash
sweep scan --only node,maven          # ecosystems
sweep scan --older-than 30d           # 30d, 12h, 2w, bare days
sweep scan --min-size 100MB
sweep scan --max-depth 2
sweep scan --root ~/src --root ~/work  # overrides the config roots
```

## 3. Plan the cleanup (dry-run)

```bash
sweep clean --only node --older-than 30d
```

```
DRY-RUN · run 20261128T120500Z-1f3c · 2 artifact(s)
STATUS   SIZE       ARTIFACT
planned  412.0 MiB  /home/me/projects/web-app/node_modules
planned  240.0 MiB  /home/me/projects/api/dist
TOTAL 652.0 MiB would be freed
```

A dry-run is indistinguishable from no run at all: no filesystem change, no journal line.

## 4. Delete, or quarantine

```bash
# Real deletion: both flags are required. Without --yes it exits non-zero.
sweep clean --only node --older-than 30d --no-dry-run --yes

# Safer: move to the quarantine instead, then delete it at your own pace.
sweep clean --only node --older-than 30d --no-dry-run --yes --trash
```

`--trash` moves artifacts to `~/.local/state/proj-sweep/trash/<run_id>/`, keeping the path
relative to the root, so restoring is a `mv` back. The journal line records the
`trash_path`.

Every executed action is appended to `~/.local/state/proj-sweep/journal.jsonl`:

```bash
sweep journal --limit 5
sweep journal --json | jq '.[-1]'
```

## 5. Or review interactively

```bash
sweep tui
```

Sort by size, select rows with `space`, press `d`, check the total in the confirmation
modal, confirm. See the [TUI guide](tui.md).

## Scripting and cron

```bash
# Machine-readable, stdout stays pure JSON; diagnostics go to stderr.
sweep scan --json | jq '.totals'

# Weekly cleanup of stale Node artifacts, quarantined, in a crontab.
15 4 * * 1  sweep clean --only node --older-than 30d --trash --no-dry-run --yes --json >> ~/proj-sweep.cron.log 2>&1
```

Exit code `3` means at least one artifact was refused by the safety gate or failed to
delete — the run still processed the others. See [Exit codes](exit-codes.md).

## Export a report

```bash
sweep scan --export-json report.json
sweep scan --export-csv report.csv
```

Columns of the CSV: `path, kind, ecosystem, project_root, size_bytes, file_count, mtime,
sources_mtime, age_days, stale, rebuild_offline, rebuild_note`.
