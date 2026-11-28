# proj-sweep

Audit project trees and reclaim the disk space held by stale build artifacts —
`node_modules`, `target/`, `.venv`, `build/`, caches — **without ever touching sources or
Git history**.

![proj-sweep TUI: artifacts sorted by size, with filters, a project tree and a detail panel](assets/tui.png)

A destructive tool should be boring: dry-run by default, an explicit perimeter, a
quarantine option, and an append-only journal. That is the whole design.

## Why another cleanup tool

Every developer machine accumulates build directories nobody uses anymore: a
`node_modules` left over from a branch that was merged months ago, a `target/` from a
build that failed, a `.venv` for a Python version that is gone. Removing them by hand is
error-prone, and one recursive delete on the wrong path is irreversible.

The usual shortcuts are exactly what break repositories:

| Shortcut | What goes wrong |
|---|---|
| `find . -name node_modules -exec rm -rf {} +` | follows symlinks, walks into `.git`, has no perimeter |
| delete everything called `build/` | `build/` is also a source directory in many projects |
| delete every `.venv` | takes the interpreter of a project you are running right now |
| one flag away from `rm -rf $PWD` | no confirmation, no plan, no record |

proj-sweep turns this into a review step:

<div class="grid cards" markdown>

-   **Marker-based detection**

    ---

    A directory is a project only if it carries a marker file (`package.json`,
    `pom.xml`, `Cargo.toml`, ...). A `node_modules/` without a `package.json` next to it
    is not an artifact.

-   **One safety gate**

    ---

    Every deletion passes `validate_target`: inside a declared root, not a symlink, no
    `.git` component, known artifact name. See the [safety model](safety.md).

-   **Dry-run by default**

    ---

    `sweep clean` only plans. Deleting requires `--no-dry-run --yes`, and the TUI asks
    for a modal confirmation showing the total.

-   **Nothing is silent**

    ---

    An append-only JSON Lines [journal](safety.md#the-journal) records every executed
    action; dry-runs write nothing at all.

</div>

## At a glance

```bash
$ sweep scan --root ~/projects
Scan 2026-11-28T12:00:00+00:00 · 1 root(s) · depth 4 · stale >= 30d
PROJECT              KIND          ECO     SIZE      AGE  STALE  OFFLINE
svc                  target        maven   1.2 GiB    73d  yes    no
rs-app               target        rust    620.0 MiB  55d  yes    no
web-app              node_modules  node    412.0 MiB  41d  no     yes
api                  dist          node    240.0 MiB  64d  yes    yes
py-tool              .venv         python  89.0 MiB   12d  no     yes
go-tool              go-binary     go      14.0 MiB   44d  yes    yes
api                  coverage      node    8.0 MiB    64d  yes    yes
TOTAL 7 artifact(s) · 2.5 GiB · stale 2.0 GiB · 6 project(s)
```

- `AGE` is the age of the artifact's newest file.
- `STALE` combines age with "the sources did not change since the build".
- `OFFLINE` is a read-only hint: is the package cache present to reinstall without network?

## Status

v0.1.0, source-only. It is **not published on PyPI yet**: install from the Git
repository (see [Install](install.md)).

Only Linux is tested (CI is Linux-only); the code is portable but Windows and macOS are
unverified. Known limits are listed on the [limits page](limits.md).

## Where to go next

| If you want to | Read |
|---|---|
| install it | [Install](install.md) |
| run a first scan and a first clean | [Quickstart](quickstart.md) |
| learn the keyboard workflow | [TUI guide](tui.md) |
| check what it refuses to delete | [Safety model](safety.md) |
| see supported ecosystems | [Ecosystems](ecosystems.md) |
| script it or read the JSON output | [CLI reference](cli.md) |
| configure roots, depth, journal | [Configuration](configuration.md) |
| handle exit codes in cron | [Exit codes](exit-codes.md) |
| know what v1 does not do | [Limits](limits.md) |
