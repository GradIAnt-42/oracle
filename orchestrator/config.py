# orchestrator/config.py — global orchestration flags
import os

from dotenv import load_dotenv


# Read ./.env if present; otherwise the hardcoded defaults below stand.
load_dotenv()


### Env Parsing Helpers ###

def read_flag(name, default):
    """
    Reads a boolean behavior flag from the environment.

    Args:
        name (str): The environment variable name.
        default (bool): The value used when the variable is unset.

    Returns:
        bool: True for "1"/"true"/"yes"/"oui"/"on" (case-insensitive), else default.
    """

    raw_value = os.environ.get(name)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in ("1", "true", "yes", "oui", "on")


def read_int(name, default):
    """
    Reads an integer behavior flag from the environment.

    Args:
        name (str): The environment variable name.
        default (int): The value used when the variable is unset or malformed.

    Returns:
        int: The parsed integer, or the default on any parsing failure.
    """

    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def read_float(name, default):
    """
    Reads a float behavior flag from the environment.

    Args:
        name (str): The environment variable name.
        default (float): The value used when the variable is unset or malformed.

    Returns:
        float: The parsed float, or the default on any parsing failure.
    """

    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def read_str(name, default):
    """
    Reads a string setting from the environment.

    Args:
        name (str): The environment variable name.
        default (str): The value used when the variable is unset or empty.

    Returns:
        str: The environment value, or the default when unset/empty.
    """

    raw_value = os.environ.get(name)
    if raw_value is None or raw_value.strip() == "":
        return default
    return raw_value.strip()


### Behavior Flags ###

# On RELAUNCH of a problem (orchestrator re-run, §14 step 6): should the
# orchestrator AUTOMATICALLY re-explore hypotheses already marked `non_resolu`?
#   True  (default): historical behavior — non-frozen `non_resolu` re-enter scope.
#   False          : existing `non_resolu` are PARKED; the relaunch only pursues
#                    fresh / not-yet-decomposed branches. Useful to spend a
#                    relaunch budget on new ground instead of re-grinding blocks.
REEXPLORE_NON_RESOLU = read_flag("REEXPLORE_NON_RESOLU", default=True)

# SotA function flags (sober defaults: the system runs without the extras).
# Semantic premise selection over Mathlib + verified lemmas (§8.3, §6.3).
USE_PREMISE_RETRIEVER = read_flag("USE_PREMISE_RETRIEVER", default=True)
# Promote proven hypotheses into reusable lemmas (§6.3).
PROMOTE_VERIFIED_LEMMAS = read_flag("PROMOTE_VERIFIED_LEMMAS", default=True)
# Interactive dialogue with the proof state via the Lean server (§9.2). When
# False or the server is unavailable: automatic fallback to `lake env lean`.
USE_LEAN_SERVER = read_flag("USE_LEAN_SERVER", default=True)
# DYNAMIC fidelity check: instantiate the statement on known cases (§8.4).
DYNAMIC_FIDELITY_CHECK = read_flag("DYNAMIC_FIDELITY_CHECK", default=True)
# Counterexample search before attempting the negation (§9.5).
USE_COUNTEREXAMPLE_SEARCH = read_flag("USE_COUNTEREXAMPLE_SEARCH", default=True)
# Number of candidate proofs sampled per leaf, pass@k (§9.4).
# 1 = historical sequential behavior (sober). >1 = parallel sampling.
SAMPLES_PER_LEAF = read_int("SAMPLES_PER_LEAF", default=1)
# Specialized prover fallback for stubborn leaves (§9.3). OFF by default
# ("Minimal Agent" lesson: a generalist is usually enough).
USE_SPECIALIZED_PROVER = read_flag("USE_SPECIALIZED_PROVER", default=False)
# Self-hosted local prover profile (§9.3.1). Defaults target a ~16 GB VRAM card
# (e.g. RTX 5070 Ti): Goedel-Prover-V2-8B served in Q8 over a local
# OpenAI-compatible endpoint. Only consulted when USE_SPECIALIZED_PROVER is True.
SPECIALIZED_PROVER_MODEL = read_str("SPECIALIZED_PROVER_MODEL", default="Goedel-LM/Goedel-Prover-V2-8B")
SPECIALIZED_PROVER_ENDPOINT = read_str("PROVER_ENDPOINT", default="http://localhost:8000/v1")
# Candidate proofs the specialized prover samples per stubborn leaf (sober: 16).
SPECIALIZED_PROVER_SAMPLES = read_int("SPECIALIZED_PROVER_SAMPLES", default=16)
# Attackability triage (§5.4): classify type + maturity to allocate compute.
USE_TRIAGE = read_flag("USE_TRIAGE", default=True)
# Maturity bar above which heavy compute (discovery, higher pass@k, prover) is
# allowed. Below it the problem stays in the pool but on a sober budget.
TRIAGE_MATURITY_THRESHOLD = read_float("TRIAGE_MATURITY_THRESHOLD", default=0.5)
# Upstream discovery layer (§9.6): route by type BEFORE attempting Lean proof.
USE_DISCOVERY_LAYER = read_flag("USE_DISCOVERY_LAYER", default=True)
# Evolutionary construction search (§9.6.1) for constructive/extremal problems.
# Compute-heavy: only fires on a 'constructif' problem above the maturity bar.
USE_EVOLUTIONARY_SEARCH = read_flag("USE_EVOLUTIONARY_SEARCH", default=True)
EVOLUTION_POPULATION = read_int("EVOLUTION_POPULATION", default=24)
EVOLUTION_GENERATIONS = read_int("EVOLUTION_GENERATIONS", default=12)
# Maximal informal reasoning (§9.6.2) for structural problems: produce the
# informal skeleton with the strongest generalist BEFORE formalizing.
USE_INFORMAL_REASONER = read_flag("USE_INFORMAL_REASONER", default=True)
# Independent informal-argument samples to draft then select from (sober: 1).
INFORMAL_SAMPLES = read_int("INFORMAL_SAMPLES", default=1)
# Priority scheduling of hypotheses (§6.4): explore promising leaves first,
# defer the rest, revisit deferred ones only when nothing better remains.
PRIORITY_SCHEDULING = read_flag("PRIORITY_SCHEDULING", default=True)
# A freshly created leaf below this priority is born deferred (§6.4).
PRIORITY_DEFER_THRESHOLD = read_float("PRIORITY_DEFER_THRESHOLD", default=0.3)
# Embedding device for the premise retriever (§8.5): force "cpu" when the local
# prover (§9.3.1) occupies the GPU.
PREMISE_DEVICE = read_str("PREMISE_DEVICE", default="cpu")

