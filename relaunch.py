#!/usr/bin/env python
"""Resumes the search on a single hypothesis from its saved state."""
import sys

from orchestrator import budget
from orchestrator import hypotheses
from orchestrator import lean_check
from orchestrator import runner


### Hypothesis Relaunch ###

def relaunch_hypothesis(hypothesis_id):
    """
    Resumes the proof search on one hypothesis from its saved state.

    Reads the reasoning, last proof and last compiler output, then reattempts
    and persists the new result to the hypothesis file and the index. Manual
    relaunch is a deliberate engineer act (§7.4): it runs regardless of
    REEXPLORE_NON_RESOLU and is the ONLY path that wakes a frozen hypothesis
    (§11.1).

    Args:
        hypothesis_id (str): The id of the hypothesis to reattempt (e.g. "H1.2").

    Returns:
        None: Side effects only — updates the hypothesis file and index.json.
    """

    hypothesis = hypotheses.load_hypothesis(hypothesis_id)
    if hypothesis["statut"] in ("prouve", "refute"):
        print(f"{hypothesis_id} déjà {hypothesis['statut']} — rien à relancer.")
        return
    if budget.is_exhausted(hypothesis_id):
        print(f"Budget de {hypothesis_id} épuisé — augmentez le plafond pour relancer.")
        return
    if hypothesis.get("gele"):
        # Manual relaunch is the only wake-up path for a frozen branch (§11.1).
        hypotheses.unfreeze(hypothesis_id)
        hypothesis = hypotheses.load_hypothesis(hypothesis_id)

    # The prompt is content sent to the model, kept in French like CLAUDE.md
    prompt = (
        f"Reprends l'hypothèse {hypothesis_id}.\n"
        f"Énoncé : {hypothesis['enonce']}\n"
        f"Raisonnement déjà mené : {hypothesis['raisonnement']}\n"
        f"Dernière preuve Lean : {hypothesis['lien_lean']}\n"
        f"Dernière sortie compilateur :\n{hypothesis['sortie_compilateur']}\n"
        f"Repars de cet état : corrige, complète, ou dérive de nouvelles sous-hypothèses."
    )
    run_result = runner.run_claude_headless(
        prompt,
        agent="hypothesis-prover",
        max_turns=budget.get_remaining_turns(hypothesis_id),
    )
    verification = lean_check.verify_proof(hypothesis["lien_lean"],
                                           hypotheses.get_theorem_name(hypothesis_id))
    hypotheses.apply_result(hypothesis_id, run_result, verification)
    hypotheses.regenerate_index_markdown()
    print(f"{hypothesis_id} → {hypotheses.load_hypothesis(hypothesis_id)['statut']}")


if __name__ == "__main__":
    relaunch_hypothesis(sys.argv[1])
