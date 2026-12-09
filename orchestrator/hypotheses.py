# orchestrator/hypotheses.py — hypothesis save files + session index (§6)
import contextlib
import datetime
import json
import os
import time

import jsonschema

from orchestrator import config


HYPOTHESIS_SCHEMA = {
    "type": "object",
    "required": ["id", "enonce", "statut", "parent", "enfants"],
    "properties": {
        "id": {"type": "string"},
        "enonce": {"type": "string"},
        "statut": {"enum": ["prouve", "refute", "non_resolu"]},
        "raisonnement": {"type": "string"},
        "preuve_explicite": {"type": "string"},
        "lien_lean": {"type": "string"},
        "sortie_compilateur": {"type": "string"},
        "parent": {"type": ["string", "null"]},
        "enfants": {"type": "array", "items": {"type": "string"}},
        "priorite": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "exploration": {"enum": ["actif", "differe"]},
        "gele": {"type": "boolean"},
        "decouverte": {
            "type": "object",
            "properties": {
                "kind": {"enum": ["none", "construction", "skeleton"]},
                "payload": {},
                "date": {"type": ["string", "null"]},
            },
        },
        "verif_fidelite": {
            "type": "object",
            "properties": {
                "verifie": {"type": "boolean"},
                "axiomes": {"type": "array", "items": {"type": "string"}},
                "remarques": {"type": "string"},
            },
        },
        "budget": {
            "type": "object",
            "properties": {
                "tokens": {"type": "integer"},
                "cout_usd": {"type": "number"},
                "tentatives_lean": {"type": "integer"},
                "turns": {"type": "integer"},
            },
        },
        "historique": {"type": "array"},
    },
}
LOCK_RETRY_SECONDS = 0.1
LOCK_TIMEOUT_SECONDS = 30.0
STATUS_LABELS = {"prouve": "✅ prouvé", "refute": "❌ réfuté",
                 "non_resolu": "🟡 non résolu"}


### File Locking ###

@contextlib.contextmanager
def state_lock(name="index"):
    """
    Holds an exclusive file lock to serialize concurrent state writes (§6.2).

    Several subagents may run in parallel (§11): every write to index.json or
    to a hypothesis file goes through this lock.

    Args:
        name (str): The lock name, mapped to state/<name>.lock.

    Returns:
        contextmanager: Yields once the lock is acquired; releases on exit.
    """

    os.makedirs(config.STATE_DIR, exist_ok=True)
    lock_path = os.path.join(config.STATE_DIR, f"{name}.lock")
    deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
    while True:
        try:
            descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            if time.monotonic() > deadline:
                raise TimeoutError(f"Could not acquire lock {lock_path}")
            time.sleep(LOCK_RETRY_SECONDS)
    try:
        yield
    finally:
        os.close(descriptor)
        os.remove(lock_path)


### Hypothesis Files ###

def hypothesis_path(hypothesis_id):
    """
    Builds the save-file path of a hypothesis.

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").

    Returns:
        str: The absolute path state/hypotheses/<H_id>.json.
    """

    safe_id = hypothesis_id.replace("/", "_")
    return os.path.join(config.HYPOTHESES_DIR, f"{safe_id}.json")


def new_hypothesis(hypothesis_id, enonce, parent=None, priority=0.5):
    """
    Builds a fresh hypothesis record following the imposed schema (§6.1).

    A leaf born below PRIORITY_DEFER_THRESHOLD starts deferred (§6.4).

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").
        enonce (str): The hypothesis statement, in natural language.
        parent (str): The parent hypothesis id, or None for the root.
        priority (float): The initial exploration priority in [0, 1].

    Returns:
        dict: A schema-valid hypothesis record, not yet persisted.
    """

    exploration = ("differe" if priority < config.PRIORITY_DEFER_THRESHOLD
                   else "actif")
    file_stem = hypothesis_id.replace(".", "_")
    record = {
        "id": hypothesis_id,
        "enonce": enonce,
        "statut": "non_resolu",
        "raisonnement": "",
        "preuve_explicite": "",
        "lien_lean": f"lean_project/ErdosLean/Attempts/{file_stem}.lean",
        "sortie_compilateur": "",
        "parent": parent,
        "enfants": [],
        "priorite": priority,
        "exploration": exploration,
        "gele": False,
        "decouverte": {"kind": "none", "payload": None, "date": None},
        "verif_fidelite": {"verifie": False, "axiomes": [], "remarques": ""},
        "budget": {"tokens": 0, "cout_usd": 0.0, "tentatives_lean": 0, "turns": 0},
        "historique": [{
            "date": now_iso(),
            "action": "creation",
            "session_id": None,
        }],
    }
    return record


