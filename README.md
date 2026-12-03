# proj-sweep

Audit project trees and reclaim the disk space held by stale build artifacts —
`node_modules`, `target/`, `.venv`, `build/`, caches — **without ever touching sources or
Git history**.

[![CI](https://github.com/mohamedazaddou/proj-sweep/actions/workflows/ci.yml/badge.svg)](https://github.com/mohamedazaddou/proj-sweep/actions/workflows/ci.yml)
[![Docs](https://github.com/mohamedazaddou/proj-sweep/actions/workflows/docs.yml/badge.svg)](https://mohamedazaddou.github.io/proj-sweep/)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

![proj-sweep TUI: artifacts sorted by size, with filters, a project tree and a detail panel](docs/assets/tui.png)

A destructive tool should be boring: dry-run by default, an explicit perimeter, a
quarantine option, and an append-only journal. That is the whole design.

**Status:** v0.1.1, source-only — not published on PyPI yet.

## Why

Every developer machine accumulates build directories nobody uses anymore: a
`node_modules` for a branch that was merged, a `target/` from a build that failed, a
`.venv` for a Python version that is long gone. Removing them by hand is error-prone,
and a recursive delete on the wrong path is irreversible.

proj-sweep makes that cleanup a review step instead of a command:

- **Detection by marker file, never by folder name.** A `node_modules/` without a
  `package.json` next to it is not an artifact.
- **One safety gate** for every deletion: inside a declared root, not a symlink, no
  `.git` component, known artifact name.
- **Dry-run is the default**, and the TUI deletes only after a modal confirmation.
- **Nothing is silent**: an append-only JSON Lines journal records each executed action.

## Install

Python 3.12+.

```bash
pipx install "git+https://github.com/mohamedazaddou/proj-sweep"
# or: uv tool install "git+https://github.com/mohamedazaddou/proj-sweep"
# or: pip install "git+https://github.com/mohamedazaddou/proj-sweep"
sweep --version
```

Not on PyPI yet, so install from the repository. Full options in
[the install guide](https://mohamedazaddou.github.io/proj-sweep/install/).

## Quick start

```bash
sweep init                              # write ~/.config/proj-sweep/config.toml
$EDITOR ~/.config/proj-sweep/config.toml   # declare roots = ["~/projects"]
sweep scan                              # read-only report
sweep clean                             # dry-run: what would be removed
sweep clean --no-dry-run --yes          # actually delete
sweep tui                               # interactive review
```

```
$ sweep scan --root ~/projects
Scan 2026-11-28T12:00:00+00:00 · 1 root(s) · depth 4 · stale >= 30d
PROJECT                 KIND          ECO     SIZE      AGE  STALE  OFFLINE
web-app/node_modules    node_modules  node    412.3 MiB  41d  no     yes
svc/target              target        maven   1.2 GiB    73d  yes    yes
py-tool/.venv           .venv         python  89.0 MiB   12d  no     yes
TOTAL 3 artifact(s) · 1.7 GiB · stale 1.2 GiB · 3 project(s)
```

## Detection: markers, not folder names

A directory is a project only if it carries a marker file. Artifacts are looked up in the
project root only (nested packages are found as their own projects, up to `max_depth`).

| Marker | Artifacts |
|---|---|
| `package.json` | `node_modules/`, `.next/`, `.nuxt/`, `dist/`, `build/`, `coverage/`, `.turbo/`, `.vite/`, `.parcel-cache/` |
| `pom.xml` | `target/` |
| `build.gradle`, `build.gradle.kts` | `build/`, `.gradle/` |
| `pyproject.toml`, `requirements.txt` | `.venv/`, `__pycache__/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `.tox/` |
| `Cargo.toml` | `target/` |
| `go.mod` | local binaries in the project root (ELF/PE/Mach-O magic bytes, executable bit) |

### Stale score

An artifact is stale when it is older than `stale_days` (default 30) **and** the project
sources have not changed since the artifact was built (`sources_mtime <= artifact_mtime`).
An actively edited project keeps a non-stale `node_modules` even if it is old.

### Offline rebuild hint

`sweep scan` reports whether an artifact can be reinstalled offline by probing the local
package cache (`~/.npm/_cacache`, `~/.m2/repository`, `~/.gradle/caches/modules-2`,
`~/.cache/pip`, `~/.cargo/registry`, `~/go/pkg/mod`). The probe is read-only and is a
hint, never a gate: an incomplete cache still allows a deletion.

## Safety model

Every deletion goes through one gate (`proj_sweep.safety.validate_target`), which refuses
unless **all** of these hold:

1. the target exists and is **not a symlink** itself;
2. its resolved path is **strictly inside a declared root** (no `..`, no symlinked parent
   escaping the root);
3. no path component is `.git`;
4. its name is a **known artifact name** (or the artifact is a Go binary).

On top of that:

- **Dry-run is the default.** `clean --no-dry-run` without `--yes` exits before touching
  anything. The TUI deletes only after a modal confirmation that shows the total.
- **`--trash`** quarantines artifacts under `$XDG_STATE_HOME/proj-sweep/trash/<run_id>/`,
  preserving the path relative to the root, so restoring is a `mv` back.
- **Append-only journal** in JSON Lines at `$XDG_STATE_HOME/proj-sweep/journal.jsonl`,
  one line per executed action (path, size, run id, status, error). Dry-runs write
  nothing at all.
- **Refusals never abort a run**: each artifact is validated independently, refusals are
  reported, and the exit code is `3`.

## CLI

```
sweep scan  [--root PATH]... [--json] [--export-json FILE] [--export-csv FILE]
            [--max-depth N] [--stale-days N] [--only LIST] [--older-than DUR] [--min-size S]
sweep clean [same filters] [--dry-run/--no-dry-run] [--yes] [--trash] [--json]
sweep tui   [same filters] [--dry-run/--no-dry-run] [--trash]
sweep journal [--limit N] [--json]
sweep init  [--force]
```

- `--only node,maven` filters by ecosystem; `--older-than 30d` (also `12h`, `2w`) filters
  on artifact age; `--min-size 10MB` filters on size.
- `--json` prints only JSON on stdout; diagnostics go to stderr.
- Exit codes: `0` success (including "nothing matched"), `1` runtime/configuration error,
  `2` usage error, `3` at least one artifact was refused or failed to delete.

Examples:

```bash
sweep scan --json | jq '.totals'
sweep clean --only node --older-than 30d --no-dry-run --yes
sweep clean --only python --trash --no-dry-run --yes   # quarantine, restore manually
sweep scan --export-csv report.csv
```

## TUI

`sweep tui` opens a read-only browser; nothing is removed without confirmation.

| Key | Action |
|---|---|
| `↑`/`↓` | move in the table |
| `space` | toggle selection |
| `a` / `n` | select all visible / clear selection |
| `s` | cycle sort column (size → age → project → kind → ecosystem) |
| `r` | rescan |
| `d` | confirm deletion of the selection |
| `q` | quit |

`sweep tui --trash` quarantines instead of deleting; the active mode (DRY-RUN / TRASH /
DELETE) is always shown in the status bar.

The left panel is the project → artifact tree; selecting a leaf focuses it in the table.
The filter bar accepts an ecosystem, a minimum size (`10MB`) and a minimum age in days.
The detail panel shows path, size, file count, build time, source mtime, stale flag and the
offline-rebuild hint.

## Configuration

`$XDG_CONFIG_HOME/proj-sweep/config.toml` (or `--config`, or `PROJ_SWEEP_CONFIG`):

```toml
roots = ["~/projects", "~/work"]
max_depth = 4          # root itself is depth 0
stale_days = 30
dry_run = true         # default for the TUI
# journal = "~/.local/state/proj-sweep/journal.jsonl"
# trash_dir = "~/.local/state/proj-sweep/trash"
```

No path is hard-coded: `roots = []` in the shipped template, and `sweep scan` fails with
exit 1 until roots are configured.

## JSON report

```json
{
  "schema_version": 1,
  "generated_at": "2026-11-28T12:00:00+00:00",
  "roots": ["/home/me/projects"],
  "max_depth": 4,
  "stale_days": 30,
  "projects": [{"path": "...", "ecosystems": ["node"], "markers": ["package.json"],
                "artifact_count": 2, "size_bytes": 8192}],
  "artifacts": [{"path": ".../node_modules", "kind": "node_modules", "ecosystem": "node",
                 "project_root": "...", "size_bytes": 8192, "file_count": 12,
                 "mtime": 1700000000.0, "sources_mtime": 1700000100.0, "age_days": 41.2,
                 "stale": true, "rebuild_offline": true,
                 "rebuild_note": "local cache present (~/.npm/_cacache)"}],
  "totals": {"projects": 1, "artifacts": 1, "size_bytes": 8192,
             "stale_size_bytes": 8192, "stale_artifacts": 1},
  "warnings": []
}
```

## Limits (v1)

- Sizes are **apparent sizes** (`st_size` summed with `os.scandir`), not allocated blocks,
  and hardlinks are counted once per path. Expect small differences with `du`.
- Artifacts are only detected **directly in a project root**; a nested workspace must be
  its own project (it is, if it has its own marker file).
- Global caches (`~/.npm`, `~/.m2`, `~/.cache/pip`, `~/go/pkg/mod`) are **out of scope**:
  the tool never deletes outside a declared root, and those live outside projects.
- Restoring a quarantined artifact is manual (`journal` gives the trash path).
- Tested on Linux and Windows (CI runs both); macOS is untested.

## Documentation

Full documentation: <https://mohamedazaddou.github.io/proj-sweep/> — install, quick start,
TUI guide, safety model, CLI and configuration reference, exit codes, limits.
Technical decisions (data model, journal format, safety invariants, exit codes) are
recorded in [`docs/decisions.md`](docs/decisions.md).

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
scripts/quality_gate.sh .        # ruff check, ruff format --check, mypy, pytest
```

## License

MIT
