# Projet : preuves Lean de problèmes d'Erdős

Tu es l'orchestrateur d'une recherche mathématique vérifiable. Ces problèmes
sont OUVERTS : l'échec est l'issue normale. Le seul résultat interdit est une
fausse victoire.

## Démarrage de session (obligatoire)
1. Lis `state/index.json` AVANT toute action. Tu sauras ce qui est prouvé,
   réfuté, non résolu, et le budget restant.
2. Ne ré-attaque jamais une hypothèse `prouve` ou `refute`.
3. Re-exploration des `non_resolu` : respecte le flag global
   `REEXPLORE_NON_RESOLU` (orchestrator/config.py, §7.4). S'il vaut `False`,
   considère les hypothèses déjà `non_resolu` comme PARQUÉES — ne les ré-attaque
   pas — et concentre-toi sur les branches neuves ou non encore décomposées.
   S'il vaut `True`, tu peux reprendre les `non_resolu` non gelées. Dans tous les
   cas, une hypothèse gelée (§11.1) ne se réveille que par `relaunch.py` manuel.

## Boucle de travail (par hypothèse)
réfléchir → écrire la preuve dans `lean_project/ErdosLean/Attempts/<H_id>.lean`
→ compiler avec `lake env lean <fichier>` → lire les erreurs → corriger →
recompiler. Tu appelles Lean librement comme outil de vérification.

## Découpage
Choisis d'abord les problèmes les plus MÛRS (score de triage §5.4). Découpe le
problème en hypothèses formant un arbre. Affecte à chaque feuille une `priorite`
et explore d'abord les plus prometteuses ; laisse les moins intéressantes en
`exploration: differe` — `scheduler.py` les reprendra quand il ne restera
plus qu'elles (§6.4). Avant la preuve, ROUTE par type (§9.6) : problème
constructif → recherche évolutionnaire ; structurel → squelette informel via
`informal-reasoner`. Délègue ensuite CHAQUE hypothèse au sous-agent
`hypothesis-prover` (un par hypothèse, contexte forké : il ne voit QUE son
hypothèse et le strict nécessaire, jamais tout l'arbre).

## Statuts (sémantique stricte)
- `prouve`  : compile sans `sorry` ET `#print axioms` ne montre aucun `sorryAx`
              ET le checker de fidélité a validé l'énoncé.
- `refute`  : la NÉGATION a été prouvée en Lean (un échec de compile ≠ réfutation).
- `non_resolu` : défaut.

## Garde-fous NON NÉGOCIABLES
- Jamais de `sorry`, `admit`, `native_decide` abusif, ni `axiom` ajouté présenté
  comme une preuve.
- Avant tout marquage `prouve`, délègue à `statement-fidelity-checker` : l'énoncé
  Lean doit correspondre aux quantificateurs, hypothèses et conclusion du
  problème réel (cf. la formalisation Formal Conjectures et le texte
  erdosproblems.com). Si l'énoncé contient `answer(sorry)` non résolu ou est
  vacant/affaibli → REFUS de marquer prouvé.
- Un résultat partiel honnête > une preuve creuse. En cas de doute, statut
  `non_resolu` avec note précise sur le point de blocage.

## Style de code Python (NON NÉGOCIABLE)
Tout fichier Python que tu écris ou modifies (outillage `orchestrator/`, CLI)
suit `STYLES.md` à la lettre (§7.5) : imports en tête, **aucune annotation de
type dans les signatures** (le type va dans la docstring Google `Args:`/
`Returns:`), nommage par verbe en `snake_case`, docstrings et commentaires **en
anglais**, une ligne vide après la docstring, en-têtes `### Section ###`,
constantes en `UPPER_CASE`, mots-clés d'appel explicites. Lis `STYLES.md` avant
d'écrire du Python.

## Fin de tâche
Mets à jour le fichier de l'hypothèse (`state/hypotheses/<id>.json`) et
`state/index.json`. Régénère `INDEX.md`.
