# orchestrator/runner.py — headless Claude Code invocation (§10)
import datetime
import json
import os
import subprocess

from orchestrator import config


PREFERRED_MODEL = "claude-fable-5"
FALLBACK_MODEL = "claude-opus-4-8"
MODEL_PROBE_TIMEOUT_SECONDS = 30


### Headless Invocation ###

def run_claude_headless(prompt, agent, max_turns=25, resume_session_id=None):
    """
    Invokes Claude Code in headless mode and returns its parsed JSON result.

    Args:
        prompt (str): The instruction passed to `claude -p`.
        agent (str): The subagent to delegate to (see .claude/agents/).
        max_turns (int): Hard per-invocation turn ceiling (signal, not crash).
        resume_session_id (str): A session id to resume, or None to start fresh.

    Returns:
        dict: The decoded JSON with keys result, session_id, usage, total_cost_usd.
    """

    environment = dict(os.environ)
    # Guardrail: force the subscription, never the API. Drop any API key/token
    # that would switch claude -p to full-price API billing.
    for variable_name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        environment.pop(variable_name, None)
    # Positive subscription auth path in headless (optional when already logged
    # in via `claude auth login`): a subscription OAuth token.
    #   environment["CLAUDE_CODE_OAUTH_TOKEN"] = read_subscription_token()

    selected_model = pick_model()
    command = ["claude", "-p", prompt,
               "--agent", agent,
               "--model", selected_model,
               "--max-turns", str(max_turns),
               "--output-format", "json"]
    if resume_session_id:
        command += ["--resume", resume_session_id]

    result = subprocess.run(command, env=environment, capture_output=True,
                            text=True, cwd=config.PROJECT_ROOT)
    run_data = decode_run_output(result)
    log_run(run_data, prompt=prompt, agent=agent)
    return run_data


def decode_run_output(completed_process):
    """
    Decodes the `claude -p --output-format json` stdout, robust to failure.

    A `--max-turns` exit is a SIGNAL ("hypothesis not resolved"), never a crash
    (§10): a non-zero return code or unparsable stdout yields an empty result
    with the raw output preserved.

    Args:
        completed_process (subprocess.CompletedProcess): The finished invocation.

    Returns:
        dict: The decoded run JSON, or a stub {"result": "", "error": ...}.
    """

    try:
        run_data = json.loads(completed_process.stdout)
    except (json.JSONDecodeError, TypeError):
        run_data = {"result": "", "session_id": None, "usage": {},
                    "total_cost_usd": 0.0,
                    "error": "unparsable claude -p output",
                    "raw_stdout": completed_process.stdout,
                    "raw_stderr": completed_process.stderr}
    run_data.setdefault("usage", {})
    run_data.setdefault("total_cost_usd", 0.0)
    run_data.setdefault("session_id", None)
    run_data.setdefault("result", "")
    run_data["returncode"] = completed_process.returncode
    # claude -p can return a PARSABLE JSON with returncode 0 that still carries
    # a failure ("is_error": true) — e.g. a 429 once the subscription session
    # limit is hit. Surface it, or downstream accounting silently counts a
    # failed run as a mere "not proved".
    if run_data.get("is_error"):
        run_data["error"] = run_data.get("result") or "claude -p reported is_error"
    result_text = str(run_data.get("result", "")).lower()
    run_data["quota_exhausted"] = (
        run_data.get("api_error_status") == 429
        or "session limit" in result_text
        or "usage limit" in result_text)
    return run_data


def pick_model():
    """
    Picks the model identifier to run with.

    Returns:
        str: "claude-fable-5" when selectable, otherwise "claude-opus-4-8".
    """

    return PREFERRED_MODEL if is_model_available(PREFERRED_MODEL) else FALLBACK_MODEL


def is_model_available(model_identifier):
    """
    Tells whether a model identifier is selectable by the local Claude Code.

    Args:
        model_identifier (str): The model id to probe (e.g. "claude-fable-5").

    Returns:
        bool: True when the model is listed by `claude models list`; defaults
            to True on probe failure so headless runs are never blocked by a
            CLI surface change (Claude Code then errors out explicitly).
    """

    try:
        probe = subprocess.run(["claude", "models", "list"],
                               capture_output=True, text=True,
                               timeout=MODEL_PROBE_TIMEOUT_SECONDS)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return True
    if probe.returncode != 0:
        return True
    return model_identifier in probe.stdout


### Run Journal ###

def log_run(run_data, prompt="", agent=""):
    """
    Journals one headless invocation under logs/runs/<timestamp>/ (§11).

    Args:
        run_data (dict): The decoded run JSON (result, usage, cost, turns).
        prompt (str): The prompt that was sent (kept for traceability).
        agent (str): The targeted subagent name.

    Returns:
        str: The directory the run was journaled to.
    """

    timestamp = datetime.datetime.now(tz=datetime.timezone.utc) \
        .strftime("%Y%m%dT%H%M%S%fZ")
    run_dir = os.path.join(config.LOGS_RUNS_DIR, timestamp)
    os.makedirs(run_dir, exist_ok=True)
    with open(os.path.join(run_dir, "run.json"), mode="w", encoding="utf-8") as handle:
        json.dump({"agent": agent, "prompt": prompt, "run": run_data},
                  handle, ensure_ascii=False, indent=2)
    return run_dir
