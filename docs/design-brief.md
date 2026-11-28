# Design brief

The brief the project was built from, translated from the original working document.
It is kept for context: what was in scope for v1, what was not, and how "done" was
defined. The implementation choices that followed are recorded in
[Design decisions](decisions.md).

## Objective

A TUI tool that audits one or more project directories and removes build artifacts that
have become useless (`node_modules`, `target/`, `.venv`, `build/` …), to reclaim disk space
without ever touching sources or Git history.

## Scope of v1

- Configurable scan roots (`~/.config/proj-sweep/config.toml`), default depth 4.
- Detection by **project marker**, not by folder name:
    - Node: `package.json` → `node_modules/`, `.next/`, `.nuxt/`, `dist/`, `build/`,
      `coverage/`, `.turbo/`, `.vite/`, `.parcel-cache/`
    - Maven: `pom.xml` → `target/` · Gradle: `build.gradle(.kts)` → `build/`, `.gradle/`
      (project only, not `~/.gradle`)
    - Python: `pyproject.toml` / `requirements.txt` → `.venv/`, `__pycache__/`,
      `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `.tox/`
    - Rust: `Cargo.toml` → `target/` · Go: `go.mod` → local binaries only
- Measurement: recursive size (walking with `os.scandir`, no shell), artifact modification
  time, source modification time → **stale** score (e.g. artifact older than 30 days and
  sources untouched since).
- TUI: table sortable by reclaimable space, project → artifact tree, multiple selection,
  filters (type, age, minimum size), detail panel (path, size, mtime, rebuild cost),
  confirmation with the total, progress, final summary.
- Safety: deletion limited to the declared roots; refuse a resolved path outside the root
  or a symlinked artifact; `.git/` and source files out of reach; `--dry-run` by default;
  `--trash` (quarantine) for doubtful cases; append-only deletion journal.
- Non-interactive mirror CLI: `sweep scan --json`,
  `sweep clean --only node --older-than 30d --yes` (cron/script, stable exit codes).
- Rebuild cost displayed: "reinstallable offline: yes/no" depending on the cache presence
  (`~/.npm/_cacache`, `~/.m2/repository`).
- JSON/CSV export of the report plus the total freed.

## Out of scope

Global caches (`~/.npm`, `~/.m2`, `~/.cache/pip`, `~/go/pkg/mod`) — v2. Hardlink
de-duplication, deleting whole repositories, a web interface, tested Windows/macOS support
(portable code, Linux-only CI).

## Stack

Python 3.12, `textual` (TUI), `typer` (CLI), `tomllib`, `os.scandir`. Tests: `pytest` plus
`textual.pilot`. No dependency on `du`/`find`.

## Milestones

1. Scan engine (detection + measurement + model), `scan --json`, tests on a fixture tree.
2. Read-only TUI: list, sort, filters, detail.
3. Safe deletion: confirmation, quarantine, journal, summary.
4. Rebuild cost estimate, export, README with the guardrails.

## Definition of done

- On a fixture of three projects (Node, Maven, Python) with known sizes, `scan --json`
  returns exactly the expected sizes.
- A test proves the refusal of a path outside the root, of an outgoing symlink, and of
  `.git/`.
- `clean --dry-run` changes nothing (tree and mtimes identical before and after).
- Piloted TUI test: selection + confirmation deletes only the checked artifacts.
- The total announced by the tool equals the measurement redone after cleanup (delta
  ≤ 1%).

## Evidence expected

The same reflex as `toolgate` applied to an everyday destructive tool: dry-run by default,
explicit perimeter, quarantine, journal. A five-minute live demo: "40 GB reclaimed, zero
broken repositories".
