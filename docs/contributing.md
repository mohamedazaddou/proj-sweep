# Contributing

## Set up

```bash
git clone https://github.com/mohamedazaddou/proj-sweep
cd proj-sweep
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

Python 3.12+. The `dev` extra brings `pytest`, `pytest-asyncio`, `ruff` and `mypy`.

## Quality gate

Before opening a pull request, the single gate must pass:

```bash
scripts/quality_gate.sh .
```

It prints one line per check and exits `0` only when all of them pass:

```
  [OK]   ruff check
  [OK]   ruff format --check
  [OK]   mypy
  [OK]   pytest
```

`--strict` makes the formatting check blocking. CI runs the same four checks on every push
to `main` and on every pull request.

## Tests

```bash
pytest -q
pytest -q tests/test_safety.py -v
```

- The scanner and the safety gate are tested against fixture trees (`tests/conftest.py`),
  with explicit `mtime` values so the stale logic is deterministic.
- TUI tests use `App.run_test()` and the Textual pilot: selection, confirmation, cancel,
  and "only the checked artifacts are deleted".
- A new rule or a new refusal reason needs a test that fails without it. A bug fix without
  a regression test is not a fix.

## Layout

| Module | Responsibility |
|---|---|
| `rules.py` | static knowledge: markers → artifact names, per ecosystem |
| `scanner.py` | discovery, measurement, stale scoring (read-only) |
| `safety.py` | path validation — the only gate before a destructive syscall |
| `fsops.py` | deletion mechanics: long paths, read-only flags, bounded retry on locks |
| `cleaner.py` | dry-run, deletion, quarantine, append-only journal |
| `rebuild.py` | read-only "can this be reinstalled offline?" probe |
| `config.py` | TOML config, XDG paths, duration/size parsing |
| `export.py` | text/JSON/CSV report rendering |
| `cli.py` | Typer commands; the engine has no Typer import |
| `tui.py` | Textual app, read-only until an explicit confirmation |

Keep that separation: a change to the engine (`scanner`, `safety`, `cleaner`) must stay
usable from a script and testable without a terminal.

## Conventions

- **English** in code, comments, documentation and commit messages.
- Conventional commits: `feat(cli): …`, `fix(safety): …`, `docs(tui): …`,
  `test(cleaner): …`, `chore(ci): …` — imperative, 72 characters or less.
- One branch per change (`feat/…`, `fix/…`, `docs/…`), one topic per pull request, squash
  merge into `main`.
- Type annotations on public functions; `mypy` must stay clean.
- No new runtime dependency without a justification in the pull request: the engine
  deliberately relies on the standard library only.

## Documentation

The site is built with MkDocs Material from `docs/`:

```bash
pip install -r requirements-docs.txt
mkdocs serve            # http://127.0.0.1:8000/proj-sweep/
mkdocs build --strict   # what CI runs; warnings are errors
```

Add every new page to `nav` in `mkdocs.yml`, otherwise `--strict` fails. Internal links
between pages must be valid: CI does not tolerate a broken relative link.

Screenshots are captures of the real TUI (Textual pilot + `App.save_screenshot`), not
mockups; regenerate them when the layout changes.

## Reporting a bug

Open an issue with:

- the exact command and its output (or the JSON report),
- `python -m proj_sweep --version`, Python version, OS,
- a minimal tree that reproduces the problem — paths can be anonymised, the structure is
  what matters.

Security-relevant reports (a path that escapes the safety gate) should say so explicitly
in the title.
