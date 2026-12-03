# Technical decisions — proj-sweep v1

Decisions taken before implementation. Each one is binding for v1; changing one requires
updating this file and the tests that encode it.

## D1 — Package layout

`src/proj_sweep/` (src layout, single package), console script `sweep`
(`proj_sweep.cli:app`), `python -m proj_sweep` as an alias. Modules are split by
responsibility, not by layer:

| Module | Responsibility |
|---|---|
| `rules.py` | static knowledge: project markers → artifact names, per ecosystem |
| `scanner.py` | discovery + measurement + stale scoring (read-only) |
| `safety.py` | path validation, the only gate before a destructive syscall |
| `fsops.py` | deletion mechanics: long paths, read-only flags, bounded retry on locks |
| `cleaner.py` | dry-run, deletion, quarantine, append-only journal |
| `rebuild.py` | read-only "can this be reinstalled offline?" probe |
| `config.py` | TOML config, XDG paths, duration/size parsing |
| `export.py` | JSON / CSV report writers |
| `tui.py` | Textual app, read-only until an explicit confirmation |

The engine (`scanner`, `safety`, `cleaner`) has no Textual/Typer import: it is usable
from a script and testable without a terminal.

## D2 — Scan data model

`ScanReport` is the single serialisable object produced by the engine:

```json
{
  "schema_version": 1,
  "generated_at": "2026-11-28T12:00:00+00:00",
  "roots": ["/abs/root"],
  "max_depth": 4,
  "stale_days": 30,
  "projects": [
    {"path": "/abs/root/app", "ecosystems": ["node"], "markers": ["package.json"],
     "artifact_count": 2, "size_bytes": 8192}
  ],
  "artifacts": [
    {"path": "/abs/root/app/node_modules", "kind": "node_modules", "ecosystem": "node",
     "project_root": "/abs/root/app", "size_bytes": 8192, "file_count": 12,
     "mtime": 1700000000.0, "sources_mtime": 1700000100.0, "age_days": 41.2,
     "stale": true, "rebuild_offline": true,
     "rebuild_note": "npm cache present (~/.npm/_cacache)"}
  ],
  "warnings": []
}
```

- **Artifacts are flat** at the top level (the canonical list); `projects[]` only carries
  aggregates. This avoids duplicating every artifact in the JSON and makes CSV export and
  `jq` pipelines trivial.
- **Sizes are apparent sizes** (`st_size`, summed by walking with `os.scandir`). No
  hardlink de-duplication and no block allocation: v1 promises "space the files
  represent", which is what the tests assert. Documented limit vs `du`.
- Symlinks are never followed while measuring (`follow_symlinks=False`); a symlink inside
  an artifact contributes its `lstat` size only.
- `schema_version` is bumped on any breaking change of these fields.

## D3 — Journal format

Append-only **JSON Lines** file at `$XDG_STATE_HOME/proj-sweep/journal.jsonl`
(default `~/.local/state/proj-sweep/journal.jsonl`), one line per *executed* action:

```json
{"schema": 1, "ts": "2026-11-28T12:00:00+00:00", "run_id": "20261128T120000Z-3f9a",
 "mode": "delete", "status": "deleted", "path": "/abs/root/app/node_modules",
 "root": "/abs/root", "kind": "node_modules", "ecosystem": "node",
 "size_bytes": 8192, "file_count": 12, "trash_path": null, "error": null}
```

- `run_id` groups the lines of one `clean` invocation; it also names the quarantine
  directory for `--trash`.
- JSONL because it is append-only, line-atomic, and readable with `tail`/`jq` without a
  parser dependency. A truncated last line is ignorable, never fatal.
- **Dry-runs write nothing** — not to the journal, not to disk. A dry-run must be
  indistinguishable from no run at all (asserted by test).
- The journal is never rewritten, rotated or truncated by the tool.

## D4 — Safety invariants

Every deletion goes through `safety.validate_target(target, roots, kind)` which refuses
(typed `UnsafePathError`) unless **all** hold:

1. the target exists and is **not a symlink** itself (`lstat`);
2. `target.resolve(strict=True)` is strictly inside one of the **declared roots**
   (`is_relative_to`, never equal to the root);
3. no path component between root and target is `.git` (and the target is not `.git`);
4. the target's name is in the **allowlist of artifact names** (`node_modules`,
   `target`, `.venv`, …) or the artifact kind is `go-binary`, itself re-checked by magic
   bytes at detection time.

