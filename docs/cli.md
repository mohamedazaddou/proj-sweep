# CLI reference

```
sweep [--version] COMMAND [OPTIONS]
```

Commands: `scan`, `clean`, `tui`, `journal`, `init`. `sweep` with no command prints the
help and exits with code `2`.

## Global behaviour

- `--json` writes **only** JSON on stdout; diagnostics and errors go to stderr.
- Filters (`--only`, `--older-than`, `--min-size`, `--max-depth`) apply to `scan`, `clean`
  and `tui` identically.
- `--root` is repeatable and **replaces** the roots from the configuration file.
- `--config PATH` selects another configuration file; `PROJ_SWEEP_CONFIG` does the same.
- CLI options override config values (`--max-depth`, `--stale-days`, `--dry-run`).

## `sweep scan`

Read-only report. Writes nothing, not even the journal.

| Option | Default | Meaning |
|---|---|---|
| `-r, --root PATH` | config `roots` | scan root, repeatable; replaces the config roots |
| `--config PATH` | XDG config | configuration file |
| `--max-depth N` | `4` | project depth; root itself is depth 0 |
| `--stale-days N` | `30` | age threshold for the stale flag |
| `--only LIST` | all | comma-separated ecosystems (`node,maven,gradle,python,rust,go`) |
| `--older-than DUR` | none | `30d`, `12h`, `2w`, bare number = days |
| `--min-size SIZE` | none | `10MB`, `512K`, `1.5GiB`, plain bytes (binary multiples) |
| `--json` | off | print the JSON report on stdout |
| `--export-json FILE` | none | write the JSON report to a file |
| `--export-csv FILE` | none | write one CSV row per artifact |

```bash
sweep scan
sweep scan --root ~/projects --root ~/work --only node,python --older-than 30d
sweep scan --json | jq '.totals'
sweep scan --export-csv report.csv
```

## `sweep clean`

Validates and deletes (or quarantines) the artifacts selected by the filters.

| Option | Default | Meaning |
|---|---|---|
| filters | same as `scan` | |
| `--dry-run / --no-dry-run` | `--dry-run` | plan only, or delete for real |
| `-y, --yes` | off | required with `--no-dry-run` |
| `--trash` | off | move to the quarantine instead of deleting |
| `--json` | off | print the clean report as JSON |

`--no-dry-run` without `--yes` fails with exit code `1` before scanning anything.

```bash
sweep clean                                        # dry-run
sweep clean --only node --older-than 30d --no-dry-run --yes
sweep clean --only python --trash --no-dry-run --yes
sweep clean --min-size 500MB --json
```

Exit code `3` when at least one artifact was refused or failed, even if the others were
deleted.

## `sweep tui`

Interactive review of the scan report; see the [TUI guide](tui.md).

| Option | Default | Meaning |
|---|---|---|
| filters | same as `scan` | |
| `--dry-run / --no-dry-run` | config `dry_run` (`true`) | override the config for this run |
| `--trash` | off | quarantine instead of deleting |

## `sweep journal`

Prints the append-only deletion journal, oldest entry of the requested window first.

| Option | Default | Meaning |
|---|---|---|
| `-n, --limit N` | `20` | number of entries |
| `--json` | off | JSON array instead of one line per entry |

```bash
sweep journal --limit 50
sweep journal --json | jq '.[-1].trash_path'
```

## `sweep init`

Writes a commented configuration template to the XDG path.

| Option | Default | Meaning |
|---|---|---|
| `--config PATH` | XDG config | where to write the template |
| `--force` | off | overwrite an existing file |

The template ships with `roots = []`: no personal path is hard-coded.

## `--version`

```bash
sweep --version    # proj-sweep 0.1.1
```

## JSON shapes

### Scan report

```json
{
  "schema_version": 1,
  "generated_at": "2026-11-28T12:00:00+00:00",
  "roots": ["/home/me/projects"],
  "max_depth": 4,
  "stale_days": 30,
  "projects": [
    {"path": "/home/me/projects/web-app", "ecosystems": ["node"],
     "markers": ["package.json"], "artifact_count": 1, "size_bytes": 8192}
  ],
  "artifacts": [
    {"path": "/home/me/projects/web-app/node_modules", "kind": "node_modules",
     "ecosystem": "node", "project_root": "/home/me/projects/web-app",
     "size_bytes": 8192, "file_count": 12, "mtime": 1700000000.0,
     "sources_mtime": 1700000100.0, "age_days": 41.2, "stale": true,
     "rebuild_offline": true, "rebuild_note": "local cache present (~/.npm/_cacache)"}
  ],
  "totals": {"projects": 1, "artifacts": 1, "size_bytes": 8192,
             "stale_size_bytes": 8192, "stale_artifacts": 1},
  "warnings": []
}
```

`artifacts` is the canonical flat list; `projects` only carries aggregates. `mtime` and
`sources_mtime` are Unix timestamps; `schema_version` is bumped on any breaking change.

### Clean report

```json
{
  "schema_version": 1,
  "run_id": "20261128T120500Z-1f3c",
  "dry_run": true,
  "trash": false,
  "journal_path": "/home/me/.local/state/proj-sweep/journal.jsonl",
  "results": [
    {"path": "/home/me/projects/web-app/node_modules", "kind": "node_modules",
     "ecosystem": "node", "size_bytes": 8192, "file_count": 12,
     "status": "planned", "reason": null, "trash_path": null}
  ],
  "totals": {"run_id": "20261128T120500Z-1f3c", "dry_run": true, "trash": false,
             "artifacts": 1, "freed_bytes": 8192, "deleted": 0, "trashed": 0,
             "planned": 1, "refused": 0, "failed": 0}
}
```

`status` is `planned` (dry-run), `deleted`, `trashed`, `refused` or `failed`.
