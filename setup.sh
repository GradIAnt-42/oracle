#!/usr/bin/env bash
#
# setup.sh — Mise en place de l'environnement du projet Oracle
# (Python + venv, dépendances, Claude Code, Elan/Lean/Lake)
#
set -euo pipefail

# ---------------------------------------------------------------------------
# Couleurs & helpers d'affichage
# ---------------------------------------------------------------------------
if [ -t 1 ]; then
    BOLD=$'\033[1m'; DIM=$'\033[2m'; RESET=$'\033[0m'
    BLUE=$'\033[34m'; GREEN=$'\033[32m'; YELLOW=$'\033[33m'
    RED=$'\033[31m'; CYAN=$'\033[36m'
else
    BOLD=""; DIM=""; RESET=""; BLUE=""; GREEN=""; YELLOW=""; RED=""; CYAN=""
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
# PATH du shell parent, capturé AVANT toute modification par ce script : le
# script ne peut pas modifier le PATH du shell appelant, on doit donc détecter
# à la fin si une installation native (~/.local/bin) lui restera invisible.
ORIGINAL_PATH="$PATH"

printf '%s%s' "$BOLD" "$CYAN"
cat << 'BANNER'

   ___                  _
  / _ \ _ __ __ _  ___ | | ___
 | | | | '__/ _` |/ __|| |/ _ \
 | |_| | | | (_| | (__ | |  __/
  \___/|_|  \__,_|\___||_|\___|   setup

BANNER
printf '%s' "$RESET"
info "Projet : $PROJECT_DIR"

# ---------------------------------------------------------------------------
# 1. Environnement virtuel Python
# ---------------------------------------------------------------------------
section "1/4  Environnement virtuel Python"
if [ ! -d ".venv" ]; then
    step "Création du venv (.venv)"
    python3 -m venv .venv
    ok "venv créé"
else
    ok "venv déjà présent"
fi
# shellcheck disable=SC1091
source .venv/bin/activate
ok "venv activé  ($(python --version 2>&1))"

# ---------------------------------------------------------------------------
# 2. pip + dépendances
# ---------------------------------------------------------------------------
section "2/4  Dépendances Python"
step "Mise à jour de pip"
pip install --upgrade pip --quiet
ok "pip à jour  ($(pip --version | awk '{print $2}'))"

step "Installation depuis requirements.txt"
pip install -r requirements.txt --quiet
ok "Dépendances installées"

# ---------------------------------------------------------------------------
# 3. Claude Code
# ---------------------------------------------------------------------------
section "3/4  Claude Code"
if ! command -v claude >/dev/null 2>&1; then
    step "Installation de Claude Code"
    curl -fsSL https://claude.ai/install.sh | bash
    export PATH="$HOME/.local/bin:$PATH"
fi
if command -v claude >/dev/null 2>&1; then
    ok "Claude Code  ($(claude --version 2>&1))"
else
    warn "'claude' introuvable dans le PATH — recharge ton shell"
fi
# Persistance du PATH : l'installation native pose claude dans ~/.local/bin,
# souvent absent du PATH. On l'ajoute à ~/.bashrc (sans doublon) ; un script
# ne peut PAS faire « source ~/.bashrc » pour le shell parent, donc la session
# courante doit le recharger elle-même (rappel en fin de script).
if [ -x "$HOME/.local/bin/claude" ]; then
    case ":$ORIGINAL_PATH:" in
        *":$HOME/.local/bin:"*) : ;;
        *)
            if ! grep -qsF 'export PATH="$HOME/.local/bin:$PATH"' "$HOME/.bashrc"; then
                step "Ajout de ~/.local/bin au PATH dans ~/.bashrc"
                printf '\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$HOME/.bashrc"
                ok "~/.bashrc mis à jour (effectif dans les nouveaux terminaux)"
            else
                ok "~/.bashrc contient déjà l'ajout de ~/.local/bin au PATH"
            fi
            ;;
    esac
fi

# ---------------------------------------------------------------------------
# 4. Elan / Lean / Lake
# ---------------------------------------------------------------------------
section "4/4  Elan / Lean / Lake"
export ELAN_HOME="$PROJECT_DIR/.elan"
if [ ! -x "$ELAN_HOME/bin/elan" ]; then
    step "Installation d'Elan (toolchain stable)"
    curl https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -sSf \
        | sh -s -- -y --default-toolchain stable
    ok "Elan installé"
else
    ok "Elan déjà présent"
fi
# shellcheck disable=SC1091
source "$ELAN_HOME/env"
ok "Lake disponible  ($(lake --version 2>/dev/null | head -n1))"

# ---------------------------------------------------------------------------
# Fin
# ---------------------------------------------------------------------------
section "Terminé"
ok "Installation complète."
# ~/.bashrc a été mis à jour plus haut (section 3) ; il reste à recharger le
# shell COURANT, ce qu'un script ne peut pas faire à ta place.
if [ -x "$HOME/.local/bin/claude" ]; then
    case ":$ORIGINAL_PATH:" in
        *":$HOME/.local/bin:"*) : ;;
        *)
            printf '\n%sPour ce terminal-ci%s (les nouveaux terminaux y ont droit automatiquement) :\n' "$BOLD" "$RESET"
            printf '   %ssource ~/.bashrc%s\n' "$GREEN" "$RESET"
            ;;
    esac
fi
printf '\n%sÉtape manuelle restante%s (ouvre un navigateur) :\n' "$BOLD" "$RESET"
printf '   %sclaude auth login%s\n' "$GREEN" "$RESET"
printf '\n%sPour activer l'\''environnement dans un nouveau terminal%s :\n' "$BOLD" "$RESET"
printf '   %ssource ./env.sh%s\n\n' "$GREEN" "$RESET"
