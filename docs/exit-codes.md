# Exit codes

Exit codes are stable: they are part of the CLI contract, so a cron job or a CI step can
branch on them.

| Code | Meaning | Typical cause |
|---|---|---|
| `0` | success | the command did what was asked, **including "nothing matched"** |
| `1` | runtime or configuration error | no root configured, unreadable config, scan root missing, `--no-dry-run` without `--yes` |
| `2` | usage error | unknown command or option, missing value (Typer/Click default), `sweep` with no command |
| `3` | at least one artifact was refused or failed | the safety gate rejected a path, or a deletion failed |

Notes:

- `3` is **not** fatal for the run: every other artifact is still processed. It only tells
  the caller "look at the report".
- A dry-run exits `0` even when it planned deletions: planning is a success.
- `--json` does not change the exit code. The JSON payload carries the details; the exit
  code carries the coarse outcome.

## Examples

```bash
sweep scan --json > report.json
case $? in
  0) echo "scan ok" ;;
  1) echo "configuration problem" >&2 ;;
  2) echo "bad command line" >&2 ;;
esac
```

```bash
# Cron: only report when something was refused or a deletion failed.
sweep clean --only node --older-than 30d --trash --no-dry-run --yes --json > /tmp/sweep.json
[ $? -eq 3 ] && echo "proj-sweep: some artifacts were refused" | mail -s "proj-sweep" me
```

```bash
# CI: fail the build if a cleanup cannot complete.
sweep clean --min-size 1GB --no-dry-run --yes || exit $?
```

## Programmatic use

```bash
sweep scan --json | jq -e '.totals.stale_size_bytes > 0' >/dev/null || echo "nothing stale"
```

Because `--json` keeps stdout machine-readable and sends diagnostics to stderr, the
pipeline stays valid even when a warning is emitted.
