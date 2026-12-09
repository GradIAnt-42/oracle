# orchestrator/scheduler.py — hypothesis priority and deferral (§6.4)
from orchestrator import budget
from orchestrator import config
from orchestrator import hypotheses


# Weights of the cheap, already-available priority signals (§6.4).
WEIGHT_PARENT_MATURITY = 0.35
WEIGHT_GOAL_PROXIMITY = 0.35
WEIGHT_RETRIEVER_COVERAGE = 0.20
WEIGHT_NUMERIC_PREFILTER = 0.10
# Error count above which goal proximity is scored as zero.
PROXIMITY_ERROR_SCALE = 10


### Priority Scheduling ###

def pick_next_hypothesis(index):
    """
    Selects the next hypothesis to explore, promising-frontier first.

    Returns the highest-priority active, unresolved, non-frozen leaf. When the
    active frontier is empty, it reactivates the best deferred leaf — so the
    search reaches the parked ones only once nothing better remains.

    Args:
        index (dict): The parsed state/index.json content.

    Returns:
        str: The id of the hypothesis to attempt next, or None when the whole
            tree is exhausted (resolved or frozen).
    """

    if not config.PRIORITY_SCHEDULING:
        return pick_oldest_unresolved(index)

    candidates = list_unresolved_leaves(index, frozen=False)
    active = [leaf for leaf in candidates if leaf["exploration"] == "actif"]
    if active:
        return max(active, key=lambda leaf: leaf["priorite"])["id"]

    # Nothing promising left: wake the best deferred leaf ("plus qu'elles").
    deferred = [leaf for leaf in candidates if leaf["exploration"] == "differe"]
    if deferred:
        best = max(deferred, key=lambda leaf: leaf["priorite"])
        set_exploration(best["id"], mode="actif")
        return best["id"]
    return None


def pick_oldest_unresolved(index):
    """
    Picks the unresolved leaf in historical creation order (fallback mode).

    Args:
        index (dict): The parsed state/index.json content.

    Returns:
        str: The id of the first unresolved non-frozen leaf, or None.
    """

    candidates = list_unresolved_leaves(index, frozen=False)
    if not candidates:
        return None
    # Hypothesis ids encode the creation order (H1 < H1.1 < H1.2 < H1.2.1).
    return sorted(candidates, key=lambda leaf: leaf["id"])[0]["id"]


def list_unresolved_leaves(index, frozen):
    """
    Lists the unresolved leaves of the tree, filtered by frozen state.

    Args:
        index (dict): The parsed state/index.json content.
        frozen (bool): Keep only frozen leaves (True) or only thawed ones (False).

    Returns:
        list[dict]: Index entries enriched with their "id" key.
    """

    leaves = []
    for hypothesis_id, entry in index["hypotheses"].items():
        is_leaf = not entry["enfants"]
        is_unresolved = entry["statut"] == "non_resolu"
        is_frozen = bool(entry.get("gele", False))
        if is_leaf and is_unresolved and is_frozen == frozen:
            leaves.append({"id": hypothesis_id, **entry})
    return leaves


def set_exploration(hypothesis_id, mode):
    """
    Switches a leaf between the active frontier and the deferred pool.

    Deferral is SOFT (§6.4): a deferred leaf stays `non_resolu`, never lost,
    and is woken automatically once the active frontier empties — unlike the
    HARD freeze of §11.1 which only a manual relaunch reverses.

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").
        mode (str): "actif" or "differe".

    Returns:
        dict: The updated hypothesis record.
    """

    if mode not in ("actif", "differe"):
        raise ValueError(f"Unknown exploration mode: {mode!r}")
    record = hypotheses.load_hypothesis(hypothesis_id)
    record["exploration"] = mode
    record["historique"].append({
        "date": hypotheses.now_iso(),
        "action": f"exploration → {mode}",
        "session_id": None,
    })
    hypotheses.save_hypothesis(record)
    return record


### Priority Scoring ###

def compute_priority(record, parent_maturity, retriever_coverage,
                     numeric_prefilter_passed):
    """
    Aggregates the cheap §6.4 signals into a priority score in [0, 1].

    Signals: maturity of the parent problem (§5.4), proximity to the goal read
    from the compiler output, retriever coverage (§8.5), and the small-cases
    numeric prefilter (§8.4 reused as a PRUNER, not as the final gate — a leaf
    failing on n=3 is pruned for zero Lean token).

    Args:
        record (dict): The hypothesis record to score.
        parent_maturity (float): The triage maturity of the parent problem.
        retriever_coverage (float): Best retriever similarity in [0, 1], or 0.
        numeric_prefilter_passed (bool): True when small known cases hold.

    Returns:
        float: The aggregated priority in [0, 1].
    """

    error_count = budget.count_errors(record.get("sortie_compilateur", ""))
    goal_proximity = max(0.0, 1.0 - (error_count / PROXIMITY_ERROR_SCALE))
    score = (WEIGHT_PARENT_MATURITY * clamp01(parent_maturity)
             + WEIGHT_GOAL_PROXIMITY * goal_proximity
             + WEIGHT_RETRIEVER_COVERAGE * clamp01(retriever_coverage)
             + WEIGHT_NUMERIC_PREFILTER * (1.0 if numeric_prefilter_passed else 0.0))
    return clamp01(score)


def apply_priority(hypothesis_id, priority):
    """
    Persists a priority on a leaf, deferring it below the threshold (§6.4).

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").
        priority (float): The priority to store, clamped to [0, 1].

    Returns:
        dict: The updated hypothesis record.
    """

    record = hypotheses.load_hypothesis(hypothesis_id)
    record["priorite"] = clamp01(priority)
    if record["priorite"] < config.PRIORITY_DEFER_THRESHOLD:
        record["exploration"] = "differe"
    hypotheses.save_hypothesis(record)
    return record


def clamp01(value):
    """
    Clamps a numeric value into the [0, 1] interval.

    Args:
        value (float): The value to clamp (None counts as 0).

    Returns:
        float: The clamped value.
    """

    if value is None:
        return 0.0
    return max(0.0, min(1.0, float(value)))
