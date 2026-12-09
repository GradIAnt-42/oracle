# env.sh — À SOURCER (pas à exécuter) pour activer l'environnement de travail.
#
#   Utilisation :   source ./env.sh
#
# Volontairement SANS « set -e » : ce fichier est sourcé dans ton shell
# courant, donc une erreur ne doit jamais fermer ton terminal.

# ---------------------------------------------------------------------------
# Couleurs & helpers
# ---------------------------------------------------------------------------
if [ -t 1 ]; then
    _B=$'\033[1m'; _R=$'\033[0m'; _G=$'\033[32m'; _Y=$'\033[33m'; _C=$'\033[36m'; _D=$'\033[2m'
else
    _B=""; _R=""; _G=""; _Y=""; _C=""; _D=""
fi
_ok()   { printf '%s✓%s %s\n' "$_G" "$_R" "$1"; }
_warn() { printf '%s!%s %s\n' "$_Y" "$_R" "$1"; }

# Répertoire du projet (résolu depuis l'emplacement de ce fichier)
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"

printf '%s%s' "$_B" "$_C"
cat << 'BANNER'

   ___                  _
  / _ \ _ __ __ _  ___ | | ___
 | | | | '__/ _` |/ __|| |/ _ \
 | |_| | | | (_| | (__ | |  __/
  \___/|_|  \__,_|\___||_|\___|   env

BANNER
printf '%s' "$_R"
printf '  %sProjet : %s%s\n' "$_D" "$PROJECT_DIR" "$_R"

printf '\n%s%s● Activation de l'\''environnement Oracle%s\n' "$_B" "$_C" "$_R"

# 1. Environnement virtuel Python
if [ -f "$PROJECT_DIR/.venv/bin/activate" ]; then
    # shellcheck disable=SC1091
    source "$PROJECT_DIR/.venv/bin/activate"
    _ok "venv Python activé  ($(python --version 2>&1))"
else
    _warn "venv introuvable — lance d'abord ./setup.sh"
fi

# 2. PYTHONPATH : rend `python -m orchestrator.*` utilisable depuis N'IMPORTE
#    quel dossier (les chemins internes du code sont absolus, dérivés de
#    config.PROJECT_ROOT — seul l'import du paquet dépendait du cwd).
case ":${PYTHONPATH:-}:" in
    *":$PROJECT_DIR:"*) ;;
    *) export PYTHONPATH="$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}" ;;
esac
_ok "PYTHONPATH ← $PROJECT_DIR"

# 3. Claude Code (installation native dans ~/.local/bin, hors PATH par défaut
#    sur certaines distributions)
if ! command -v claude >/dev/null 2>&1 && [ -x "$HOME/.local/bin/claude" ]; then
    export PATH="$HOME/.local/bin:$PATH"
fi
if command -v claude >/dev/null 2>&1; then
    _ok "Claude Code disponible  ($(claude --version 2>/dev/null || echo 'version inconnue'))"
else
    _warn "Claude Code introuvable — lance d'abord ./setup.sh"
fi

# 4. Elan / Lean / Lake — chemin DÉRIVÉ du projet (jamais codé en dur :
#    setup.sh installe dans $PROJECT_DIR/.elan, où que vive le projet)
export ELAN_HOME="$PROJECT_DIR/.elan"
if [ -f "$ELAN_HOME/env" ]; then
    # shellcheck disable=SC1091
    source "$ELAN_HOME/env"
    _ok "Elan activé  ($(lake --version 2>/dev/null | head -n1))"
else
    _warn "Elan introuvable — lance d'abord ./setup.sh"
fi

printf '%sPrêt à travailler.%s\n\n' "$_G" "$_R"

unset _B _R _G _Y _C _D
