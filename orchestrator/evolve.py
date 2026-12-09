# orchestrator/evolve.py — evolutionary construction search (§9.6.1)
import json
import os
import subprocess
import tempfile

from orchestrator import config
from orchestrator import runner
from orchestrator.hypotheses import parse_terminal_json


# FunSearch → AlphaEvolve lineage: search the PROGRAM that generates the object,
# scored by a DETERMINISTIC evaluator. Real records were set this way (Erdős
# minimum overlap; largest cap-set bound improvement in 20 years).
EVALUATOR_TIMEOUT_SECONDS = 120
SEED_PROGRAM = (
    "def construct(n):\n"
    "    \"\"\"Seed construction: the trivial candidate, to be mutated.\"\"\"\n"
    "\n"
    "    return list(range(n))\n")
TOP_K_SURVIVORS = 4


### Evolutionary Search ###

def search_construction(hypothesis, problem):
    """
    Evolves candidate construction programs for a constructive problem.

    Runs in the Python sandbox (venv) BEFORE any Lean: a population of programs
    is scored by a deterministic evaluator, the LLM plays the mutation operator,
    and the best construction is handed to P3 as THE THING to formalize/prove
    (e.g. instantiate ¬P on the found witness, §9.5) — never as an accepted
    result. Compute-heavy: callers only fire it on a 'constructif' problem
    above the maturity bar (§5.4).

    Args:
        hypothesis (dict): The hypothesis record seeding the search.
        problem (dict): The parent problem row, including the statement.

    Returns:
        dict: {"kind": "construction"|"none", "payload": {"program", "score",
            "value"}|None} to hand to the hypothesis-prover.
    """

    evaluator_source = draft_evaluator(hypothesis, problem)
    if evaluator_source is None:
        # No well-defined evaluator could be derived: assumed limit of the
        # approach (§9.6.1) — fall back to direct Lean proving.
        return {"kind": "none", "payload": None}
    population = [{"program": SEED_PROGRAM,
                   "score": score_program(SEED_PROGRAM, evaluator_source)}]
    for generation in range(config.EVOLUTION_GENERATIONS):
        offspring = mutate_population(population, hypothesis, problem,
                                      generation=generation)
        population = select_survivors(population + offspring)
        if not population:
            return {"kind": "none", "payload": None}
    best = population[0]
    if best["score"] is None:
        return {"kind": "none", "payload": None}
    return {"kind": "construction",
            "payload": {"program": best["program"],
                        "score": best["score"],
                        "value": run_construction(best["program"],
                                                  evaluator_source)}}


def mutate_population(population, hypothesis, problem, generation):
    """
    Asks the LLM mutation operator for edited program candidates.

    Args:
        population (list[dict]): The current scored population.
        hypothesis (dict): The hypothesis record seeding the search.
        problem (dict): The parent problem row.
        generation (int): The current generation index (for the prompt).

    Returns:
        list[dict]: Newly scored offspring as {"program", "score"}.
    """

    survivors_block = "\n\n".join(
        f"# score = {entry['score']}\n{entry['program']}"
        for entry in population[:TOP_K_SURVIVORS])
    wanted = max(config.EVOLUTION_POPULATION - len(population), 1)
    prompt = (
        f"Recherche évolutionnaire de constructions (génération {generation + 1}).\n"
        f"Problème d'Erdős {problem['erdos_id']} : {problem['enonce']}\n"
        f"Hypothèse : {hypothesis['enonce']}\n"
        f"Voici les meilleurs programmes Python `construct(n)` actuels et leur "
        f"score :\n{survivors_block}\n"
        f"Propose {wanted} MUTATIONS/RECOMBINAISONS de ces programmes "
        f"(éditions de code) visant un meilleur score.\n"
        f"Rends un JSON terminal strict : {{\"programs\": [\"...\", ...]}} "
        f"où chaque élément est le code source complet d'un `construct(n)`."
    )
    run_result = runner.run_claude_headless(
        prompt, agent="hypothesis-prover",
        max_turns=config.MAX_TURNS_PER_INVOCATION)
    payload = parse_terminal_json(run_result.get("result", ""))
    evaluator_source = draft_evaluator(hypothesis, problem)
    offspring = []
    for program_source in payload.get("programs", []):
        if not isinstance(program_source, str):
            continue
        offspring.append({"program": program_source,
                          "score": score_program(program_source,
                                                 evaluator_source)})
    return offspring