Consequences: a path that escapes through `..` or a symlinked parent resolves outside the
root and is refused; `.git` can never be a target; a directory that merely *looks* like an
artifact but was not detected by a project marker cannot be deleted, because `clean` only
accepts artifacts from a scan.

`--dry-run` is the default everywhere. `clean --no-dry-run` without `--yes` exits non-zero
before touching anything: there is no path from "typed the command" to "files deleted"
that skips an explicit `--yes` or the TUI confirmation.

## D5 — Stale definition

An artifact is **stale** when both hold:

- `age_days = (now - artifact.mtime) / 86400 >= stale_days` (default 30);
- `sources_mtime <= artifact.mtime`: the project sources have not changed since the
  artifact was last written, i.e. the build result is not newer than the code.

`artifact.mtime` is the newest mtime found inside the artifact; `sources_mtime` is the
newest mtime of any file/dir in the project root, excluding artifact directories, `.git`
and other pruned directories. An actively edited project therefore keeps a non-stale
`node_modules` even if it is old.

Stale is a *hint* used for default sorting and the `stale` flag. It never widens the
perimeter: `clean --older-than` filters on age, `--only` on ecosystem, and both still go
through `validate_target`.

## D6 — Project detection

Detection is marker-based, never name-based: a directory is a project iff it contains at
least one marker file (`package.json`, `pom.xml`, `build.gradle[.kts]`, `pyproject.toml`,
`requirements.txt`, `Cargo.toml`, `go.mod`). Artifacts are looked up **directly in the
project root** (v1), never deeper: monorepo packages are found as their own projects
because discovery keeps descending until `max_depth`.

Discovery prunes: every known artifact directory name, `.git`/`.hg`/`.svn`, `venv`,
`vendor`, and all dot-directories. It never follows symlinked directories. `max_depth`
counts levels below each root, root itself being depth 0.

## D7 — Go local binaries

`go.mod` declares a Go project; Go builds binaries *in the project root*. A file is
treated as a `go-binary` artifact iff it is a regular file directly in the project root,
executable, and starts with a known executable magic (`\x7fELF`, `MZ`, Mach-O). Magic
bytes are read, not the file name, so a shell script named like the module is never
selected. `go-binary` is a single file, not a directory.

## D8 — Rebuild cost

`rebuild_offline` answers "can this artifact be reinstalled without network?" by probing
the ecosystem's local cache, read-only: `~/.npm/_cacache` (node), `~/.m2/repository`
(maven), `~/.gradle/caches/modules-2` (gradle), `~/.cache/pip` (python),
`~/.cargo/registry` (rust), `~/go/pkg/mod` (go). A cache counts as present only if it
exists and is non-empty. The note names the cache path or states that a network fetch is
required. Probing is a hint, not a guarantee: a cache can be incomplete, which is why it
never gates a deletion.

## D9 — CLI contract

```
sweep scan  [--root PATH]... [--json] [--export-json F] [--export-csv F]
            [--max-depth N] [--stale-days N] [--only LIST] [--older-than DUR] [--min-size S]
sweep clean [same filters] [--dry-run/--no-dry-run] [--yes] [--trash] [--json]
sweep tui   [same filters] [--dry-run/--no-dry-run] [--trash]
sweep journal [--limit N]
sweep init  [--force]
```

Exit codes (stable, for cron): `0` success (including "nothing matched"), `1` runtime or
configuration error, `2` usage error (Typer), `3` at least one artifact was refused by the
safety gate or failed to delete. `--json` writes **only** JSON on stdout; diagnostics go
to stderr.

Durations: `30d`, `12h`, `2w` (days default when no unit). Sizes: `10MB`, `512K`, plain
bytes (binary multiples).

## D10 — Quarantine

`--trash` moves artifacts to `$XDG_STATE_HOME/proj-sweep/trash/<run_id>/<path relative to
root>` with `shutil.move` (works across filesystems), keeping the relative structure so a
manual restore is a `mv` back. Restore is manual in v1: the journal line carries
`trash_path`. `--trash` is the recommended mode for "doubtful" runs; the TUI exposes it
with `sweep tui --trash`, and the active mode (DRY-RUN / TRASH / DELETE) is always visible
in the status bar.

## D11 — Configuration

`$XDG_CONFIG_HOME/proj-sweep/config.toml` (default `~/.config/proj-sweep/config.toml`),
overridable with `PROJ_SWEEP_CONFIG`. `--root` on the command line replaces the configured
roots. **No personal path is hard-coded anywhere**: the shipped template has `roots = []`
and `sweep scan` fails with exit 1 and an actionable message when no root is configured.