def load_hypothesis(hypothesis_id):
    """
    Loads a hypothesis record from its save file.

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").

    Returns:
        dict: The parsed and schema-validated hypothesis record.
    """

    with open(hypothesis_path(hypothesis_id), encoding="utf-8") as handle:
        record = json.load(handle)
    jsonschema.validate(instance=record, schema=HYPOTHESIS_SCHEMA)
    return record


def save_hypothesis(record):
    """
    Persists a hypothesis record (schema-validated) and refreshes the index.

    Args:
        record (dict): The hypothesis record to persist.

    Returns:
        None: Side effects only — writes the file and updates index.json.
    """

    jsonschema.validate(instance=record, schema=HYPOTHESIS_SCHEMA)
    os.makedirs(config.HYPOTHESES_DIR, exist_ok=True)
    with state_lock(name="index"):
        with open(hypothesis_path(record["id"]), mode="w", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=2)
        update_index_entry(record)


def set_status(hypothesis_id, status, note=""):
    """
    Sets the status of a hypothesis with the strict three-state semantics (§6.1).

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").
        status (str): One of 'prouve' | 'refute' | 'non_resolu'.
        note (str): A short note appended to the history (blocking point, etc.).

    Returns:
        dict: The updated hypothesis record.
    """

    if status not in ("prouve", "refute", "non_resolu"):
        raise ValueError(f"Unknown status: {status!r}")
    record = load_hypothesis(hypothesis_id)
    record["statut"] = status
    record["historique"].append({
        "date": now_iso(),
        "action": f"statut → {status}",
        "note": note,
        "session_id": None,
    })
    save_hypothesis(record)
    return record


def derive_child(parent_id, child_enonce, priority=0.5):
    """
    Derives a new child hypothesis under a parent and persists both.

    Args:
        parent_id (str): The parent hypothesis id (e.g. "H1").
        child_enonce (str): The child statement, in natural language.
        priority (float): The initial exploration priority in [0, 1].

    Returns:
        dict: The newly created child hypothesis record.
    """

    parent = load_hypothesis(parent_id)
    child_rank = len(parent["enfants"]) + 1
    child_id = f"{parent_id}.{child_rank}"
    child = new_hypothesis(child_id, enonce=child_enonce, parent=parent_id,
                           priority=priority)
    parent["enfants"].append(child_id)
    parent["historique"].append({
        "date": now_iso(),
        "action": f"derivation → {child_id}",
        "session_id": None,
    })
    save_hypothesis(child)
    save_hypothesis(parent)
    return child


def apply_result(hypothesis_id, run_result, verification):
    """
    Applies a prover run + Lean verification to a hypothesis save file.

    Statuses obey the §6.1 invariants: `prouve` requires verification.accepted
    (fidelity is checked separately and may still hold it back), and a compile
    failure is NEVER a refutation — it leaves the status at `non_resolu`.

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").
        run_result (dict): The decoded `claude -p` JSON (result, usage, ...).
        verification (dict): The lean_check.verify_proof() report.

    Returns:
        dict: The updated hypothesis record.
    """

    record = load_hypothesis(hypothesis_id)
    reported = parse_terminal_json(run_result.get("result", ""))
    record["raisonnement"] = reported.get("raisonnement", record["raisonnement"])
    record["preuve_explicite"] = reported.get("preuve_explicite",
                                              record["preuve_explicite"])
    record["sortie_compilateur"] = verification.get("output", "")
    record["budget"]["tentatives_lean"] += 1
    usage = run_result.get("usage") or {}
    record["budget"]["tokens"] += int(usage.get("input_tokens", 0)) \
        + int(usage.get("output_tokens", 0))
    record["budget"]["turns"] += int(run_result.get("num_turns", 0) or 0)
    # total_cost_usd is an estimated token-equivalent under subscription (§10):
    # logged for information, never used as a stopping threshold.
    record["budget"]["cout_usd"] += float(run_result.get("total_cost_usd", 0.0) or 0.0)
    claimed_status = reported.get("statut", "non_resolu")
    if claimed_status == "prouve" and verification.get("accepted"):
        # Fidelity (§8.2/§8.4) is the second gate, applied by the orchestrator.
        record["statut"] = "prouve"
    elif claimed_status == "refute" and verification.get("accepted"):
        record["statut"] = "refute"
    else:
        record["statut"] = "non_resolu"
    record["historique"].append({
        "date": now_iso(),
        "action": f"tentative → {record['statut']}",
        "session_id": run_result.get("session_id"),
    })
    save_hypothesis(record)
    return record


