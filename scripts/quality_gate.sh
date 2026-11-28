#!/usr/bin/env bash
# quality_gate.sh — détecte la stack d'un dépôt et lance les portes de qualité.
#
# Usage:
#   scripts/quality_gate.sh [CHEMIN] [--strict]
#
#   CHEMIN     racine du dépôt à contrôler (défaut : répertoire courant)
#   --strict   le formatage devient bloquant (défaut : signalé en avertissement)
#
# Sortie : une ligne par porte ([OK] / [FAIL] / [SKIP]) puis un verdict.
# Code retour : 0 = PASS, 1 = FAIL, 2 = aucune stack détectée / chemin invalide.
set -uo pipefail

ROOT="."
STRICT=0
for a in "$@"; do
  case "$a" in
    --strict) STRICT=1 ;;
    -h|--help) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) ROOT="$a" ;;
  esac
done

cd "$ROOT" 2>/dev/null || { echo "ERREUR : chemin introuvable : $ROOT" >&2; exit 2; }
ROOT=$(pwd)

CHECKS=0
FAILS=0
ok()   { printf '  [OK]   %s\n' "$1"; CHECKS=$((CHECKS + 1)); }
bad()  { printf '  [FAIL] %s\n' "$1"; CHECKS=$((CHECKS + 1)); FAILS=$((FAILS + 1)); }
skip() { printf '  [SKIP] %s\n' "$1"; }

# Exécute une porte : la sortie n'est montrée qu'en cas d'échec (25 dernières lignes).
run() {
  local label="$1"; shift
  local out
  if out=$("$@" 2>&1); then
    ok "$label"
  else
    bad "$label"
    printf '%s\n' "$out" | tail -25 | sed 's/^/         /'
  fi
}

# Idem, mais bloquant seulement en mode --strict.
run_soft() {
  local label="$1"; shift
  local out
  if out=$("$@" 2>&1); then
    ok "$label"
  elif [ "$STRICT" -eq 1 ]; then
    bad "$label"
    printf '%s\n' "$out" | tail -25 | sed 's/^/         /'
  else
    printf '  [WARN] %s (non bloquant sans --strict)\n' "$label"
    printf '%s\n' "$out" | tail -5 | sed 's/^/         /'
  fi
}

py() { python3 -m "$@"; }

# Interpréteur Python du projet : .venv > venv > python3 (venv Hermes)
PYBIN="python3"
for cand in .venv/bin/python venv/bin/python; do
  if [ -x "$cand" ]; then PYBIN="$cand"; break; fi
done

# Interpréteur capable d'importer un module : venv du projet d'abord, puis python3 global
interp_for() {
  local mod="$1"
  if [ "$PYBIN" != "python3" ] && "$PYBIN" -c "import $mod" >/dev/null 2>&1; then
    printf '%s' "$PYBIN"; return 0
  fi
  if python3 -c "import $mod" >/dev/null 2>&1; then printf 'python3'; return 0; fi
  return 1
}

pyfiles() {
  find . -maxdepth 4 -name '*.py' \
    -not -path './.*' -not -path '*/node_modules/*' -not -path '*/.venv/*' \
    -not -path '*/venv/*' -not -path '*/build/*' -not -path '*/dist/*' \
    -not -path '*/.tox/*' -print -quit 2>/dev/null
}

mypy_configured() {
  grep -qs '^\[tool\.mypy\]' pyproject.toml 2>/dev/null && return 0
  grep -qs '^\[mypy\]' setup.cfg mypy.ini .mypy.ini 2>/dev/null && return 0
  return 1
}

# Sans configuration ruff dans le dépôt, on applique un socle raisonnable
# (erreurs, pyflakes, imports, bugbear) au lieu de tout le catalogue de la version installée.
ruff_configured() {
  grep -qs '^\[tool\.ruff' pyproject.toml 2>/dev/null && return 0
  [ -f ruff.toml ] || [ -f .ruff.toml ] && return 0
  return 1
}

RUF_SELECT=()
if ! ruff_configured; then
  RUF_SELECT=(--select E4,E7,E9,F,I,B)
fi

has_tests() {
  [ -d tests ] && return 0
  [ -n "$(find . -maxdepth 4 \( -name 'test_*.py' -o -name '*_test.py' \) \
      -not -path './.*' -not -path '*/node_modules/*' -not -path '*/.venv/*' \
      -print -quit 2>/dev/null)" ]
}

has_script() { # has_script <nom> : le package.json déclare-t-il ce script ?
  python3 - "$1" <<'EOF' 2>/dev/null
import json, sys
try:
    s = json.load(open("package.json")).get("scripts") or {}
except Exception:
    sys.exit(1)
sys.exit(0 if s.get(sys.argv[1]) else 1)
EOF
}

echo "Porte de qualité — $ROOT"
echo

IS_PY=0
if [ -f pyproject.toml ] || [ -f setup.py ] || [ -f setup.cfg ] || [ -f requirements.txt ] || [ -n "$(pyfiles)" ]; then
  IS_PY=1
fi
IS_NODE=0
[ -f package.json ] && IS_NODE=1

if [ "$IS_PY" -eq 0 ] && [ "$IS_NODE" -eq 0 ]; then
  echo "Aucune stack détectée (ni Python ni Node). Rien à vérifier." >&2
  exit 2
fi

if [ "$IS_PY" -eq 1 ]; then
  echo "Python (interpréteur : $PYBIN)"
  if RIP=$(interp_for ruff); then
    run "ruff check" "$RIP" -m ruff check . --output-format concise ${RUF_SELECT[@]+"${RUF_SELECT[@]}"}
    run_soft "ruff format --check" "$RIP" -m ruff format --check .
  else
    bad "ruff introuvable (python3 -m pip install ruff)"
  fi

  if mypy_configured; then
    if MIP=$(interp_for mypy); then
      run "mypy" "$MIP" -m mypy .
    else
      bad "mypy introuvable mais configuré (python3 -m pip install mypy)"
    fi
  else
    skip "mypy (aucune configuration : ajouter [tool.mypy] au pyproject)"
  fi

  if has_tests; then
    if "$PYBIN" -m pytest --version >/dev/null 2>&1; then
      run "pytest" "$PYBIN" -m pytest -q --maxfail=1
    else
      bad "pytest introuvable dans $PYBIN (python3 -m pip install pytest, ou dans le venv du projet)"
    fi
  else
    skip "pytest (aucun test détecté : créer tests/)"
  fi
  echo
fi

if [ "$IS_NODE" -eq 1 ]; then
  echo "Node"
  if has_script lint; then
    run "npm run lint" npm run --silent lint
  else
    skip "lint (aucun script 'lint' dans package.json)"
  fi

  if [ -f tsconfig.json ]; then
    if [ -x node_modules/.bin/tsc ]; then
      run "tsc --noEmit" node_modules/.bin/tsc --noEmit
    else
      skip "tsc (non installé : npm i -D typescript)"
    fi
  fi

  if has_script test; then
    run "npm test" npm test --silent
  else
    skip "test (aucun script 'test' dans package.json)"
  fi

  if has_script build; then
    run "npm run build" npm run --silent build
  fi
  echo
fi

if [ "$FAILS" -eq 0 ]; then
  echo "VERDICT : PASS ($CHECKS portes)"
  exit 0
fi
echo "VERDICT : FAIL ($FAILS/$CHECKS portes en échec)"
exit 1
