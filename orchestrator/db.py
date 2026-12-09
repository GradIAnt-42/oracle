# orchestrator/db.py — SQLite access to the candidate problems base (§4)
import argparse
import datetime
import json
import os
import re
import sqlite3

import requests

from orchestrator import config


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS problems (
  erdos_id            TEXT PRIMARY KEY,         -- ex. "707"
  enonce              TEXT NOT NULL,            -- énoncé en langage naturel
  enonce_lean_seed    TEXT,                     -- formalisation Formal Conjectures si dispo
  formal_conj_path    TEXT,                     -- ex. FormalConjectures/ErdosProblems/707.lean
  statut_source       TEXT,                     -- statut affiché (erdosproblems.com / category tag)
  verdict_litrev      TEXT,                     -- 'ouvert' | 'partiel' | 'resolu' | NULL (non contrôlé)
  references_json     TEXT,                     -- JSON: papiers trouvés (titre, auteurs, année, lien, phrase)
  date_dernier_controle TEXT,                   -- ISO 8601
  tentative_en_cours  INTEGER DEFAULT 0,        -- 0/1
  triage_type         TEXT,                     -- 'constructif' | 'structurel' | 'mixte' | 'indetermine' (§5.4)
  triage_maturite     REAL,                     -- score d'attaquabilité estimé dans [0,1] (§5.4)
  triage_remarques    TEXT,                     -- justification courte du triage
  triage_date         TEXT,                     -- ISO 8601 du dernier triage
  ams_class           TEXT                      -- ex. "AMS 11" depuis l'annotation Formal Conjectures
);
"""
FORMAL_CONJECTURES_RAW_BASE = (
    "https://raw.githubusercontent.com/google-deepmind/formal-conjectures/main/"
    "FormalConjectures/ErdosProblems"
)
FORMAL_CONJECTURES_API_DIR = (
    "https://api.github.com/repos/google-deepmind/formal-conjectures/contents/"
    "FormalConjectures/ErdosProblems"
)
ERDOSPROBLEMS_PAGE = "https://www.erdosproblems.com/{erdos_id}"


### Connection ###

def connect(db_path=None):
    """
    Opens (and initializes if needed) the candidate problems database.

    Args:
        db_path (str): Path to the SQLite file, or None for the configured one.

    Returns:
        sqlite3.Connection: An open connection with dict-like row access.
    """

    resolved_path = db_path or config.DB_PATH
    os.makedirs(os.path.dirname(resolved_path), exist_ok=True)
    connection = sqlite3.connect(resolved_path)
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA_SQL)
    connection.commit()
    return connection


### Candidate Selection ###

def get_attackable_problems(con):
    """
    Retrieves the problems that are actually attackable: open and free of prior art.

    Args:
        con (sqlite3.Connection): An open connection to data/problems.db.

    Returns:
        list[dict]: One dict per row, oldest control date first.
    """

    cur = con.execute(
        "SELECT * FROM problems WHERE verdict_litrev = 'ouvert' "
        "AND tentative_en_cours = 0 ORDER BY date_dernier_controle"
    )
    return [dict(row) for row in cur.fetchall()]


def get_problem(con, erdos_id):
    """
    Retrieves a single problem row by its Erdős id.

    Args:
        con (sqlite3.Connection): An open connection to data/problems.db.
        erdos_id (str): The problem id (e.g. "707").

    Returns:
        dict: The problem row, or None when the id is unknown.
    """

    cur = con.execute("SELECT * FROM problems WHERE erdos_id = ?", (erdos_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def list_problems_missing_verdict(con, ttl_days):
    """
    Lists the problems whose literature verdict is missing or stale.

    Args:
        con (sqlite3.Connection): An open connection to data/problems.db.
        ttl_days (int): Maximum verdict age in days before it is stale.

    Returns:
        list[dict]: Problem rows needing a (re-)review, oldest first.
    """

    cutoff = (datetime.datetime.now(tz=datetime.timezone.utc)
              - datetime.timedelta(days=ttl_days)).isoformat()
    cur = con.execute(
        "SELECT * FROM problems WHERE verdict_litrev IS NULL "
        "OR date_dernier_controle IS NULL OR date_dernier_controle < ? "
        "ORDER BY date_dernier_controle",
        (cutoff,))
    return [dict(row) for row in cur.fetchall()]


def list_problems_missing_triage(con, ttl_days):
    """
    Lists the OPEN problems whose triage is missing or stale (§5.4).

    Args:
        con (sqlite3.Connection): An open connection to data/problems.db.
        ttl_days (int): Maximum triage age in days before it is stale.

    Returns:
        list[dict]: Open problem rows needing a (re-)triage.
    """

    cutoff = (datetime.datetime.now(tz=datetime.timezone.utc)
              - datetime.timedelta(days=ttl_days)).isoformat()
    cur = con.execute(
        "SELECT * FROM problems WHERE verdict_litrev = 'ouvert' "
        "AND (triage_type IS NULL OR triage_date IS NULL OR triage_date < ?)",
        (cutoff,))
    return [dict(row) for row in cur.fetchall()]


### Writes ###

def set_litreview_verdict(con, erdos_id, verdict, source="auto", papers=None):
    """
    Stores a prior-art verdict (and its papers) for a problem.

    Args:
        con (sqlite3.Connection): An open connection to data/problems.db.
        erdos_id (str): The problem id (e.g. "707").
        verdict (str): One of 'ouvert' | 'partiel' | 'resolu'.
        source (str): 'auto' for the lit-reviewer subagent, 'manual' otherwise.
        papers (list[dict]): Prior-art papers, or None when verdict is open.

    Returns:
        None: Side effects only — updates the problems row.
    """

    if verdict not in ("ouvert", "partiel", "resolu"):
        raise ValueError(f"Unknown verdict: {verdict!r}")
    references_payload = json.dumps({"source": source, "papers": papers or []},
                                    ensure_ascii=False)
    control_date = datetime.datetime.now(tz=datetime.timezone.utc).isoformat()
    con.execute(
        "UPDATE problems SET verdict_litrev = ?, references_json = ?, "
        "date_dernier_controle = ? WHERE erdos_id = ?",
        (verdict, references_payload, control_date, erdos_id))
    con.commit()


def set_triage(con, erdos_id, triage_type, maturity, remarks):
    """
    Stores the type + maturity triage of an open problem (§5.4).

    Args:
        con (sqlite3.Connection): An open connection to data/problems.db.
        erdos_id (str): The problem id (e.g. "707").
        triage_type (str): 'constructif' | 'structurel' | 'mixte' | 'indetermine'.
        maturity (float): Estimated attackability score in [0, 1].
        remarks (str): Short justification of the triage.

    Returns:
        None: Side effects only — updates the problems row.
    """

    triage_date = datetime.datetime.now(tz=datetime.timezone.utc).isoformat()
    con.execute(
        "UPDATE problems SET triage_type = ?, triage_maturite = ?, "
        "triage_remarques = ?, triage_date = ? WHERE erdos_id = ?",
        (triage_type, maturity, remarks, triage_date, erdos_id))
    con.commit()


def set_attempt_in_progress(con, erdos_id, in_progress):
    """
    Marks whether an attempt is currently running on a problem.

    Args:
        con (sqlite3.Connection): An open connection to data/problems.db.
        erdos_id (str): The problem id (e.g. "707").
        in_progress (bool): True when an orchestrator session owns the problem.

    Returns:
        None: Side effects only — updates the problems row.
    """

    con.execute("UPDATE problems SET tentative_en_cours = ? WHERE erdos_id = ?",
                (1 if in_progress else 0, erdos_id))
    con.commit()


### Seeding (P0) ###

def add_problem(con, erdos_id, enonce, fetch_seed=False):
    """
    Inserts one problem by hand, optionally fetching its Formal Conjectures seed.

    Lets the engineer target a single problem (e.g. Erdős 242) without running
    the full --seed sweep, which is bound by the anonymous GitHub rate limit.

    Args:
        con (sqlite3.Connection): An open connection to data/problems.db.
        erdos_id (str): The problem id (e.g. "242").
        enonce (str): The problem statement, in natural language.
        fetch_seed (bool): When True, download and parse the Formal Conjectures
            file of this problem to fill the Lean seed fields.

    Returns:
        dict: The inserted (or already present) problem row.
    """

    entry = {"erdos_id": erdos_id, "enonce": enonce}
    if fetch_seed:
        response = requests.get(f"{FORMAL_CONJECTURES_RAW_BASE}/{erdos_id}.lean",
                                timeout=60)
        if response.status_code == 200:
            entry = parse_formal_conjectures_file(erdos_id, response.text)
            # The hand-written statement wins over the docstring extraction.
            entry["enonce"] = enonce
    upsert_problem(con, entry)
    con.commit()
    return get_problem(con, erdos_id)


def seed_problems(con, force=False):
    """
    Seeds the base from Formal Conjectures, then cross-checks erdosproblems.com.

    Idempotent upsert keyed by erdos_id (PRIMARY KEY): re-seeding never
    duplicates rows nor clobbers verdicts/triage already stored. Solved entries
    (`@[category research solved]`) are excluded outright (§4.2).

    Args:
        con (sqlite3.Connection): An open connection to data/problems.db.
        force (bool): When True, refresh enonce/seed fields of existing rows too.

    Returns:
        int: The number of rows inserted or refreshed.
    """

    touched_rows = 0
    for entry in fetch_formal_conjectures_entries():
        if entry["statut_source"] == "solved":
            # Already solved upstream: excluded from the pool outright (§4.2).
            continue
        touched_rows += upsert_problem(con, entry, force=force)
    con.commit()
    return touched_rows


def upsert_problem(con, entry, force=False):
    """
    Inserts a problem row, or refreshes its seed fields when forced.

    Args:
        con (sqlite3.Connection): An open connection to data/problems.db.
        entry (dict): Seed fields (erdos_id, enonce, enonce_lean_seed,
            formal_conj_path, statut_source, ams_class).
        force (bool): When True, overwrite seed fields of an existing row
            (verdicts and triage are NEVER clobbered).

    Returns:
        int: 1 when a row was inserted or refreshed, else 0.
    """

    existing = get_problem(con, entry["erdos_id"])
    if existing is None:
        con.execute(
            "INSERT INTO problems (erdos_id, enonce, enonce_lean_seed, "
            "formal_conj_path, statut_source, ams_class) VALUES (?, ?, ?, ?, ?, ?)",
            (entry["erdos_id"], entry["enonce"], entry.get("enonce_lean_seed"),
             entry.get("formal_conj_path"), entry.get("statut_source"),
             entry.get("ams_class")))
        return 1
    if force:
        con.execute(
            "UPDATE problems SET enonce = ?, enonce_lean_seed = ?, "
            "formal_conj_path = ?, statut_source = ?, ams_class = ? "
            "WHERE erdos_id = ?",
            (entry["enonce"], entry.get("enonce_lean_seed"),
             entry.get("formal_conj_path"), entry.get("statut_source"),
             entry.get("ams_class"), entry["erdos_id"]))
        return 1
    return 0


def fetch_formal_conjectures_entries():
    """
    Fetches and parses the Formal Conjectures Erdős files from GitHub.

    Returns:
        list[dict]: One seed entry per problem file, with the annotations
            (@[category ...], AMS class) and the Lean statement extracted.
    """

    listing = requests.get(FORMAL_CONJECTURES_API_DIR, timeout=60)
    listing.raise_for_status()
    entries = []
    for item in listing.json():
        file_name = item.get("name", "")
        match = re.match(r"^(\d+)\.lean$", file_name)
        if not match:
            continue
        erdos_id = match.group(1)
        source = requests.get(f"{FORMAL_CONJECTURES_RAW_BASE}/{file_name}",
                              timeout=60)
        source.raise_for_status()
        entries.append(parse_formal_conjectures_file(erdos_id, source.text))
    return entries


def parse_formal_conjectures_file(erdos_id, lean_source):
    """
    Extracts the seed fields from one Formal Conjectures Lean file.

    The `answer(sorry)` motif and `theorem … := by sorry` mark a statement
    formalized WITHOUT proof — exactly the wanted starting point (§4.2).

    Args:
        erdos_id (str): The problem id derived from the file name.
        lean_source (str): The raw Lean source of the file.

    Returns:
        dict: Seed fields (erdos_id, enonce, enonce_lean_seed,
            formal_conj_path, statut_source, ams_class).
    """

    category_match = re.search(r"@\[category\s+research\s+(open|solved)", lean_source)
    statut_source = category_match.group(1) if category_match else "unknown"
    ams_match = re.search(r"AMS\s+(\d+)", lean_source)
    ams_class = f"AMS {ams_match.group(1)}" if ams_match else None
    # The natural-language statement is conventionally held in the module
    # docstring / leading comments of the file.
    doc_match = re.search(r"/--(.*?)-/", lean_source, flags=re.DOTALL)
    enonce = (doc_match.group(1).strip() if doc_match
              else f"Erdős problem {erdos_id} (see erdosproblems.com/{erdos_id})")
    return {
        "erdos_id": erdos_id,
        "enonce": enonce,
        "enonce_lean_seed": lean_source,
        "formal_conj_path": f"FormalConjectures/ErdosProblems/{erdos_id}.lean",
        "statut_source": statut_source,
        "ams_class": ams_class,
    }


def fetch_erdosproblems_page(erdos_id):
    """
    Fetches the erdosproblems.com page of a problem for cross-checking.

    Args:
        erdos_id (str): The problem id (e.g. "707").

    Returns:
        str: The raw HTML of the page, or an empty string on failure.
    """

    try:
        response = requests.get(ERDOSPROBLEMS_PAGE.format(erdos_id=erdos_id),
                                timeout=60)
        response.raise_for_status()
        return response.text
    except requests.RequestException:
        return ""


### CLI ###

def main():
    """
    Runs the db command line: --seed populates the base (P0).

    Returns:
        None: Side effects only — populates data/problems.db.
    """

    parser = argparse.ArgumentParser(description="Candidate problems DB (P0).")
    parser.add_argument("--seed", action="store_true",
                        help="seed from Formal Conjectures + erdosproblems.com")
    parser.add_argument("--force", action="store_true",
                        help="refresh seed fields of existing rows too")
    parser.add_argument("--add", dest="erdos_id",
                        help="insert ONE problem by hand (e.g. --add 242)")
    parser.add_argument("--enonce",
                        help="natural-language statement for --add")
    parser.add_argument("--fetch-seed", action="store_true",
                        help="with --add: download the Formal Conjectures seed")
    args = parser.parse_args()
    connection = connect()
    if args.erdos_id:
        if not args.enonce:
            parser.error("--add requires --enonce")
        try:
            row = add_problem(connection, erdos_id=args.erdos_id,
                              enonce=args.enonce, fetch_seed=args.fetch_seed)
        except requests.RequestException as error:
            print(f"Ajout impossible (réseau/GitHub) : {error}")
            raise SystemExit(1)
        seed_state = "avec graine Lean" if row.get("enonce_lean_seed") else "sans graine"
        print(f"Problème {args.erdos_id} en base ({seed_state}).")
    elif args.seed:
        try:
            touched_rows = seed_problems(connection, force=args.force)
        except requests.RequestException as error:
            # Anonymous GitHub API is rate-limited (60 req/h): fail with an
            # actionable message instead of a raw traceback.
            print(f"Amorçage impossible (réseau/GitHub) : {error}\n"
                  f"Réessayez plus tard — l'API GitHub anonyme est limitée à "
                  f"60 requêtes/heure.")
            raise SystemExit(1)
        print(f"Amorçage terminé : {touched_rows} ligne(s) insérée(s)/rafraîchie(s).")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
