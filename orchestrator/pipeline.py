# orchestrator/pipeline.py — phase orchestration (the global main, §14.1/§14.2)
import datetime

import requests

from orchestrator import config
from orchestrator import db
from orchestrator import litreview
from orchestrator import triage


### Freshness ###

def is_fresh(control_date_iso, ttl_days):
    """
    Tells whether a stored result is recent enough to skip recomputation.

    Args:
        control_date_iso (str): ISO 8601 date of the last control, or None.
        ttl_days (int): Maximum age in days before the result is considered stale.

    Returns:
        bool: True when a non-null date is within the TTL window.
    """

    if not control_date_iso:
        return False
    last = datetime.datetime.fromisoformat(control_date_iso)
    age = datetime.datetime.now(tz=last.tzinfo) - last
    return age.days < ttl_days


### Pipeline Phases ###

def run_pipeline():
    """
    Runs the analysis phases that are enabled and not already fresh.

    Each phase is gated by its RUN_* flag (skip when the engineer did it by hand)
    AND by a freshness check (skip when a recent result already exists). Nothing
    is recomputed unless FORCE_REFRESH is set, so a relaunch never repeats
    finished work (§14.2).

    Returns:
        None: Side effects only — populates and updates data/problems.db.
    """

    connection = db.connect()
    if config.RUN_SEED:
        # Idempotent upsert keyed by erdos_id (PRIMARY KEY): re-seeding never
        # duplicates rows nor clobbers verdicts/triage already stored.
        try:
            db.seed_problems(connection, force=config.FORCE_REFRESH)
        except requests.RequestException as error:
            # Anonymous GitHub API is rate-limited (60 req/h): warn and move on
            # with whatever the base already holds — later phases only read it.
            print(f"[pipeline] P0 amorçage sauté (réseau/GitHub) : {error}")
    if config.RUN_LITREVIEW:
        litreview.refresh_stale(connection, ttl_days=config.LITREVIEW_TTL_DAYS,
                                force=config.FORCE_REFRESH)
    if config.RUN_TRIAGE:
        triage.refresh_stale(connection, ttl_days=config.TRIAGE_TTL_DAYS,
                             force=config.FORCE_REFRESH)
    # Calibration (P-1) is run separately via orchestrator.eval; its deployment
    # gate (§11.3) stays mandatory and is unaffected by RUN_* skipping.


def set_manual_verdict(connection, erdos_id, verdict):
    """
    Records a prior-art verdict produced by the engineer, bypassing P1.

    Lets the costly automatic literature review (§5) be replaced by a hand-made
    one: the verdict is stamped with source 'manual' and a fresh control date,
    so the freshness check then skips P1 for this problem.

    Args:
        connection (sqlite3.Connection): An open DB connection.
        erdos_id (str): The problem id (e.g. "707").
        verdict (str): One of 'ouvert' | 'partiel' | 'resolu'.

    Returns:
        None: Side effects only — updates the problems row.
    """

    db.set_litreview_verdict(connection, erdos_id=erdos_id, verdict=verdict,
                             source="manual")


def is_attackable(problem):
    """
    Tells whether a problem may enter the proof phase at all.

    Honesty guardrail (§14.1): skipping a phase never weakens a gate. Cutting
    RUN_LITREVIEW does not open the prior-art door — without a 'ouvert' verdict
    (manual or cached), the problem does NOT reach the proof phase.

    Args:
        problem (dict): A problems-table row.

    Returns:
        bool: True only when verdict_litrev == 'ouvert'.
    """

    return problem.get("verdict_litrev") == "ouvert"


if __name__ == "__main__":
    run_pipeline()
