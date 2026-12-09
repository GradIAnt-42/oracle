# orchestrator/litreview.py — automatic literature review piloting (§5)
import argparse
import json
import os

import jsonschema

from orchestrator import config
from orchestrator import db
from orchestrator import runner


VERDICT_SCHEMA = {
    "type": "object",
    "required": ["verdict", "papers"],
    "properties": {
        "verdict": {"enum": ["ouvert", "partiel", "resolu"]},
        "papers": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["titre"],
                "properties": {
                    "titre": {"type": "string"},
                    "auteurs": {"type": "string"},
                    "annee": {"type": ["integer", "string"]},
                    "lien": {"type": "string"},
                    "phrase": {"type": "string"},
                },
            },
        },
    },
}


### Review Piloting ###

def refresh_stale(connection, ttl_days, force=False):
    """
    (Re-)runs the literature review on problems with missing or stale verdicts.

    The verdict is a GATE (§5.3): only 'ouvert' lets a problem reach the proof
    phase, and a found result is never presented as a discovery.

    Args:
        connection (sqlite3.Connection): An open connection to data/problems.db.
        ttl_days (int): Maximum verdict age in days before re-review.
        force (bool): When True, re-review every problem regardless of freshness.

    Returns:
        int: The number of verdicts (re-)written.
    """

    if force:
        targets = [dict(row) for row in
                   connection.execute("SELECT * FROM problems").fetchall()]
    else:
        targets = db.list_problems_missing_verdict(connection, ttl_days=ttl_days)
    written_count = 0
    for problem in targets:
        if review_problem(connection, problem):
            written_count += 1
    return written_count


def review_problem(connection, problem):
    """
    Delegates one problem to the lit-reviewer subagent and stores the verdict.

    The LLM verdict is FRAMED (§5.3): a strict terminal JSON is required,
    parsed and schema-validated before any DB write. An unparsable verdict is
    a control failure (no write, to be relaunched) — never a silent 'ouvert'.

    Args:
        connection (sqlite3.Connection): An open connection to data/problems.db.
        problem (dict): The problem row to review.

    Returns:
        bool: True when a valid verdict was parsed and stored.
    """

    prompt = build_review_prompt(problem)
    run_result = runner.run_claude_headless(
        prompt, agent="lit-reviewer",
        max_turns=config.MAX_TURNS_PER_INVOCATION)
    raw_output = run_result.get("result", "")
    verdict_payload = extract_valid_verdict(raw_output)
    if verdict_payload is None:
        print(f"[litreview] Erdős {problem['erdos_id']} : verdict non parsable — "
              f"échec du contrôle, à relancer.")
        return False
    write_report(problem["erdos_id"], raw_output)
    db.set_litreview_verdict(connection,
                             erdos_id=problem["erdos_id"],
                             verdict=verdict_payload["verdict"],
                             source="auto",
                             papers=verdict_payload["papers"])
    return True


def build_review_prompt(problem):
    """
    Builds the prompt handed to the lit-reviewer subagent.

    Args:
        problem (dict): The problem row to review.

    Returns:
        str: The French prompt (model-facing content stays in French, §7.5).
    """

    return (
        f"Revue de littérature automatique du problème d'Erdős {problem['erdos_id']}.\n"
        f"Énoncé : {problem['enonce']}\n"
        f"Statut affiché par la source : {problem.get('statut_source') or 'inconnu'}\n"
        f"Interroge les sources du §5.1 (erdosproblems.com/{problem['erdos_id']}, "
        f"Exa/WebSearch, wiki Tao, arXiv), produis le rapport Markdown du §5.2 "
        f"PUIS le JSON terminal strict {{\"verdict\": ..., \"papers\": [...]}}."
    )


def extract_valid_verdict(raw_output):
    """
    Extracts and validates the strict terminal verdict JSON (§5.3).

    Args:
        raw_output (str): The raw subagent output.

    Returns:
        dict: The validated {"verdict", "papers"} payload, or None on failure.
    """

    # Deferred import: avoids a hypotheses<->litreview import cycle
    from orchestrator.hypotheses import parse_terminal_json

    payload = parse_terminal_json(raw_output)
    try:
        jsonschema.validate(instance=payload, schema=VERDICT_SCHEMA)
    except jsonschema.ValidationError:
        return None
    return payload


def write_report(erdos_id, markdown_report):
    """
    Writes the human review report to litreview/<erdos_id>.md (§5.2).

    Args:
        erdos_id (str): The problem id (e.g. "707").
        markdown_report (str): The full Markdown report produced by the agent.

    Returns:
        str: The path the report was written to.
    """

    os.makedirs(config.LITREVIEW_DIR, exist_ok=True)
    report_path = os.path.join(config.LITREVIEW_DIR, f"{erdos_id}.md")
    with open(report_path, mode="w", encoding="utf-8") as handle:
        handle.write(markdown_report)
    return report_path


### CLI ###

def main():
    """
    Runs the litreview command line (P1): --refresh or --set manual verdicts.

    Returns:
        None: Side effects only — updates data/problems.db and litreview/.
    """

    parser = argparse.ArgumentParser(description="Automatic literature review (P1).")
    parser.add_argument("--refresh", action="store_true",
                        help="review problems with missing/stale verdicts")
    parser.add_argument("--set", dest="erdos_id",
                        help="record a manual verdict for this problem id")
    parser.add_argument("--verdict", choices=["ouvert", "partiel", "resolu"])
    parser.add_argument("--source", default="manual")
    args = parser.parse_args()
    connection = db.connect()
    if args.erdos_id:
        if not args.verdict:
            parser.error("--set requires --verdict")
        db.set_litreview_verdict(connection, erdos_id=args.erdos_id,
                                 verdict=args.verdict, source=args.source)
        print(f"Verdict manuel enregistré : Erdős {args.erdos_id} → {args.verdict}.")
    elif args.refresh:
        written_count = refresh_stale(connection,
                                      ttl_days=config.LITREVIEW_TTL_DAYS,
                                      force=config.FORCE_REFRESH)
        print(f"Revue terminée : {written_count} verdict(s) écrit(s).")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