def set_fidelity(hypothesis_id, verified, axioms, remarks):
    """
    Stores the statement-fidelity verdict of a hypothesis (§8.2).

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").
        verified (bool): True when the fidelity checker validated the statement.
        axioms (list[str]): The axioms reported by `#print axioms`.
        remarks (str): The checker remarks (kept even on success).

    Returns:
        dict: The updated hypothesis record.
    """

    record = load_hypothesis(hypothesis_id)
    record["verif_fidelite"] = {"verifie": bool(verified),
                                "axiomes": list(axioms),
                                "remarques": remarks}
    if not verified and record["statut"] == "prouve":
        # The anti-trivial gate holds back the proven status (§0.2).
        record["statut"] = "non_resolu"
        record["historique"].append({
            "date": now_iso(),
            "action": "fidelite → echec, statut ramené à non_resolu",
            "session_id": None,
        })
    save_hypothesis(record)
    return record


def set_discovery(hypothesis_id, kind, payload):
    """
    Caches a discovery result on the hypothesis file (§9.6, idempotence §14.2).

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").
        kind (str): 'construction' | 'skeleton' | 'none'.
        payload: The discovery payload handed to the prover, or None.

    Returns:
        dict: The updated hypothesis record.
    """

    record = load_hypothesis(hypothesis_id)
    record["decouverte"] = {"kind": kind, "payload": payload, "date": now_iso()}
    save_hypothesis(record)
    return record


def freeze(hypothesis_id, note):
    """
    Freezes a hypothesis after sterile attempts: no more automatic relaunch (§11.1).

    A frozen hypothesis stays `non_resolu` and is only woken by a manual
    relaunch.py, regardless of REEXPLORE_NON_RESOLU.

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").
        note (str): The blocking-point note stored in the history.

    Returns:
        dict: The updated hypothesis record.
    """

    record = load_hypothesis(hypothesis_id)
    record["gele"] = True
    record["historique"].append({
        "date": now_iso(),
        "action": "gel (tentatives steriles)",
        "note": note,
        "session_id": None,
    })
    save_hypothesis(record)
    return record


def unfreeze(hypothesis_id):
    """
    Unfreezes a hypothesis — only the manual relaunch path calls this (§11.1).

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").

    Returns:
        dict: The updated hypothesis record.
    """

    record = load_hypothesis(hypothesis_id)
    record["gele"] = False
    record["historique"].append({
        "date": now_iso(),
        "action": "degel (relaunch manuel)",
        "session_id": None,
    })
    save_hypothesis(record)
    return record


def get_theorem_name(hypothesis_id):
    """
    Derives the conventional Lean theorem name of a hypothesis.

    Args:
        hypothesis_id (str): The hypothesis id (e.g. "H1.2").

    Returns:
        str: The theorem name used in the Attempts file (e.g. "h1_2").
    """

    return hypothesis_id.lower().replace(".", "_")


### Session Index ###

def empty_index(problem_id, root_id="H1"):
    """
    Builds an empty session index for a fresh problem (§6.2).

    Args:
        problem_id (str): The Erdős problem id (e.g. "707").
        root_id (str): The id of the root hypothesis.

    Returns:
        dict: A minimal index structure ready to be persisted.
    """

    return {
        "probleme_id": problem_id,
        "racine": root_id,
        "derniere_session": now_iso(),
        "hypotheses": {},
        "budget_global": {"tokens": 0,
                          "plafond_tokens": config.GLOBAL_TOKEN_CEILING,
                          "cout_usd": 0.0},
    }