def select_survivors(population):
    """
    Keeps the top-k scored programs of a population.

    Args:
        population (list[dict]): Scored candidates as {"program", "score"}.

    Returns:
        list[dict]: The best TOP_K_SURVIVORS candidates, best first.
    """

    scorable = [entry for entry in population if entry["score"] is not None]
    scorable.sort(key=lambda entry: entry["score"], reverse=True)
    return scorable[:TOP_K_SURVIVORS]


### Deterministic Evaluator ###

def draft_evaluator(hypothesis, problem):
    """
    Derives the deterministic evaluator source for a constructive problem.

    The evaluator runs each candidate program on instances and returns a score
    (reached size, bound, violated-constraint count). Cached on first build per
    process to avoid re-prompting at every generation.

    Args:
        hypothesis (dict): The hypothesis record seeding the search.
        problem (dict): The parent problem row.

    Returns:
        str: Python source defining `evaluate(construct)` → float, or None when
            no well-defined evaluator can be derived (assumed limit, §9.6.1).
    """

    cache_key = hypothesis["id"]
    if cache_key in EVALUATOR_CACHE:
        return EVALUATOR_CACHE[cache_key]
    prompt = (
        f"Écris un évaluateur DÉTERMINISTE pour le problème d'Erdős "
        f"{problem['erdos_id']} : {problem['enonce']}\n"
        f"Hypothèse constructive visée : {hypothesis['enonce']}\n"
        f"Rends un JSON terminal strict : {{\"evaluator\": \"...\"}} où la "
        f"valeur est le source Python complet d'une fonction "
        f"`evaluate(construct)` qui exécute `construct(n)` sur des instances et "
        f"renvoie un score flottant (taille atteinte, borne, contraintes "
        f"violées en négatif). Si AUCUN évaluateur bien défini n'existe, rends "
        f"{{\"evaluator\": null}}."
    )
    run_result = runner.run_claude_headless(
        prompt, agent="hypothesis-prover",
        max_turns=config.MAX_TURNS_PER_INVOCATION)
    payload = parse_terminal_json(run_result.get("result", ""))
    evaluator_source = payload.get("evaluator")
    EVALUATOR_CACHE[cache_key] = evaluator_source
    return evaluator_source


EVALUATOR_CACHE = {}


def score_program(program_source, evaluator_source):
    """
    Scores one candidate program with the deterministic evaluator, sandboxed.

    Args:
        program_source (str): The candidate `construct(n)` source.
        evaluator_source (str): The `evaluate(construct)` source, or None.

    Returns:
        float: The evaluator score, or None on any failure/timeout.
    """

    if not evaluator_source:
        return None
    harness = (f"{program_source}\n\n{evaluator_source}\n\n"
               "import json\n"
               "print(json.dumps({\"score\": float(evaluate(construct))}))\n")
    result = run_sandboxed(harness)
    if result is None:
        return None
    try:
        return float(json.loads(result)["score"])
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None


def run_construction(program_source, evaluator_source):
    """
    Runs the winning program once to capture the constructed value.

    Args:
        program_source (str): The winning `construct(n)` source.
        evaluator_source (str): The evaluator source (kept for instance sizes).

    Returns:
        str: A JSON string of the construction on a default instance, or "".
    """

    harness = (f"{program_source}\n\n"
               "import json\n"
               "print(json.dumps({\"value\": construct(16)}, default=str))\n")
    result = run_sandboxed(harness)
    return result or ""


def run_sandboxed(python_source):
    """
    Executes Python source in a separate venv process with a hard timeout.

    Args:
        python_source (str): The complete script to execute.

    Returns:
        str: The stripped stdout on success, or None on failure/timeout.
    """

    script_handle, script_path = tempfile.mkstemp(suffix=".py")
    try:
        with os.fdopen(script_handle, mode="w", encoding="utf-8") as handle:
            handle.write(python_source)
        try:
            process = subprocess.run(
                [os.path.join(config.PROJECT_ROOT, ".venv", "bin", "python"),
                 script_path],
                capture_output=True, text=True,
                timeout=EVALUATOR_TIMEOUT_SECONDS)
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return None
        return process.stdout.strip() if process.returncode == 0 else None
    finally:
        os.remove(script_path)
