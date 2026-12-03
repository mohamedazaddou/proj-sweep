# Limits (v1)

What proj-sweep deliberately does not do, and where its numbers differ from `du`.

## Sizes are apparent sizes

`size_bytes` sums `st_size` for every file under the artifact, walking with `os.scandir`
and never following symlinks. It is **not** the space allocated on disk:

- sparse files count their logical size, not their blocks;
- filesystem block rounding is ignored;
- hardlinks are counted once per path — deleting both paths frees the space once.

Expect small differences with `du` and larger differences with `du --apparent-size` on
filesystems with compression or reflinks. The tool reports "the size the files represent",
which is what a cleanup decision needs.

## Artifacts are detected in the project root only

v1 looks for artifacts directly inside a directory that carries a marker file. A nested
workspace is found as its own project only if it has its own marker:

```
repo/package.json                 -> project, its node_modules is an artifact
repo/apps/web/package.json        -> project at depth 2, its node_modules is an artifact
repo/vendor/lib/node_modules      -> not an artifact (no marker next to it)
```

Consequence: a `node_modules` that lives below a project root without its own
`package.json` is invisible. That is a false negative by design.

## Global caches are out of scope

`~/.npm`, `~/.m2/repository`, `~/.gradle/caches`, `~/.cache/pip`, `~/.cargo/registry` and
`~/go/pkg/mod` live **outside** any project root, and the safety gate refuses to delete
outside a declared root. They are read-only in proj-sweep: only used to answer the
offline-rebuild hint. Global cache cleanup is on the v2 list, behind its own perimeter
rules.

## Restore is manual

`--trash` preserves the relative structure under
`~/.local/state/proj-sweep/trash/<run_id>/`, so restoring an artifact is a `mv` back to its
project. There is no `sweep restore` command in v1.

## No hardlink de-duplication, no inode accounting

Two hardlinked files count twice (once per path). Counting inodes would be closer to real
disk usage but makes per-project attribution ambiguous — a design choice recorded in
[Design decisions](decisions.md#d2-scan-data-model).

## Windows and Linux, both tested

CI runs the suite on `ubuntu-latest` and `windows-latest`. Deletion on Windows is not a
plain `shutil.rmtree`: a file carrying the read-only attribute is made writable before the
unlink is retried, paths longer than `MAX_PATH` (260 characters) are passed in the `\\?\`
extended form, and a handle held by an antivirus or an indexer is retried a few times. A
file that still cannot be removed is reported as `failed` with the Win32 error and its
path, in the TUI and in `clean --json`. macOS is untested.

## `go-binary` is a POSIX detection

A Go binary is recognised by its magic bytes *and* an executable bit. Windows has no such
bit, so the `go-binary` kind is never detected there: a false negative, never a false
positive (an `.exe` is not deleted unless it sits under a known artifact directory).

## No built-in scheduler

There is no daemon, no timer, no `--watch`. Use cron, systemd timers or CI with the stable
[exit codes](exit-codes.md).

## Permanent deletion is permanent

`--no-dry-run --yes` without `--trash` calls `shutil.rmtree` on a validated path. The
safety gate guarantees the path is an artifact inside a declared root; it does not
guarantee you wanted to delete it. When in doubt, use `--trash`, or review in the
[TUI](tui.md) where the confirmation shows the exact total.

## Not on PyPI yet

v0.1.1 is source-only: install from the Git repository. There is no release artifact, no
signed build, and no version pinning story beyond a commit SHA.
