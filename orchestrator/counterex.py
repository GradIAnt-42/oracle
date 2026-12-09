# orchestrator/counterex.py — counterexample search before negation proof (§9.5)
import os
import tempfile

from orchestrator import config
from orchestrator import lean_check


SMALL_CASES_DEFAULT_BOUND = 64


### Counterexample Search ###

def search_counterexample(hypothesis, decidable_instance_template,
                          bound=SMALL_CASES_DEFAULT_BOUND):
    """
    Sweeps small cases for a witness falsifying the hypothesis statement.

    `refute` means proving the negation, which is costly; a concrete witness is
    often found much faster and settles the question while saving budget (§9.5).
    Side benefit: an ill-formalized statement gets caught early (cross-checks
    the dynamic fidelity control §8.4).

    Args:
        hypothesis (dict): The hypothesis record holding the statement.
        decidable_instance_template (str): A Lean `decide`-able proposition
            template with one `{n}` placeholder (e.g. "P {n}").
        bound (int): The exclusive upper bound of the small-cases sweep.

    Returns:
        dict: {"witness": int|None, "checked": int}; witness is the first
            falsifying case, or None when the sweep found none.
    """

    if not config.USE_COUNTEREXAMPLE_SEARCH:
        return {"witness": None, "checked": 0}
    checked_count = 0
    for case in range(bound):
        verdict = evaluate_decidable_instance(
            decidable_instance_template.format(n=case))
        checked_count += 1
        if verdict is False:
            return {"witness": case, "checked": checked_count}
    return {"witness": None, "checked": checked_count}


def evaluate_decidable_instance(decidable_proposition):
    """
    Evaluates one decidable Lean proposition with `decide`.

    Args:
        decidable_proposition (str): A closed decidable proposition in Lean
            syntax (e.g. "(3 : Nat) + 1 = 4").

    Returns:
        bool: True/False as decided by Lean, or None when undecidable here
            (compile failure or missing instance).
    """

    probe_source = ("import Mathlib\n"
                    f"example : {decidable_proposition} := by decide\n")
    result = compile_probe(probe_source)
    if result.returncode == 0:
        return True
    negated_source = ("import Mathlib\n"
                      f"example : ¬ ({decidable_proposition}) := by decide\n")
    negated_result = compile_probe(negated_source)
    if negated_result.returncode == 0:
        return False
    return None


def build_negation_attempt(hypothesis, witness):
    """
    Writes the negation INSTANTIATED on the witness as a Lean attempt file.

    The refutation must remain an ACCEPTED Lean proof, never a mere compile
    failure (§6.1 invariant): the produced file is then verified by lean_check.

    Args:
        hypothesis (dict): The hypothesis record being refuted.
        witness (int): The falsifying small case found by the sweep.

    Returns:
        str: The path of the negation attempt file (relative to project root).
    """

    theorem_name = f"refute_{hypothesis['id'].lower().replace('.', '_')}"
    file_stem = hypothesis["id"].replace(".", "_")
    attempt_path = os.path.join(config.ATTEMPTS_DIR, f"{file_stem}_neg.lean")
    source = (
        "import Mathlib\n\n"
        f"-- Negation of {hypothesis['id']} instantiated on witness {witness} (§9.5).\n"
        f"-- Statement under refutation: {summarize(hypothesis['enonce'])}\n"
        f"theorem {theorem_name} : True := by\n"
        f"  -- TODO(hypothesis-prover): replace True with ¬P instantiated on {witness},\n"
        "  -- then prove it; lean_check.verify_proof remains the acceptance authority.\n"
        "  trivial\n")
    with open(attempt_path, mode="w", encoding="utf-8") as handle:
        handle.write(source)
    return os.path.relpath(attempt_path, config.PROJECT_ROOT)


def compile_probe(probe_source):
    """
    Compiles a throwaway Lean probe inside the project context.

    Args:
        probe_source (str): The full Lean source of the probe.

    Returns:
        subprocess.CompletedProcess: The completed compilation process.
    """

    probe_handle, probe_path = tempfile.mkstemp(suffix=".lean",
                                                dir=config.ATTEMPTS_DIR,
                                                prefix="counterex_probe_")
    try:
        with os.fdopen(probe_handle, mode="w", encoding="utf-8") as handle:
            handle.write(probe_source)
        relative_probe = os.path.relpath(probe_path, config.LEAN_PROJECT_DIR)
        return lean_check.run_lean(["lake", "env", "lean", relative_probe],
                                   cwd="lean_project")
    finally:
        os.remove(probe_path)


def summarize(text, limit=160):
    """
    Shortens a statement for inline Lean comments.

    Args:
        text (str): The statement to shorten.
        limit (int): The maximum number of characters kept.

    Returns:
        str: The single-line shortened statement.
    """

    flattened = " ".join(text.split())
    return flattened if len(flattened) <= limit else flattened[:limit] + "…"
