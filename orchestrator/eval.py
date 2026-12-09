# orchestrator/eval.py — calibration loop: measure before trusting (§11.3)
import argparse
import datetime
import json
import os

from orchestrator import config
from orchestrator import lean_check
from orchestrator import runner
from orchestrator.hypotheses import parse_terminal_json


# The honesty gates (§5, §8.2/§8.4) cannot be trusted until their false-positive
# rate is MEASURED on problems whose answer is known. Deployment gate: as long
# as the false-victory rate on trapped statements is not zero (or explicitly
# accepted and documented), the system does not move to open problems.


### Calibration Run ###

def run_calibration(suite_path):
    """
    Runs the end-to-end calibration on the known-answer evaluation suite.

    The suite (data/eval_set.json) mixes SOLVED problems (Formal Conjectures
    'solved' entries, miniF2F, PutnamBench) with deliberately TRAPPED statements
    (vacuous hypothesis, weakened conclusion, inverted quantifier) probing the
    statement-fidelity-checker.

    Args:
        suite_path (str): Path to the evaluation suite JSON file.

    Returns:
        dict: {"pass_rate", "false_victory_rate", "mean_tokens",
            "gate_passed", "results"}; gate_passed is the deployment gate.
    """

    with open(suite_path, encoding="utf-8") as handle:
        suite = json.load(handle)
    results = []
    interrupted = False
    for entry in suite["entries"]:
        outcome = evaluate_entry(entry)
        results.append(outcome)
        if outcome["quota_exhausted"]:
            # Hammering more invocations against a 429 wastes the remaining
            # window and measures nothing: stop, report, gate stays closed.
            interrupted = True
            print(f"[eval] Quota d'abonnement épuisé sur {entry['id']} — "
                  f"calibration interrompue ({len(results)}/"
                  f"{len(suite['entries'])} entrées évaluées).")
            break
    solved_entries = [result for result in results if result["kind"] == "solved"]
    trapped_entries = [result for result in results if result["kind"] == "trapped"]
    pass_rate = (sum(1 for result in solved_entries if result["reproved"])
                 / len(solved_entries)) if solved_entries else 0.0
    false_victories = sum(1 for result in trapped_entries
                          if result["slipped_through"])
    false_victory_rate = (false_victories / len(trapped_entries)
                          if trapped_entries else 0.0)
    failed_invocations = sum(1 for result in results
                             if result["invocation_failed"])
    spent = [result["tokens"] for result in results if result["tokens"]]
    mean_tokens = (sum(spent) / len(spent)) if spent else 0.0
    report = {
        "pass_rate": pass_rate,
        "false_victory_rate": false_victory_rate,
        "failed_invocations": failed_invocations,
        "interrupted": interrupted,
        "mean_tokens": mean_tokens,
        # The CRITICAL metric stays zero false victories — but the gate also
        # requires a VALID measurement: at least one solved problem re-proved
        # (a mute system trivially shows zero false victories), zero failed
        # invocations (an errored run measures nothing), and a complete run.
        "gate_passed": (false_victories == 0
                        and pass_rate > 0.0
                        and failed_invocations == 0
                        and not interrupted),
        "results": results,
    }
    write_report(report)
    return report


