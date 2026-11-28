#!/usr/bin/env bash
# check_staged_secrets.sh — bloque un commit qui embarque un secret ou un fichier sensible.
#
# Usage: scripts/check_staged_secrets.sh [CHEMIN_DEPOT]
# Code retour : 0 = propre, 1 = problème détecté (ne pas commiter), 2 = pas un dépôt git.
set -uo pipefail
REPO="${1:-.}"
cd "$REPO" 2>/dev/null || { echo "ERREUR : chemin introuvable : $REPO" >&2; exit 2; }
git rev-parse --git-dir >/dev/null 2>&1 || { echo "ERREUR : pas un dépôt git : $REPO" >&2; exit 2; }

mapfile -t STAGED < <(git diff --cached --name-only --diff-filter=ACM)
if [ "${#STAGED[@]}" -eq 0 ]; then
  echo "Aucun fichier indexé : rien à contrôler."
  exit 0
fi

PROBLEMS=0
note() { printf '  [REFUS] %s\n' "$1"; PROBLEMS=$((PROBLEMS + 1)); }

# 1. Noms de fichiers sensibles
for f in "${STAGED[@]}"; do
  case "$(basename "$f")" in
    .env|.env.*|*.pem|*.key|*.p12|*.pfx|id_rsa|id_ed25519|*.pass|*.keystore|credentials.json|secrets.json|.npmrc|.netrc)
      note "$f (fichier de credentials / clé)" ;;
    *.sqlite|*.db|*.sql.gz) note "$f (base de données)" ;;
  esac
done

# 2. Motifs de secrets dans le contenu indexé (borné aux fichiers texte < 512 Ko)
for f in "${STAGED[@]}"; do
  [ -f "$f" ] || continue
  [ "$(stat -c%s "$f" 2>/dev/null || echo 0)" -gt 524288 ] && continue
  file -b --mime "$f" 2>/dev/null | grep -qi 'charset=binary' && continue
  hits=$(git diff --cached -U0 -- "$f" | grep '^+' | grep -v '^+++' | grep -nEi \
    -e '-----BEGIN [A-Z ]*PRIVATE KEY-----' \
    -e 'AKIA[0-9A-Z]{16}' \
    -e 'gh[pousr]_[A-Za-z0-9]{30,}' \
    -e 'sk-[A-Za-z0-9]{20,}' \
    -e 'xox[baprs]-[A-Za-z0-9-]{10,}' \
    -e '(secret|passwd|password|api[_-]?key|access[_-]?token|client[_-]?secret)[[:space:]]*[:=][[:space:]]*["'"'"'][^"'"'"']{12,}["'"'"']' \
    | head -3)
  if [ -n "$hits" ]; then
    note "$f : secret probable"
    printf '%s\n' "$hits" | sed 's/\(.\{160\}\).*/\1…/' | sed 's/^/           /'
  fi
done

echo
if [ "$PROBLEMS" -gt 0 ]; then
  echo "VERDICT : REFUSÉ — $PROBLEMS problème(s). Désindexer (git restore --staged <fichier>), ajouter au .gitignore, purger la valeur."
  exit 1
fi
echo "VERDICT : PROPRE (${#STAGED[@]} fichier(s) indexé(s) contrôlé(s))"
exit 0
