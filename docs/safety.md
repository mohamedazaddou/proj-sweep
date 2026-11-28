# Safety model

A deletion cannot be undone, so the interesting part of proj-sweep is not the scan: it is
everything that happens before `rmtree`.

## One gate for every deletion

Deleting through the CLI (`sweep clean`) and through the TUI both call the same function,
`proj_sweep.safety.validate_target(target, roots, kind)`. There is no second code path, no
`--force` that bypasses it, and no way to hand it an arbitrary path.

`validate_target` refuses, in this order:

| Check | Refusal reason |
|---|---|
| the target exists | `target does not exist: …` |
| it is not a symlink itself (`lstat`) | `target is a symlink, refusing to follow it: …` |
| it resolves strictly **inside** a declared root | `target resolves outside the declared roots: …` |
| it is not the root itself | `target is a declared root itself: …` |
| no path component between root and target is `.git` | `target is inside a .git directory: …` |
| its name is a known artifact directory (or the kind is `go-binary`) | `target name '…' is not a known artifact directory` |

The order matters: existence first (a vanished path is not an error to escalate), then the
symlink check, then resolution.

## Why each rule exists

**Symlinks are never followed.** A `node_modules` symlinked to a shared cache, or a project
root symlinked somewhere else, would make a recursive delete escape the perimeter.
Measuring never follows symlinks either (`follow_symlinks=False`), so sizes and the gate
agree on what the artifact is.

**Resolution, not string prefix.** The check uses `Path.resolve(strict=True)` and
`is_relative_to`, so `../` components and symlinked *parents* are caught: a path that
looks like `/root/app/node_modules` but resolves to `/elsewhere/node_modules` is refused.

**`.git` is never a target.** Neither the directory itself nor anything below it: a
component check on the resolved relative path, not only on the last segment. Deleting
build output must never touch history.

**The allowlist is closed.** The gate compares the *name* against the artifact names known
from the rules (`node_modules`, `target`, `.venv`, `__pycache__`, …). A directory called
`build` in a project that does not declare itself a Gradle/Node project is not on the
allowlist. The `go-binary` kind is the only non-directory exception, and it is re-checked
by magic bytes at detection time.

**`clean` only accepts artifacts from a scan.** It does not take a path on the command
line. You cannot ask it to delete something the scanner did not classify as an artifact of
a detected project.

## Dry-run is the default

- `sweep clean` plans and prints. It writes nothing: no journal line, no trash directory,
  no `utime` change. A test asserts the tree is byte-for-byte and mtime-identical after a
  dry-run.
- `sweep clean --no-dry-run` without `--yes` exits with code `1`, before scanning, with
  `refusing to delete without --yes (use --dry-run to plan)`.
- The TUI is read-only until you press `d`, and `d` opens a modal that names the count and
  the total size; only the `Confirm` button starts the worker. `Escape` cancels.
- The active mode is always visible: the status bar shows `DRY-RUN`, `TRASH` or `DELETE`.

## Quarantine instead of deletion

`sweep clean --trash` moves each validated artifact to
`$XDG_STATE_HOME/proj-sweep/trash/<run_id>/<path relative to its root>` with
`shutil.move` (which handles cross-filesystem moves). Because the relative structure is
preserved, restoring is:

```bash
mv ~/.local/state/proj-sweep/trash/20261128T120500Z-1f3c/projects/web-app/node_modules \
   ~/projects/web-app/node_modules
```

Restore is manual in v1 — the journal gives you `trash_path` and `run_id`.

## The journal

`$XDG_STATE_HOME/proj-sweep/journal.jsonl`, one JSON object per executed action:

```json
{"schema": 1, "ts": "2026-11-28T12:00:00+00:00", "run_id": "20261128T120000Z-3f9a",
 "mode": "delete", "status": "deleted", "path": "/abs/root/app/node_modules",
 "root": "/abs/root", "kind": "node_modules", "ecosystem": "node",
 "size_bytes": 8192, "file_count": 12, "trash_path": null, "error": null}
```

- Append-only: the tool never rewrites, rotates or truncates it. Truncated lines are
  ignorable, never fatal.
- Fields: `path`, `size_bytes`, `run_id`, `status`, `error` — plus `trash_path` in trash
  mode.
- `sweep journal --limit N` and `sweep journal --json` read it back; nothing else does.

## Refusals do not abort a run

Each artifact is validated independently. A refused artifact is reported, the others are
still processed, and the process exits with code `3` so a script can tell "something was
refused" from "everything succeeded". In the TUI, the final status line shows
`N refused/failed`.

## What this model does not protect against

- **A wrong root.** If you declare `roots = ["~/"]` and a directory called `build` sits at
  the top of a project you care about, it is a legitimate candidate. The perimeter is your
  responsibility; the gate only guarantees that it stays inside.
- **Artifact detection on a project without markers.** A `node_modules` without
  `package.json` is not detected — that is a false negative by design, not a risk.
- **Concurrent writers.** If a build starts while a delete runs, the artifact may be
  recreated or partially removed; take a dry-run snapshot first if that matters.
- **A malicious `PATH`/`PYTHONPATH`.** Like any tool, proj-sweep trusts the interpreter
  that runs it.

The full set of invariants, with their rationale, is recorded in
[Design decisions](decisions.md#d4-safety-invariants).
