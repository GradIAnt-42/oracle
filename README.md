# Oracle — Preuves Lean de problèmes d'Erdős avec Claude Code

Système agentique d'exploration mathématique **rigoureuse et vérifiable**.
Objectif explicite : **structurer une recherche honnête**, pas garantir une
solution. L'échec est l'issue attendue ; le seul résultat inacceptable est une
**fausse victoire** (un `sorry` déguisé, un théorème trivial, ou un énoncé qui
ne capture pas le problème réel).

## Mise en route

```bash
chmod +x setup.sh clean.sh                   # rendre les scripts exécutables (une seule fois)

./setup.sh                                   # venv + dépendances + Claude Code + Elan/Lean/Lake (local, .elan/)
claude auth login                            # étape manuelle : « Claude account with subscription »
source ./env.sh                              # à refaire dans CHAQUE nouveau terminal (venv + elan)

( cd lean_project && lake exe cache get && lake build )   # cache Mathlib — sinon la 1re compilation dure des heures
cp .env.example .env                         # puis ajuster les flags au besoin

python -m orchestrator.premise --build       # index sémantique des lemmes (§8.5)
python -m orchestrator.db --seed             # P0 : amorçage Formal Conjectures
python -m orchestrator.pipeline              # P1 + P1.5 (respecte RUN_* + fraîcheur)
python -m orchestrator.eval --suite data/eval_set.json    # P-1 : calibration (PORTE)

claude                                       # session orchestrateur (lit CLAUDE.md + index.json)
```

> `env.sh` se **source** (`source ./env.sh`), il n'a pas besoin d'être
> exécutable. `setup.sh` n'embarque pas de garde-fou `ANTHROPIC_API_KEY` : la
> protection est assurée par `runner.py`, qui purge `ANTHROPIC_API_KEY` et
> `ANTHROPIC_AUTH_TOKEN` avant **chaque** invocation headless (§10).

À tout moment (environnement activé via `source ./env.sh`) :

```bash
python tree.py                               # visualiser l'arbre (terminal)
python tree.py --html                        # export SVG via graphviz
python relaunch.py H1.2                      # ré-attaquer une hypothèse non résolue
```

Sauts de phases (revue déjà faite à la main, etc.) :

```bash
RUN_LITREVIEW=false python -m orchestrator.pipeline
python -m orchestrator.litreview --set 707 --verdict ouvert --source manual
FORCE_REFRESH=true python -m orchestrator.pipeline   # recalcul complet (rare)
```

**Garde-fou :** sauter une phase ne dégrade jamais une porte d'honnêteté. La
calibration reste obligatoire ; sans `verdict_litrev = 'ouvert'`, un problème
ne passe pas en preuve. Tant que le taux de fausses victoires sur les énoncés
piégés du jeu d'éval n'est pas nul (ou documenté/accepté), le système ne
s'attaque pas aux problèmes ouverts.

## Nettoyage

```bash
./clean.sh                                   # supprime .venv/, .elan/, caches & artefacts de build
deactivate                                   # si le venv était actif dans ce shell
```

`clean.sh` est l'inverse de `setup.sh` : il ne touche **jamais** aux données du
projet (`state/`, `data/`, `litreview/`, `eval/`, `logs/`). Pour réinstaller :
`./setup.sh`.

## Structure du projet

