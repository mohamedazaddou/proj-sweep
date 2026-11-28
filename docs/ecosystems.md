# Supported ecosystems

A directory is a **project** only if it contains at least one marker file. Artifacts are
looked up directly in the project root (v1): a nested workspace is found as its own
project when it has its own marker, up to `max_depth`.

| Ecosystem | Marker files | Artifacts detected |
|---|---|---|
| Node | `package.json` | `node_modules/`, `.next/`, `.nuxt/`, `dist/`, `build/`, `coverage/`, `.turbo/`, `.vite/`, `.parcel-cache/` |
| Maven | `pom.xml` | `target/` |
| Gradle | `build.gradle`, `build.gradle.kts` | `build/`, `.gradle/` |
| Python | `pyproject.toml`, `requirements.txt` | `.venv/`, `__pycache__/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `.tox/` |
| Rust | `Cargo.toml` | `target/` |
| Go | `go.mod` | local binaries in the project root (ELF / PE / Mach-O, executable) |

## Marker-based, not name-based

Name heuristics are what break repositories:

- a `node_modules/` in a folder without `package.json` is **not** an artifact — it may be a
  vendored copy, a submodule, or a directory that happens to share the name;
- `build/` means different things in Node, Gradle and hand-written Makefiles; the marker
  decides which rule applies;
- a `dist/` produced by hand is not deleted unless a `package.json` sits next to it.

When two ecosystems declare the same artifact name, the first rule wins the attribution
(Node before Gradle for `build`, Maven before Rust for `target`). The attribution only
affects the `ecosystem` label; the artifact name and the safety gate are identical.

## Project depth

`max_depth` counts directory levels below each root; the root itself is depth 0. Default
is 4. Discovery prunes known artifact names (they are the payload — walking them is the
expensive part), VCS metadata (`.git`, `.hg`, `.svn`), all dot-directories, `venv/` and
`vendor/`. Symlinked directories are never followed.

A monorepo package at `apps/web/package.json` is found at depth 2 and is its own project,
with its own `node_modules`. There is no `--follow` into symlinked workspaces in v1.

## Stale score

An artifact is stale when **both** hold:

- `age_days >= stale_days` (default 30), where age is measured on the newest file inside
  the artifact;
- `sources_mtime <= artifact_mtime` — the project sources have not changed since the
  artifact was written.

A project you edited yesterday keeps a non-stale `node_modules` even if the directory is
two months old. `stale` is a hint for sorting and reporting; it never widens the perimeter.

## Go local binaries

Go builds binaries into the project root, so there is no artifact directory to match.
A file is treated as a `go-binary` artifact only if it is:

1. a regular file directly in the project root,
2. executable, and
3. starting with a known executable magic (`\x7fELF`, `MZ`, Mach-O).

Magic bytes are read, never the file name: a shell script named like the module is never
selected. A `go-binary` is a single file; the safety gate accepts it as the one non-directory
kind.

## Offline rebuild hint

For each artifact, proj-sweep probes the ecosystem's local package cache, read-only:

| Ecosystem | Cache probed |
|---|---|
| Node | `~/.npm/_cacache` |
| Maven | `~/.m2/repository` |
| Gradle | `~/.gradle/caches/modules-2` |
| Python | `~/.cache/pip` |
| Rust | `~/.cargo/registry` |
| Go | `~/go/pkg/mod` |

A cache counts as present only if it exists and is non-empty. The hint answers "could I
reinstall this without network?", not "will the reinstall succeed": an incomplete cache is
still reported as present. It is never a gate — an artifact reported `OFFLINE no` can be
deleted just the same.

## Artifact sizes

Sizes are apparent sizes: `st_size` summed by walking with `os.scandir`, symlinks not
followed, hardlinks counted once per path. `du` reports allocated blocks and may
deduplicate hardlinks, so expect small differences. See [Limits](limits.md).
