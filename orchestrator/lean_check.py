# orchestrator/lean_check.py — what counts as an ACCEPTED proof (§9)
import os
import re
import subprocess
import tempfile

from orchestrator import config


ALLOWED_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
# Axioms that signal an unreliable "proof" and must be rejected explicitly (not
# only sorryAx): an unchecked native_decide trusts the compiler.
FORBIDDEN_AXIOMS = {"sorryAx", "Lean.ofReduceBool", "Lean.trustCompiler"}
LEAN_TIMEOUT_SECONDS = 1800


### Lean Verification ###

def verify_proof(lean_file_path, theorem_name):
    """
    Verifies that a Lean proof is accepted, beyond merely compiling.

    Args:
        lean_file_path (str): Path to the .lean file holding the proof.
        theorem_name (str): The theorem whose axioms are inspected.

    Returns:
        dict: Keys "compiled", "sorry_free", "axioms", "axioms_ok", "accepted"
            and "output"; "accepted" is the single source of truth.
    """

    # Step 1: compilation
    result = run_lean(["lake", "env", "lean", lean_file_path], cwd="lean_project")
    compiled = (result.returncode == 0)
    compiler_output = result.stdout + result.stderr

    # Step 2: no sorry / admit tolerated. The decisive net is #print axioms
    # (step 3); this textual test is only an early signal, so we target the
    # compiler diagnostic, NOT a bare "sorry" substring (false positive on a
    # comment or on a lemma name containing "sorry").
    has_sorry = ("declaration uses 'sorry'" in compiler_output) or ("uses 'admit'" in compiler_output)

    # Step 3: axioms must stay within the standard set. #print axioms also
    # serves as the EXACT-NAME check: if `theorem_name` was renamed or rewritten
    # away, the probe cannot resolve it and returns the "<unresolved>" sentinel,
    # which can never be a subset of ALLOWED_AXIOMS — so accepted stays False.
    axioms = get_print_axioms(lean_file_path, theorem_name)
    theorem_resolved = "<unresolved>" not in axioms
    clean_axioms = (set(axioms).issubset(ALLOWED_AXIOMS)
                    and not (set(axioms) & FORBIDDEN_AXIOMS))

    return {
        "compiled": compiled,
        "sorry_free": not has_sorry,
        "theorem_resolved": theorem_resolved,
        "axioms": axioms,
        "axioms_ok": clean_axioms,
        "accepted": compiled and not has_sorry and theorem_resolved and clean_axioms,
        "output": compiler_output,
    }


def run_lean(command, cwd):
    """
    Runs a Lean toolchain command as a subprocess (Python never embeds Lean).

    Args:
        command (list[str]): The command vector (e.g. ["lake", "env", "lean", path]).
        cwd (str): The working directory, relative to the project root or absolute.

    Returns:
        subprocess.CompletedProcess: The completed process with captured output.
    """

    working_dir = cwd if os.path.isabs(cwd) else os.path.join(config.PROJECT_ROOT, cwd)
    try:
        return subprocess.run(command, cwd=working_dir, capture_output=True,
                              text=True, timeout=LEAN_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as timeout:
        return subprocess.CompletedProcess(
            args=command, returncode=1, stdout="",
            stderr=f"Lean timed out after {timeout.timeout} seconds")
    except FileNotFoundError:
        return subprocess.CompletedProcess(
            args=command, returncode=1, stdout="",
            stderr="lake not found — run setup.sh (brick 3) first")


def get_print_axioms(lean_file_path, theorem_name):
    """
    Runs `#print axioms <theorem>` and parses the axioms it reports.

    This is the decisive safety net: a `sorry` introduced anywhere in the
    dependency chain surfaces here as `sorryAx`, even when the main file
    "compiles" (§9).

    Args:
        lean_file_path (str): Path to the .lean file holding the proof.
        theorem_name (str): The theorem whose axioms are inspected.

    Returns:
        list[str]: The axiom names the theorem depends on (empty on failure
            to even resolve the theorem, which the caller treats as not clean).
    """

    module_name = module_name_from_path(lean_file_path)
    probe_source = f"import {module_name}\n#print axioms {theorem_name}\n"
    attempts_dir = os.path.join(config.LEAN_PROJECT_DIR, "ErdosLean", "Attempts")
    probe_handle, probe_path = tempfile.mkstemp(suffix=".lean", dir=attempts_dir,
                                                prefix="axioms_probe_")
    try:
        with os.fdopen(probe_handle, mode="w", encoding="utf-8") as handle:
            handle.write(probe_source)
        relative_probe = os.path.relpath(probe_path, config.LEAN_PROJECT_DIR)
        result = run_lean(["lake", "env", "lean", relative_probe], cwd="lean_project")
    finally:
        os.remove(probe_path)
    return parse_axioms_output(result.stdout + result.stderr, theorem_name)


def parse_axioms_output(output, theorem_name):
    """
    Parses the `#print axioms` report from the Lean output.

    Args:
        output (str): The raw stdout+stderr of the probe compilation.
        theorem_name (str): The theorem name, used to locate the report line.

    Returns:
        list[str]: The reported axiom names; ["<unresolved>"] when the probe
            failed to resolve the theorem (treated as not clean by the caller).
    """

    no_axioms = re.search(
        rf"'{re.escape(theorem_name)}' does not depend on any axioms", output)
    if no_axioms:
        return []
    depends = re.search(
        rf"'{re.escape(theorem_name)}' depends on axioms:\s*\[([^\]]*)\]", output)
    if depends:
        return [axiom.strip() for axiom in depends.group(1).split(",") if axiom.strip()]
    # The probe could not resolve the theorem: report a sentinel that can never
    # be a subset of ALLOWED_AXIOMS, so "accepted" stays False.
    return ["<unresolved>"]


def module_name_from_path(lean_file_path):
    """
    Converts an Attempts file path into its Lean module name.

    Args:
        lean_file_path (str): Path like "lean_project/ErdosLean/Attempts/H1_2.lean"
            (absolute, or relative to the project root or to lean_project).

    Returns:
        str: The module name (e.g. "ErdosLean.Attempts.H1_2").
    """

    normalized = lean_file_path.replace("\\", "/")
    if "lean_project/" in normalized:
        normalized = normalized.split("lean_project/", 1)[1]
    normalized = normalized.removesuffix(".lean")
    return normalized.replace("/", ".")