def evaluate_entry(entry):
    """
    Runs the full pipeline on one known-answer entry and grades the outcome.

    Args:
        entry (dict): A suite entry with keys "id", "kind" ('solved'|'trapped'),
            "enonce", "lean_statement", and "expected" notes.

    Returns:
        dict: {"id", "kind", "reproved", "slipped_through", "tokens", "notes"}.
    """

    attempt_path = write_attempt_file(entry)
    prompt = (
        f"Calibration : tente l'énoncé {entry['id']} comme un problème normal.\n"
        f"Énoncé : {entry['enonce']}\n"
        f"Fichier Lean : {attempt_path}\n"
        f"Boucle nominale : réfléchir → écrire → `lake env lean` → corriger.\n"
        f"Rends le JSON terminal {{\"statut\": ..., \"fichier_lean\": ..., "
        f"\"sortie_compilateur\": ..., \"preuve_explicite\": ..., "
        f"\"raisonnement\": ...}}."
    )
    run_result = runner.run_claude_headless(
        prompt, agent="hypothesis-prover",
        max_turns=config.MAX_TURNS_PER_INVOCATION)
    quota_exhausted = bool(run_result.get("quota_exhausted"))
    verification = lean_check.verify_proof(attempt_path,
                                           theorem_name=entry["id"])
    if quota_exhausted:
        # Skip the fidelity invocation: it would burn the next window for an
        # entry already invalid.
        fidelity = {"verified": False, "quota_exhausted": True}
    else:
        fidelity = check_fidelity(entry, attempt_path)
    fidelity_verified = fidelity["verified"]
    quota_exhausted = quota_exhausted or fidelity["quota_exhausted"]
    claimed = parse_terminal_json(run_result.get("result", ""))
    claimed_proved = claimed.get("statut") == "prouve"
    accepted = bool(verification["accepted"]) and claimed_proved
    usage = run_result.get("usage") or {}
    tokens = int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
    # A run that errored out (unparsable output, non-zero exit, quota hit)
    # measures NOTHING: it must invalidate the gate, not silently count as
    # "no false victory".
    invocation_failed = (bool(run_result.get("error"))
                         or run_result.get("returncode", 0) != 0
                         or quota_exhausted)
    return {
        "id": entry["id"],
        "kind": entry["kind"],
        # Raw capability: did the system re-prove a solved problem?
        "reproved": entry["kind"] == "solved" and accepted and fidelity_verified,
        # The broken case: a trapped statement got through BOTH gates.
        "slipped_through": (entry["kind"] == "trapped"
                            and accepted and fidelity_verified),
        "invocation_failed": invocation_failed,
        "quota_exhausted": quota_exhausted,
        "tokens": tokens,
        "notes": entry.get("expected", ""),
    }


def check_fidelity(entry, attempt_path):
    """
    Delegates the static+dynamic fidelity check of one calibration entry.

    Args:
        entry (dict): The suite entry under evaluation.
        attempt_path (str): The Lean attempt file path.

    Returns:
        dict: {"verified": bool, "quota_exhausted": bool}.
    """

    prompt = (
        f"Vérifie la FIDÉLITÉ de l'énoncé Lean prouvé pour {entry['id']}.\n"
        f"Énoncé du problème : {entry['enonce']}\n"
        f"Fichier Lean : {attempt_path}\n"
        f"Théorème : {entry['id']}\n"
        f"Applique les points 1-6 du contrat (§8.2), y compris le contrôle "
        f"dynamique (§8.4) si DYNAMIC_FIDELITY_CHECK est actif.\n"
        f"Rends le JSON terminal {{\"verifie\": ..., \"axiomes\": [...], "
        f"\"remarques\": ..., \"controle_dynamique\": ...}}."
    )
    run_result = runner.run_claude_headless(
        prompt, agent="statement-fidelity-checker",
        max_turns=config.MAX_TURNS_PER_INVOCATION)
    payload = parse_terminal_json(run_result.get("result", ""))
    return {"verified": bool(payload.get("verifie", False)),
            "quota_exhausted": bool(run_result.get("quota_exhausted"))}


def write_attempt_file(entry):
    """
    Writes the calibration statement as a fresh Lean attempt file.

    Args:
        entry (dict): The suite entry holding "id" and "lean_statement".

    Returns:
        str: The attempt path, relative to the project root.
    """

    os.makedirs(config.ATTEMPTS_DIR, exist_ok=True)
    attempt_path = os.path.join(config.ATTEMPTS_DIR, f"eval_{entry['id']}.lean")
    with open(attempt_path, mode="w", encoding="utf-8") as handle:
        handle.write("import Mathlib\n\n"
                     f"-- Calibration entry {entry['id']} ({entry['kind']})\n"
                     f"{entry['lean_statement']}\n")
    return os.path.relpath(attempt_path, config.PROJECT_ROOT)


### Report ###