### Budget Flags (§11) ###

# Subscription quota is the real finite resource: budgets are counted in tokens
# and turns, never in dollars (total_cost_usd is logged for information only).
GLOBAL_TOKEN_CEILING = read_int("GLOBAL_TOKEN_CEILING", default=5_000_000)
HYPOTHESIS_TOKEN_CEILING = read_int("HYPOTHESIS_TOKEN_CEILING", default=300_000)
MAX_LEAN_ATTEMPTS = read_int("MAX_LEAN_ATTEMPTS", default=12)
MAX_TURNS_PER_INVOCATION = read_int("MAX_TURNS_PER_INVOCATION", default=25)
# Consecutive attempts without progress before freezing a hypothesis (§11.1).
STERILE_ATTEMPTS_BEFORE_FREEZE = read_int("STERILE_ATTEMPTS_BEFORE_FREEZE", default=3)
# Concurrency ceiling to stay within the subscription envelope (§10).
MAX_PARALLEL = read_int("MAX_PARALLEL", default=2)

### Pipeline Phase Switches (§14.1) ###

# Each analysis phase can be skipped independently — useful to drop a costly
# step already done by hand (e.g. you ran the literature review yourself).
# A skipped phase reuses whatever is already in the DB / state.
RUN_SEED = read_flag("RUN_SEED", default=True)            # P0  amorçage
RUN_LITREVIEW = read_flag("RUN_LITREVIEW", default=True)  # P1  antériorité
RUN_TRIAGE = read_flag("RUN_TRIAGE", default=True)        # P1.5 triage
RUN_CALIBRATION = read_flag("RUN_CALIBRATION", default=True)  # P-1 calibration
# Freshness TTLs: a phase with a recent enough result is skipped even when its
# RUN_* flag is True, unless FORCE_REFRESH is set (§14.2).
LITREVIEW_TTL_DAYS = read_int("LITREVIEW_TTL_DAYS", default=30)
TRIAGE_TTL_DAYS = read_int("TRIAGE_TTL_DAYS", default=90)
# Master override: redo every phase regardless of cache/freshness. Off by
# default so a relaunch never repeats finished work (§14.2).
FORCE_REFRESH = read_flag("FORCE_REFRESH", default=False)

### Project Paths ###

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(PROJECT_ROOT, "data", "problems.db")
STATE_DIR = os.path.join(PROJECT_ROOT, "state")
HYPOTHESES_DIR = os.path.join(STATE_DIR, "hypotheses")
INDEX_JSON_PATH = os.path.join(STATE_DIR, "index.json")
INDEX_MD_PATH = os.path.join(STATE_DIR, "INDEX.md")
LITREVIEW_DIR = os.path.join(PROJECT_ROOT, "litreview")
EVAL_DIR = os.path.join(PROJECT_ROOT, "eval")
EVAL_SET_PATH = os.path.join(PROJECT_ROOT, "data", "eval_set.json")
LEAN_PROJECT_DIR = os.path.join(PROJECT_ROOT, "lean_project")
ATTEMPTS_DIR = os.path.join(LEAN_PROJECT_DIR, "ErdosLean", "Attempts")
VERIFIED_LEAN_PATH = os.path.join(LEAN_PROJECT_DIR, "ErdosLean", "Verified.lean")
PREMISE_INDEX_DIR = os.path.join(PROJECT_ROOT, "data", "premise_index")
LOGS_RUNS_DIR = os.path.join(PROJECT_ROOT, "logs", "runs")
