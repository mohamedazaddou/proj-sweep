# Configuration

## File location

| Order | Source |
|---|---|
| 1 | `--config PATH` on any command |
| 2 | `PROJ_SWEEP_CONFIG` environment variable |
| 3 | `$XDG_CONFIG_HOME/proj-sweep/config.toml` |
| 4 | `~/.config/proj-sweep/config.toml` (when `XDG_CONFIG_HOME` is unset) |

A missing file is not an error: you get the defaults below, with **no roots**, so
`sweep scan` fails with exit code `1` until you declare one.

`sweep init` writes a commented template to the same path and refuses to overwrite an
existing file unless `--force` is passed.

## Keys

| Key | Type | Default | Meaning |
|---|---|---|---|
| `roots` | list of strings | `[]` | the only directories the tool will ever delete inside. `~` is expanded |
| `max_depth` | positive integer | `4` | project discovery depth; the root itself is depth 0 |
| `stale_days` | positive integer | `30` | age threshold used for the `stale` flag |
| `dry_run` | boolean | `true` | default mode of `sweep tui` |
| `journal` | string (path) | `$XDG_STATE_HOME/proj-sweep/journal.jsonl` | append-only deletion journal |
| `trash_dir` | string (path) | `$XDG_STATE_HOME/proj-sweep/trash` | quarantine directory for `--trash` |

Unknown keys are ignored, which keeps a config forward-compatible across versions. Invalid
types or values fail loudly with exit code `1` and a message naming the key
(`roots must be a list of strings`, `max_depth must be a positive integer`, …).

## Full example

```toml
# Directories this tool is allowed to delete inside. Nothing else.
roots = ["~/projects", "~/work", "~/src/clients"]

# How deep to look for project markers (root = depth 0).
max_depth = 4

# An artifact older than this, with sources unchanged since, is "stale".
stale_days = 30

# Default mode of `sweep tui`. The CLI `clean` command always defaults to dry-run.
dry_run = true

# Where executed deletions are recorded (JSON Lines, append-only).
journal = "~/.local/state/proj-sweep/journal.jsonl"

# Where `--trash` moves artifacts, one subdirectory per run id.
trash_dir = "~/.local/state/proj-sweep/trash"
```

## Precedence

- `--root` on the command line **replaces** `roots` entirely (it does not append).
- `--max-depth` and `--stale-days` override the config values for that invocation.
- `--dry-run/--no-dry-run` on `sweep tui` overrides `dry_run` for that run.
- `sweep clean` ignores `dry_run` from the config on purpose: the CLI is dry-run by
  default and needs `--no-dry-run --yes` to delete. Only the TUI reads the key.

## XDG paths in practice

| Purpose | Path |
|---|---|
| configuration | `~/.config/proj-sweep/config.toml` |
| journal | `~/.local/state/proj-sweep/journal.jsonl` |
| quarantine | `~/.local/state/proj-sweep/trash/<run_id>/` |

Both state paths honour `XDG_STATE_HOME`; if it is unset, `~/.local/state` is used. The
tool never creates the configuration directory implicitly — `sweep init` does.

## No hard-coded personal path

The shipped template has `roots = []` and the scanner refuses to run without a root:

```bash
$ sweep scan
error: no scan root: pass --root PATH or set roots in the config (see `sweep init`)
$ echo $?
1
```

That is deliberate: a tool that deletes recursively must not guess where your projects
are.
