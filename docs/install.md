# Install

## Requirements

- **Python 3.12 or newer** (the code uses `tomllib`, `Path.is_relative_to` and modern
  typing syntax).
- Linux or Windows. CI runs the full test suite on `ubuntu-latest` and `windows-latest`;
  macOS is untested.
- No runtime dependency outside the Python ecosystem: `typer` for the CLI, `textual` for
  the TUI. The engine itself uses only the standard library.

`proj-sweep` is **not published on PyPI yet** — every command below installs from the
Git repository.

## pipx (recommended for a CLI tool)

[pipx](https://pipx.pypa.io/) installs the command in its own virtualenv and puts `sweep`
on your `PATH`:

```bash
pipx install "git+https://github.com/mohamedazaddou/proj-sweep"
sweep --version
```

Upgrade later with `pipx upgrade proj-sweep` (or `pipx reinstall proj-sweep` after a
force-push of the default branch).

## uv

```bash
uv tool install "git+https://github.com/mohamedazaddou/proj-sweep"
sweep --version
```

## pip

Into an existing environment (virtualenv, conda env, container):

```bash
pip install "git+https://github.com/mohamedazaddou/proj-sweep"
```

Avoid installing into the system Python of a distribution: `pip` will refuse
(`externally-managed-environment`) or you will break your OS packages.

## From a clone (development)

```bash
git clone https://github.com/mohamedazaddou/proj-sweep
cd proj-sweep
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
sweep --version
```

The `dev` extra adds `pytest`, `pytest-asyncio`, `ruff` and `mypy`, which
`scripts/quality_gate.sh` needs. See [Contributing](contributing.md).

## Verify the install

```bash
sweep --version           # proj-sweep 0.1.1
sweep --help              # shows scan, clean, tui, journal, init
python -m proj_sweep --version   # same app, module entry point
```

`sweep` without arguments prints the help and exits with code `2` (usage error, the Typer
default).

## First configuration

```bash
sweep init
```

writes a commented template to `$XDG_CONFIG_HOME/proj-sweep/config.toml` (usually
`~/.config/proj-sweep/config.toml`). It ships with `roots = []` on purpose: no personal
path is hard-coded anywhere, and `sweep scan` fails with exit code `1` and an actionable
message until you declare at least one root.

```toml
roots = ["~/projects", "~/work"]
```

A missing config file is not an error — it simply means "no roots configured yet".

## Uninstall

```bash
pipx uninstall proj-sweep     # or: uv tool uninstall proj-sweep
```

Uninstalling the program does not touch your journal or quarantine directory under
`~/.local/state/proj-sweep/`; remove them by hand if you want a clean slate.