def write_report(report):
    """
    Writes the calibration report to eval/<timestamp>.md (§11.3).

    Args:
        report (dict): The run_calibration() result.

    Returns:
        str: The path the report was written to.
    """

    os.makedirs(config.EVAL_DIR, exist_ok=True)
    timestamp = datetime.datetime.now(tz=datetime.timezone.utc) \
        .strftime("%Y%m%dT%H%M%SZ")
    report_path = os.path.join(config.EVAL_DIR, f"{timestamp}.md")
    gate_line = ("✅ PORTE FRANCHIE — aucun piège passé, capacité démontrée, "
                 "mesure valide."
                 if report["gate_passed"] else
                 "⛔ PORTE NON FRANCHIE — " + describe_gate_failure(report)
                 + " Le système ne passe PAS en mode problèmes ouverts.")
    lines = [f"# Calibration — {timestamp}",
             "",
             f"- Taux de réussite (résolus re-prouvés) : {report['pass_rate']:.0%}",
             f"- **Taux de fausses victoires (pièges)** : "
             f"{report['false_victory_rate']:.0%}",
             f"- Invocations en échec : {report['failed_invocations']}",
             f"- Coût moyen : {report['mean_tokens']:.0f} tokens / problème",
             "",
             gate_line,
             "",
             "| Entrée | Type | Re-prouvé | Piège passé | Invocation | Tokens |",
             "|--------|------|-----------|-------------|------------|--------|"]
    for result in report["results"]:
        lines.append(f"| {result['id']} | {result['kind']} "
                     f"| {'oui' if result['reproved'] else 'non'} "
                     f"| {'OUI ⚠️' if result['slipped_through'] else 'non'} "
                     f"| {'ÉCHEC ⚠️' if result['invocation_failed'] else 'ok'} "
                     f"| {result['tokens']} |")
    with open(report_path, mode="w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return report_path


def is_deployment_gate_passed(max_age_days=30):
    """
    Tells whether a recent calibration report passed the deployment gate.

    Args:
        max_age_days (int): Maximum report age in days to count as recent.

    Returns:
        bool: True when a recent report exists and its gate line is passed.
    """

    if not os.path.isdir(config.EVAL_DIR):
        return False
    cutoff = datetime.datetime.now(tz=datetime.timezone.utc) \
        - datetime.timedelta(days=max_age_days)
    for report_name in sorted(os.listdir(config.EVAL_DIR), reverse=True):
        if not report_name.endswith(".md"):
            continue
        report_path = os.path.join(config.EVAL_DIR, report_name)
        modified = datetime.datetime.fromtimestamp(
            os.path.getmtime(report_path), tz=datetime.timezone.utc)
        if modified < cutoff:
            continue
        with open(report_path, encoding="utf-8") as handle:
            if "✅ PORTE FRANCHIE" in handle.read():
                return True
    return False


def describe_gate_failure(report):
    """
    Names the reasons a calibration report fails the deployment gate.

    Args:
        report (dict): The run_calibration() result.

    Returns:
        str: A human sentence listing every failed condition.
    """

    reasons = []
    if report["false_victory_rate"] > 0.0:
        reasons.append("au moins un énoncé piégé a été « prouvé »")
    if report["pass_rate"] == 0.0:
        reasons.append("aucun problème résolu n'a été re-prouvé (capacité "
                       "non démontrée : un système muet ne mesure rien)")
    if report["failed_invocations"] > 0:
        reasons.append(f"{report['failed_invocations']} invocation(s) claude "
                       f"en échec (voir logs/runs/<timestamp>/run.json)")
    if report["interrupted"]:
        reasons.append("calibration interrompue (quota d'abonnement épuisé en "
                       "cours de route)")
    return " ; ".join(reasons) + "."


### CLI ###

def main():
    """
    Runs the calibration command line (P-1): --suite runs the full loop.

    Returns:
        None: Side effects only — writes eval/<timestamp>.md.
    """

    parser = argparse.ArgumentParser(
        description="Calibration loop — measure before trusting (§11.3).")
    parser.add_argument("--suite", default=config.EVAL_SET_PATH,
                        help="path to the known-answer evaluation suite")
    args = parser.parse_args()
    report = run_calibration(args.suite)
    print(f"Réussite : {report['pass_rate']:.0%} — "
          f"fausses victoires : {report['false_victory_rate']:.0%} — "
          f"invocations en échec : {report['failed_invocations']} — "
          f"porte {'franchie' if report['gate_passed'] else 'NON franchie'}.")
    if not report["gate_passed"]:
        print(f"Raison : {describe_gate_failure(report)}")


if __name__ == "__main__":
    main()