def load_index():
    """
    Loads state/index.json — the memory reread at every session start (§6.2).

    Returns:
        dict: The parsed index, or an empty shell when no index exists yet.
    """

    if not os.path.exists(config.INDEX_JSON_PATH):
        return empty_index(problem_id="?", root_id="H1")
    with open(config.INDEX_JSON_PATH, encoding="utf-8") as handle:
        return json.load(handle)


def save_index(index):
    """
    Persists the session index and regenerates its human view.

    Args:
        index (dict): The index structure to persist.

    Returns:
        None: Side effects only — writes index.json and INDEX.md.
    """

    os.makedirs(config.STATE_DIR, exist_ok=True)
    index["derniere_session"] = now_iso()
    with open(config.INDEX_JSON_PATH, mode="w", encoding="utf-8") as handle:
        json.dump(index, handle, ensure_ascii=False, indent=2)
    regenerate_index_markdown(index)


def update_index_entry(record):
    """
    Mirrors one hypothesis record into the machine index (caller holds the lock).

    Args:
        record (dict): The hypothesis record to mirror.

    Returns:
        None: Side effects only — rewrites index.json and INDEX.md.
    """

    if os.path.exists(config.INDEX_JSON_PATH):
        with open(config.INDEX_JSON_PATH, encoding="utf-8") as handle:
            index = json.load(handle)
    else:
        index = empty_index(problem_id="?", root_id=record["id"])
    index["hypotheses"][record["id"]] = {
        "statut": record["statut"],
        "parent": record["parent"],
        "enfants": record["enfants"],
        "tokens": record["budget"]["tokens"],
        "priorite": record["priorite"],
        "exploration": record["exploration"],
        "gele": record.get("gele", False),
    }
    index["budget_global"]["tokens"] = sum(
        entry["tokens"] for entry in index["hypotheses"].values())
    index["derniere_session"] = now_iso()
    with open(config.INDEX_JSON_PATH, mode="w", encoding="utf-8") as handle:
        json.dump(index, handle, ensure_ascii=False, indent=2)
    regenerate_index_markdown(index)


def regenerate_index_markdown(index=None):
    """
    Regenerates INDEX.md, the human view derived from index.json (§6.2).

    INDEX.md is never hand-edited: it is rebuilt from the machine index.

    Args:
        index (dict): The index to render, or None to reload it from disk.

    Returns:
        None: Side effects only — rewrites state/INDEX.md.
    """

    if index is None:
        index = load_index()
    lines = [f"# Erdős {index['probleme_id']} — index des hypothèses",
             "",
             f"- Dernière session : {index['derniere_session']}",
             f"- Budget global : {index['budget_global']['tokens']} tokens "
             f"(plafond {index['budget_global']['plafond_tokens']})",
             "",
             "| Hypothèse | Statut | Parent | Enfants | Tokens | Priorité | Exploration |",
             "|-----------|--------|--------|---------|--------|----------|-------------|"]
    for hypothesis_id in sorted(index["hypotheses"]):
        entry = index["hypotheses"][hypothesis_id]
        frozen_mark = " (gelée)" if entry.get("gele") else ""
        lines.append(
            f"| {hypothesis_id} | {STATUS_LABELS[entry['statut']]}{frozen_mark} "
            f"| {entry['parent'] or '—'} | {', '.join(entry['enfants']) or '—'} "
            f"| {entry['tokens']} | {entry['priorite']:.2f} "
            f"| {entry['exploration']} |")
    with open(config.INDEX_MD_PATH, mode="w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


### Helpers ###

def now_iso():
    """
    Builds the current UTC timestamp in ISO 8601.

    Returns:
        str: The current timestamp (e.g. "2026-06-10T12:00:00+00:00").
    """

    return datetime.datetime.now(tz=datetime.timezone.utc).isoformat()


def parse_terminal_json(text):
    """
    Extracts the strict terminal JSON object from a subagent reply.

    Args:
        text (str): The raw subagent output, expected to end with a JSON object.

    Returns:
        dict: The parsed terminal JSON, or an empty dict when none is found.
    """

    if not text:
        return {}
    decoder = json.JSONDecoder()
    # Scan from the last opening brace backwards: the contract is a terminal
    # JSON object alone on the last line, but we stay robust to trailing noise.
    for start in range(len(text) - 1, -1, -1):
        if text[start] != "{":
            continue
        try:
            parsed, _ = decoder.raw_decode(text[start:])
            return parsed
        except json.JSONDecodeError:
            continue
    return {}
