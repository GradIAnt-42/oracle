# orchestrator/triage.py — attackability triage: type + maturity (§5.4)
import argparse

import jsonschema

from orchestrator import config
from orchestrator import db
from orchestrator import runner
from orchestrator.hypotheses import parse_terminal_json


TRIAGE_SCHEMA = {
    "type": "object",
    "required": ["type", "maturite", "remarques"],
    "properties": {
        "type": {"enum": ["constructif", "structurel", "mixte", "indetermine"]},
        "maturite": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "remarques": {"type": "string"},
    },
}
NEUTRAL_MATURITY = 0.5


### Attackability Triage ###

def get_prioritized_problems(con):
    """
    Orders attackable problems so heavy compute targets the mature ones first.

    Unlike the prior-art gate (§5.3), triage never excludes a problem: a low
    maturity score only sends it to the back of the queue and to a sober compute
    budget, so the search still reaches it once the promising ones are spent.

    Args:
        con (sqlite3.Connection): An open connection to data/problems.db.

    Returns:
        list[dict]: Attackable problems, highest triage_maturite first.
    """

    cur = con.execute(
        "SELECT * FROM problems WHERE verdict_litrev = 'ouvert' "
        "AND tentative_en_cours = 0 "
        "ORDER BY triage_maturite DESC, date_dernier_controle"
    )
    return [dict(row) for row in cur.fetchall()]


def is_mature_enough(problem):
    """
    Tells whether a problem clears the maturity bar for heavy compute.

    Args:
        problem (dict): A problems-table row, including triage_maturite.

    Returns:
        bool: True when triage_maturite reaches the configured threshold.
    """

    maturity = problem["triage_maturite"] or 0.0
    return maturity >= config.TRIAGE_MATURITY_THRESHOLD


def get_effective_maturity(problem):
    """
    Reads the maturity to use for allocation, honoring the USE_TRIAGE flag.

    With USE_TRIAGE=False, every problem is treated at NEUTRAL maturity — the
    historical behavior (§5.4).

    Args:
        problem (dict): A problems-table row, including triage_maturite.

    Returns:
        float: The maturity score used for compute allocation.
    """

    if not config.USE_TRIAGE:
        return NEUTRAL_MATURITY
    return problem.get("triage_maturite") or NEUTRAL_MATURITY


### Triage Piloting ###

def refresh_stale(connection, ttl_days, force=False):
    """
    (Re-)triages the open problems with missing or stale triage data (P1.5).

    Args:
        connection (sqlite3.Connection): An open connection to data/problems.db.
        ttl_days (int): Maximum triage age in days before re-triage.
        force (bool): When True, re-triage every open problem.

    Returns:
        int: The number of triages (re-)written.
    """

    if force:
        targets = [dict(row) for row in connection.execute(
            "SELECT * FROM problems WHERE verdict_litrev = 'ouvert'").fetchall()]
    else:
        targets = db.list_problems_missing_triage(connection, ttl_days=ttl_days)
    written_count = 0
    for problem in targets:
        if triage_problem(connection, problem):
            written_count += 1
    return written_count


def triage_problem(connection, problem):
    """
    Delegates one open problem to the problem-triager and stores the result.

    The triage JSON is parsed and schema-validated before any DB write, like
    the literature verdict (§5.4): an unparsable triage is a failure to relaunch,
    never a silent default value.

    Args:
        connection (sqlite3.Connection): An open connection to data/problems.db.
        problem (dict): The open problem row to triage.

    Returns:
        bool: True when a valid triage was parsed and stored.
    """

    prompt = build_triage_prompt(problem)
    run_result = runner.run_claude_headless(
        prompt, agent="problem-triager",
        max_turns=config.MAX_TURNS_PER_INVOCATION)
    payload = parse_terminal_json(run_result.get("result", ""))
    try:
        jsonschema.validate(instance=payload, schema=TRIAGE_SCHEMA)
    except jsonschema.ValidationError:
        print(f"[triage] Erdős {problem['erdos_id']} : JSON non valide — "
              f"échec du triage, à relancer.")
        return False
    db.set_triage(connection,
                  erdos_id=problem["erdos_id"],
                  triage_type=payload["type"],
                  maturity=payload["maturite"],
                  remarks=payload["remarques"])
    return True


def build_triage_prompt(problem):
    """
    Builds the prompt handed to the problem-triager subagent.

    Args:
        problem (dict): The open problem row to triage.

    Returns:
        str: The French prompt (model-facing content stays in French, §7.5).
    """

    seed_hint = ("présente" if problem.get("enonce_lean_seed") else "absente")
    return (
        f"Triage d'attaquabilité du problème d'Erdős {problem['erdos_id']} "
        f"(verdict de littérature : ouvert).\n"
        f"Énoncé : {problem['enonce']}\n"
        f"Graine Formal Conjectures : {seed_hint} "
        f"({problem.get('formal_conj_path') or 'aucun chemin'})\n"
        f"Rapport de revue : litreview/{problem['erdos_id']}.md\n"
        f"Rends le JSON terminal strict "
        f"{{\"type\": ..., \"maturite\": ..., \"remarques\": ...}}."
    )


### CLI ###

def main():
    """
    Runs the triage command line (P1.5): --refresh re-triages stale problems.

    Returns:
        None: Side effects only — updates data/problems.db.
    """

    parser = argparse.ArgumentParser(description="Attackability triage (P1.5).")
    parser.add_argument("--refresh", action="store_true",
                        help="triage open problems with missing/stale data")
    parser.add_argument("--set", dest="erdos_id",
                        help="record a manual triage for this problem id")
    parser.add_argument("--type", dest="triage_type",
                        choices=["constructif", "structurel", "mixte", "indetermine"])
    parser.add_argument("--maturite", type=float)
    parser.add_argument("--remarques", default="")
    args = parser.parse_args()
    connection = db.connect()
    if args.erdos_id:
        if not args.triage_type or args.maturite is None:
            parser.error("--set requires --type and --maturite")
        db.set_triage(connection, erdos_id=args.erdos_id,
                      triage_type=args.triage_type, maturity=args.maturite,
                      remarks=args.remarques)
        print(f"Triage manuel enregistré : Erdős {args.erdos_id} → "
              f"{args.triage_type}, maturité {args.maturite}.")
    elif args.refresh:
        written_count = refresh_stale(connection,
                                      ttl_days=config.TRIAGE_TTL_DAYS,
                                      force=config.FORCE_REFRESH)
        print(f"Triage terminé : {written_count} problème(s) classé(s).")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