```
Oracle/
├── setup.sh                      # mise en place : venv, dépendances, Claude Code, Elan/Lean
├── env.sh                        # à SOURCER dans chaque terminal (venv + elan)
├── clean.sh                      # inverse de setup.sh (préserve les données)
├── requirements.txt              # outillage Python (orchestration + retriever/calibration)
├── .env.example                  # flags de comportement (copier vers .env, gitignoré)
├── .gitignore
├── CLAUDE.md                     # contrat de l'orchestrateur + garde-fous
├── STYLES.md                     # conventions d'écriture Python (canonique)
├── README.md
│
├── .claude/
│   ├── settings.json             # permissions (commité, partagé)
│   ├── settings.local.json.example
│   └── agents/                   # définitions des sous-agents (Markdown + YAML)
│       ├── hypothesis-prover.md
│       ├── lit-reviewer.md
│       ├── problem-triager.md
│       ├── informal-reasoner.md
│       ├── statement-fidelity-checker.md
│       └── premise-retriever.md
├── .mcp.json                     # serveurs MCP du projet (Exa, lean-lsp)
├── .mcp.prover.example.json      # option prouveur spécialisé (§9.3.1)
│
├── orchestrator/                 # outillage Python d'orchestration
│   ├── config.py                 # config globale (flags lus depuis .env)
│   ├── db.py                     # accès SQLite base candidats (P0)
│   ├── litreview.py              # pilotage de la revue de littérature (P1)
│   ├── triage.py                 # classification type + maturité (P1.5)
│   ├── discovery.py              # routeur de découverte par type (P2.5)
│   ├── evolve.py                 # recherche évolutionnaire de constructions
│   ├── scheduler.py              # priorité + différé des hypothèses
│   ├── pipeline.py               # main : enchaîne les phases, sautables/reprises
│   ├── hypotheses.py             # fichiers de sauvegarde + index (verrou fichier)
│   ├── lean_check.py             # vérification Lean (compile + #print axioms)
│   ├── lean_server.py            # client serveur Lean interactif (repli auto)
│   ├── premise.py                # index + recherche sémantique de lemmes Mathlib
│   ├── sampling.py               # échantillonnage multi-candidats pass@k
│   ├── counterex.py              # recherche de contre-exemples (réfutation rapide)
│   ├── eval.py                   # boucle de calibration (porte de déploiement)
│   ├── budget.py                 # comptabilité tokens/tentatives + gel stérile
│   └── runner.py                 # invocation headless de Claude Code (claude -p)
│
├── relaunch.py                   # CLI : relance d'une hypothèse
├── tree.py                       # CLI : visualisation de l'arbre
│
├── data/
│   ├── problems.db               # base SQLite des candidats (créée par --seed)
│   ├── premise_index/            # index sémantique des lemmes (généré par --build)
│   └── eval_set.json             # problèmes résolus + pièges pour la calibration
│
├── litreview/                    # rapports de revue : <erdos_id>.md
├── eval/                         # rapports de calibration : <timestamp>.md
│
├── state/                        # mémoire entre sessions
│   ├── index.json                # index machine (relu en début de session)
│   ├── INDEX.md                  # vue humaine régénérée depuis index.json
│   └── hypotheses/               # un JSON par hypothèse (schéma imposé)
│
├── lean_project/                 # projet Lean 4 autonome (géré par lake)
│   ├── lean-toolchain
│   ├── lakefile.lean             # dépendance Mathlib
│   └── ErdosLean/
│       ├── Imports.lean
│       ├── Verified.lean         # lemmes prouvés réutilisables (capitalisation)
│       └── Attempts/             # un fichier Lean par hypothèse
│
└── logs/
    └── runs/<timestamp>/         # journaux des invocations (JSON brut, coûts, tours)
```

## Architecture

| Composant | Rôle |
|-----------|------|
| `orchestrator/` | outillage Python : il orchestre, journalise, visualise — **jamais** ne raisonne |
| `.claude/agents/` | 6 sous-agents (prover, fidélité, littérature, triage, raisonneur informel, retriever) |
| `lean_project/` | projet Lean 4 (Mathlib épinglé) ; un fichier `Attempts/<H_id>.lean` par hypothèse |
| `state/` | mémoire inter-sessions : un JSON par hypothèse + `index.json` relu à chaque démarrage |
| `data/problems.db` | vivier SQLite de candidats, filtré « ouvert sans antériorité » |
| `litreview/`, `eval/` | rapports de revue de littérature et de calibration |
| `relaunch.py`, `tree.py` | CLI utilisateur |

Le découplage est strict : Python appelle `lake env lean` en sous-processus,
et **Claude Code est le seul moteur de raisonnement** (invoqué en headless via
`claude -p`, sous abonnement — jamais de clé API, `runner.py` la purge).

## Réalisme assumé

Le système est conçu pour produire majoritairement des `non_resolu`
documentés — c'est le comportement correct. Sa valeur est de rendre chaque
tentative *traçable, vérifiable et honnête*.
