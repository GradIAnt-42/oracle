# orchestrator/discovery.py — upstream discovery routing by problem type (§9.6)
from orchestrator import config
from orchestrator import evolve
from orchestrator import hypotheses
from orchestrator import runner
from orchestrator import triage
from orchestrator.hypotheses import parse_terminal_json


### Discovery Routing ###

def discover_for(hypothesis, problem):
    """
    Routes a hypothesis to the discovery engine matching its problem type.

    Constructive/extremal problems go to evolutionary construction search;
    structural ones go to maximal informal reasoning. The result is fed to P3
    (formalization), never treated as a verdict.

    Args:
        hypothesis (dict): The saved hypothesis to seed discovery from.
        problem (dict): The parent problem row, including triage_type.

    Returns:
        dict: {"kind": "construction"|"skeleton"|"none", "payload": ...} to hand
            to the hypothesis-prover; "none" falls back to direct Lean proving.
    """

    if not config.USE_DISCOVERY_LAYER:
        return {"kind": "none", "payload": None}
    # Idempotence: a relaunch never recomputes a discovery already cached on the
    # hypothesis file (§14.2). Only FORCE_REFRESH bypasses the cache.
    cached = hypothesis.get("decouverte") or {}
    if cached.get("kind", "none") != "none" and not config.FORCE_REFRESH:
        return {"kind": cached["kind"], "payload": cached["payload"]}
    if problem["triage_type"] in ("constructif", "mixte") and config.USE_EVOLUTIONARY_SEARCH:
        return evolve.search_construction(hypothesis, problem)
    if problem["triage_type"] in ("structurel", "mixte") and config.USE_INFORMAL_REASONER:
        return draft_informal_skeleton(hypothesis, problem)
    return {"kind": "none", "payload": None}


def run_discovery(hypothesis, problem):
    """
    Runs discovery for a leaf, gated by maturity, and caches the result.

    The evolutionary engine is compute-heavy: it only fires above the maturity
    bar (§5.4, §9.6.1); below it, the leaf goes straight to direct proving.

    Args:
        hypothesis (dict): The saved hypothesis to seed discovery from.
        problem (dict): The parent problem row, including triage data.

    Returns:
        dict: The cached discovery {"kind", "payload"} for the prover.
    """

    is_constructive = problem.get("triage_type") in ("constructif", "mixte")
    below_bar = triage.get_effective_maturity(problem) \
        < config.TRIAGE_MATURITY_THRESHOLD
    if is_constructive and below_bar:
        # Sober budget below the bar: skip the heavy engine (§5.4).
        return {"kind": "none", "payload": None}
    discovery = discover_for(hypothesis, problem)
    if discovery["kind"] != "none":
        hypotheses.set_discovery(hypothesis["id"],
                                 kind=discovery["kind"],
                                 payload=discovery["payload"])
    return discovery


### Informal Skeleton (§9.6.2) ###

def draft_informal_skeleton(hypothesis, problem):
    """
    Drafts the informal proof skeleton of a structural hypothesis (§9.6.2).

    The strongest generalist reasons UPSTREAM: INFORMAL_SAMPLES independent
    skeletons are drafted, then a selection/critique pass keeps the soundest.
    The skeleton becomes the `preuve_explicite` (§6.1) handed to the
    hypothesis-prover, which then focuses on formalization only.

    Args:
        hypothesis (dict): The saved hypothesis to reason about.
        problem (dict): The parent problem row.

    Returns:
        dict: {"kind": "skeleton"|"none", "payload": dict|None}.
    """

    skeletons = []
    for sample_rank in range(max(config.INFORMAL_SAMPLES, 1)):
        prompt = build_skeleton_prompt(hypothesis, problem, sample_rank)
        run_result = runner.run_claude_headless(
            prompt, agent="informal-reasoner",
            max_turns=config.MAX_TURNS_PER_INVOCATION)
        payload = parse_terminal_json(run_result.get("result", ""))
        if payload.get("kind") == "skeleton" and payload.get("payload"):
            skeletons.append(payload["payload"])
    if not skeletons:
        return {"kind": "none", "payload": None}
    if len(skeletons) == 1:
        return {"kind": "skeleton", "payload": skeletons[0]}
    return {"kind": "skeleton",
            "payload": select_soundest_skeleton(hypothesis, skeletons)}


def build_skeleton_prompt(hypothesis, problem, sample_rank):
    """
    Builds the prompt of one independent informal-reasoning sample.

    Args:
        hypothesis (dict): The saved hypothesis to reason about.
        problem (dict): The parent problem row.
        sample_rank (int): The sample index (diversifies the angle).

    Returns:
        str: The French prompt (model-facing content stays in French, §7.5).
    """

    return (
        f"Raisonnement informel maximal (échantillon n°{sample_rank + 1}).\n"
        f"Problème d'Erdős {problem['erdos_id']} : {problem['enonce']}\n"
        f"Type de triage : {problem.get('triage_type')} — "
        f"remarques : {problem.get('triage_remarques') or 'aucune'}\n"
        f"Hypothèse {hypothesis['id']} : {hypothesis['enonce']}\n"
        f"Réflexion déjà sauvegardée : {hypothesis.get('raisonnement') or 'aucune'}\n"
        f"Produis le squelette de preuve informel détaillé et rends le JSON "
        f"terminal strict {{\"kind\": \"skeleton\", \"payload\": ...}}."
    )


def select_soundest_skeleton(hypothesis, skeletons):
    """
    Runs the critique pass: rereads each skeleton hunting the unjustified leap.

    Args:
        hypothesis (dict): The saved hypothesis the skeletons address.
        skeletons (list[dict]): The independently drafted skeleton payloads.

    Returns:
        dict: The selected skeleton payload (first one on critique failure).
    """

    numbered = "\n\n".join(
        f"### Squelette {rank + 1}\n{skeleton.get('squelette', '')}"
        for rank, skeleton in enumerate(skeletons))
    prompt = (
        f"Critique de squelettes de preuve pour l'hypothèse "
        f"{hypothesis['id']} : {hypothesis['enonce']}\n"
        f"{numbered}\n"
        f"Relis chaque squelette en cherchant LE saut non justifié, puis "
        f"sélectionne le plus solide. Rends le JSON terminal strict "
        f"{{\"selected\": 1}} (numéro du squelette retenu)."
    )
    run_result = runner.run_claude_headless(
        prompt, agent="informal-reasoner",
        max_turns=config.MAX_TURNS_PER_INVOCATION)
    payload = parse_terminal_json(run_result.get("result", ""))
    try:
        selected_rank = int(payload.get("selected", 1)) - 1
        return skeletons[selected_rank]
    except (TypeError, ValueError, IndexError):
        return skeletons[0]
