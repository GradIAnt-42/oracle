# orchestrator/lean_server.py — thin client to the interactive Lean server (§9.2)
import json
import subprocess

from orchestrator import config
from orchestrator import lean_check


SERVER_PROBE_TIMEOUT_SECONDS = 20


### Server Availability ###

def is_server_available():
    """
    Tells whether the interactive Lean server can be used right now.

    Returns:
        bool: True when USE_LEAN_SERVER is on and the MCP server responds.
    """

    if not config.USE_LEAN_SERVER:
        return False
    try:
        probe = subprocess.run(["uvx", "lean-lsp-mcp", "--help"],
                               capture_output=True, text=True,
                               timeout=SERVER_PROBE_TIMEOUT_SECONDS)
        return probe.returncode == 0
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


### Proof State Dialogue ###

def get_goal_state(lean_file_path, line, column):
    """
    Retrieves the proof goal at a position, falling back to plain compilation.

    The interactive server lets the prover reason ON GOALS instead of parsing
    stderr; when it is off or unreachable, the automatic fallback is the plain
    `lake env lean` compile of the file (§9.2). Final acceptance authority stays
    with lean_check.verify_proof in every case.

    Args:
        lean_file_path (str): Path to the .lean file under inspection.
        line (int): The 1-based line of the inspection point.
        column (int): The 0-based column of the inspection point.

    Returns:
        dict: {"source": "server"|"fallback", "goal": str|None, "output": str}.
    """

    if is_server_available():
        response = query_server(method="goal",
                                params={"file": lean_file_path,
                                        "line": line, "column": column})
        if response is not None:
            return {"source": "server",
                    "goal": response.get("goal"),
                    "output": json.dumps(response, ensure_ascii=False)}
    # Automatic fallback: a full-file compile, coarse but always available.
    result = lean_check.run_lean(["lake", "env", "lean", lean_file_path],
                                 cwd="lean_project")
    return {"source": "fallback", "goal": None,
            "output": result.stdout + result.stderr}


def get_diagnostics(lean_file_path):
    """
    Retrieves structured diagnostics for a file, with the same fallback.

    Args:
        lean_file_path (str): Path to the .lean file under inspection.

    Returns:
        dict: {"source": "server"|"fallback", "diagnostics": list, "output": str}.
    """

    if is_server_available():
        response = query_server(method="diagnostics",
                                params={"file": lean_file_path})
        if response is not None:
            return {"source": "server",
                    "diagnostics": response.get("diagnostics", []),
                    "output": json.dumps(response, ensure_ascii=False)}
    result = lean_check.run_lean(["lake", "env", "lean", lean_file_path],
                                 cwd="lean_project")
    return {"source": "fallback", "diagnostics": [],
            "output": result.stdout + result.stderr}


def search_theorems_by_type(type_query, top_k=16):
    """
    Searches theorems by type through the server (retriever complement, §8.5).

    Args:
        type_query (str): The Lean type or pattern to search for.
        top_k (int): The maximum number of results to return.

    Returns:
        list[dict]: Candidates as {"name", "signature"}; empty when the server
            is unavailable (callers then rely on exact?/apply? tactics).
    """

    if not is_server_available():
        return []
    response = query_server(method="search",
                            params={"query": type_query, "limit": top_k})
    if response is None:
        return []
    return response.get("results", [])


def query_server(method, params):
    """
    Sends one JSON request to the lean-lsp MCP server process.

    Args:
        method (str): The server method (goal, term_goal, hover, search,
            diagnostics).
        params (dict): The method parameters.

    Returns:
        dict: The decoded response, or None on any transport/parse failure
            (the caller then falls back to `lake env lean`).
    """

    request_payload = json.dumps({"method": method, "params": params})
    try:
        process = subprocess.run(
            ["uvx", "lean-lsp-mcp", "--oneshot"],
            input=request_payload, capture_output=True, text=True,
            timeout=SERVER_PROBE_TIMEOUT_SECONDS,
            env={"LEAN_PROJECT_PATH": config.LEAN_PROJECT_DIR})
        return json.loads(process.stdout)
    except (subprocess.TimeoutExpired, FileNotFoundError,
            json.JSONDecodeError, OSError):
        return None
