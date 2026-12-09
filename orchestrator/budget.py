# orchestrator/budget.py — token/attempt accounting and stop criteria (§11)
import re

from orchestrator import config
from orchestrator import hypotheses


# Under subscription, budget is governed in TOKENS and TURNS, never in dollars:
# total_cost_usd is an estimated token-equivalent, logged for information only
# (§10, §11). The real finite resource is the subscription quota.
ERROR_LINE_PATTERN = re.compile(r"error", flags=re.IGNORECASE)


### Budget Accounting ###

def is_exhausted(hypothesis_id):
    """
    Tells whether a hypothesis has spent its token or attempt budget.

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").

    Returns:
        bool: True when the per-hypothesis token ceiling, the Lean-attempt
            ceiling, or the global token ceiling is reached.
    """

    record = hypotheses.load_hypothesis(hypothesis_id)
    if record["budget"]["tokens"] >= config.HYPOTHESIS_TOKEN_CEILING:
        return True
    if record["budget"]["tentatives_lean"] >= config.MAX_LEAN_ATTEMPTS:
        return True
    index = hypotheses.load_index()
    global_tokens = index["budget_global"]["tokens"]
    global_ceiling = index["budget_global"].get("plafond_tokens",
                                                config.GLOBAL_TOKEN_CEILING)
    return global_tokens >= global_ceiling


def get_remaining_turns(hypothesis_id):
    """
    Computes the turn ceiling to grant the next invocation on a hypothesis.

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").

    Returns:
        int: A per-invocation `--max-turns` value, at least 1, shrinking as the
            hypothesis token budget gets consumed.
    """

    record = hypotheses.load_hypothesis(hypothesis_id)
    spent_ratio = min(record["budget"]["tokens"] / config.HYPOTHESIS_TOKEN_CEILING,
                      1.0)
    remaining = int(config.MAX_TURNS_PER_INVOCATION * (1.0 - spent_ratio))
    return max(remaining, 1)


### Sterile Loop Detection ###

def has_made_progress(hypothesis_before, hypothesis_after):
    """
    Tells whether a measurable step forward was made on a hypothesis.

    Progress means any of: the status left `non_resolu`, the Lean compiler
    reported fewer errors, or the decomposition gained new children.

    Args:
        hypothesis_before (dict): The saved hypothesis before the attempt.
        hypothesis_after (dict): The saved hypothesis after the attempt.

    Returns:
        bool: True when at least one progress signal is observed.
    """

    became_resolved = hypothesis_after["statut"] != "non_resolu"
    fewer_lean_errors = (count_errors(hypothesis_after["sortie_compilateur"])
                         < count_errors(hypothesis_before["sortie_compilateur"]))
    new_decomposition = set(hypothesis_after["enfants"]) != set(hypothesis_before["enfants"])
    return became_resolved or fewer_lean_errors or new_decomposition


def count_errors(compiler_output):
    """
    Counts the error lines in a Lean compiler output.

    Args:
        compiler_output (str): The raw `lake env lean` output, possibly empty.

    Returns:
        int: The number of lines mentioning an error.
    """

    if not compiler_output:
        return 0
    return sum(1 for line in compiler_output.splitlines()
               if ERROR_LINE_PATTERN.search(line))


def track_sterile_attempts(hypothesis_id, made_progress, sterile_counts):
    """
    Updates the sterile-attempt counter and freezes the hypothesis at the bar.

    Rule (§11.1): STERILE_ATTEMPTS_BEFORE_FREEZE consecutive attempts without
    progress freeze the hypothesis as `non_resolu` with a blocking note; only a
    manual relaunch.py wakes it, regardless of REEXPLORE_NON_RESOLU.

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").
        made_progress (bool): The has_made_progress() result of the last attempt.
        sterile_counts (dict): Mutable map hypothesis_id → consecutive count.

    Returns:
        bool: True when the hypothesis was frozen by this call.
    """

    if made_progress:
        sterile_counts[hypothesis_id] = 0
        return False
    sterile_counts[hypothesis_id] = sterile_counts.get(hypothesis_id, 0) + 1
    if sterile_counts[hypothesis_id] >= config.STERILE_ATTEMPTS_BEFORE_FREEZE:
        hypotheses.freeze(
            hypothesis_id,
            note=(f"{sterile_counts[hypothesis_id]} consecutive attempts "
                  f"without progress — frozen, manual relaunch.py only"))
        return True
    return False


### Stop Criteria ###

def get_stop_reason(hypothesis_id, verification):
    """
    Maps the current state of a hypothesis to a §11.2 stop decision.

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").
        verification (dict): The latest lean_check.verify_proof() report, or None.

    Returns:
        str: One of "success", "budget", "attempts", or "continue".
    """

    if verification and verification.get("accepted"):
        return "success"
    record = hypotheses.load_hypothesis(hypothesis_id)
    if record["budget"]["tokens"] >= config.HYPOTHESIS_TOKEN_CEILING:
        return "budget"
    if record["budget"]["tentatives_lean"] >= config.MAX_LEAN_ATTEMPTS:
        return "attempts"
    return "continue"
