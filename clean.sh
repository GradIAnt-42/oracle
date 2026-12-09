#!/usr/bin/env bash
#
# clean.sh — Nettoyage de l'environnement du projet Oracle
# (venv Python, toolchain Elan/Lean locale, caches)
#
# Inverse de setup.sh. Ne touche JAMAIS aux données du projet :
# state/, data/, litreview/, eval/, logs/ sont préservés.
#
set -euo pipefail

# ---------------------------------------------------------------------------
# Couleurs & helpers d'affichage
# ---------------------------------------------------------------------------
if [ -t 1 ]; then
    BOLD=$'\033[1m'; DIM=$'\033[2m'; RESET=$'\033[0m'
    BLUE=$'\033[34m'; GREEN=$'\033[32m'; YELLOW=$'\033[33m'; CYAN=$'\033[36m'
else
    BOLD=""; DIM=""; RESET=""; BLUE=""; GREEN=""; YELLOW=""; CYAN=""
fi

section() {
    # printf '%-43s' pads in BYTES, so UTF-8 accents (é = 2 bytes) break the
    # box alignment. Count CHARACTERS locale-independently: total bytes minus
    # UTF-8 continuation bytes (0x80-0xBF).
    local title="$1"
    local bytes cont chars
    bytes=$(printf '%s' "$title" | LC_ALL=C wc -c)
    cont=$(printf '%s' "$title" | LC_ALL=C tr -cd '\200-\277' | LC_ALL=C wc -c)
    chars=$(( bytes - cont ))
    local pad=$(( 43 - chars ))
    (( pad < 0 )) && pad=0
    printf '\n%s%s┌─────────────────────────────────────────────┐%s\n' "$BOLD" "$CYAN" "$RESET"
    printf '%s%s│%s %s%*s %s%s│%s\n' "$BOLD" "$CYAN" "$RESET" "$title" "$pad" "" "$BOLD" "$CYAN" "$RESET"
    printf '%s%s└─────────────────────────────────────────────┘%s\n' "$BOLD" "$CYAN" "$RESET"
}
step()  { printf '%s➜%s %s\n' "$BLUE" "$RESET" "$1"; }
ok()    { printf '%s✓%s %s\n' "$GREEN" "$RESET" "$1"; }
warn()  { printf '%s!%s %s\n' "$YELLOW" "$RESET" "$1"; }
info()  { printf '  %s%s%s\n' "$DIM" "$1" "$RESET"; }

# Répertoire du projet = répertoire où se trouve ce script
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

printf '%s%s' "$BOLD" "$CYAN"
cat << 'BANNER'

   ___                  _
  / _ \ _ __ __ _  ___ | | ___
 | | | | '__/ _` |/ __|| |/ _ \
 | |_| | | | (_| | (__ | |  __/
  \___/|_|  \__,_|\___||_|\___|   clean

BANNER
printf '%s' "$RESET"
info "Projet : $PROJECT_DIR"

# ---------------------------------------------------------------------------
# 1. Environnement virtuel Python
# ---------------------------------------------------------------------------
section "1/3  Environnement virtuel Python"
if [ -n "${VIRTUAL_ENV:-}" ] && [ "$VIRTUAL_ENV" = "$PROJECT_DIR/.venv" ]; then
    warn "Le venv est actif dans ton shell : fais « deactivate » après ce script"
    info "(le script tourne dans un sous-shell, il ne peut pas le faire pour toi)"
fi
if [ -d ".venv" ]; then
    step "Suppression de .venv/"
    rm -rf .venv
    ok "venv supprimé"
else
    ok "Pas de venv à supprimer"
fi

# ---------------------------------------------------------------------------
# 2. Elan / Lean / Lake (installation locale au projet)
# ---------------------------------------------------------------------------
section "2/3  Elan / Lean / Lake"
export ELAN_HOME="$PROJECT_DIR/.elan"
if [ -x "$ELAN_HOME/bin/elan" ]; then
    step "Désinstallation d'Elan (elan self uninstall)"
    if "$ELAN_HOME/bin/elan" self uninstall -y 2>/dev/null; then
        ok "Elan désinstallé"
    else
        # Fallback: some elan versions have no -y flag — remove the local home.
        warn "elan self uninstall -y indisponible, suppression directe"
        rm -rf "$ELAN_HOME"
        ok "Dossier .elan/ supprimé"
    fi
elif [ -d "$ELAN_HOME" ]; then
    step "Suppression du dossier .elan/ résiduel"
    rm -rf "$ELAN_HOME"
    ok "Dossier .elan/ supprimé"
else
    ok "Pas d'installation Elan locale à supprimer"
fi

# ---------------------------------------------------------------------------
# 3. Caches & artefacts de build
# ---------------------------------------------------------------------------
section "3/3  Caches & artefacts"
step "Caches Python (__pycache__, *.pyc)"
find . -type d -name "__pycache__" -prune -exec rm -rf {} + 2>/dev/null || true
find . -type f -name "*.pyc" -delete 2>/dev/null || true
ok "Caches Python nettoyés"

step "Artefacts Lean (lean_project/.lake/, *.olean)"
rm -rf lean_project/.lake
find lean_project -type f -name "*.olean" -delete 2>/dev/null || true
ok "Artefacts Lean nettoyés"

step "Verrous d'état et worktrees d'échantillonnage"
rm -f state/*.lock 2>/dev/null || true
rm -rf .worktrees 2>/dev/null || true
ok "Verrous et worktrees nettoyés"

# ---------------------------------------------------------------------------
# Fin
# ---------------------------------------------------------------------------
section "Terminé"
ok "Nettoyage complet — données du projet préservées (state/, data/, litreview/, eval/, logs/)."
printf '\n%sPour réinstaller%s :\n' "$BOLD" "$RESET"
printf '   %s./setup.sh%s\n\n' "$GREEN" "$RESET"
