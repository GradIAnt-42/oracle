# orchestrator/sampling.py — multi-candidate sampling, pass@k (§9.4)
import concurrent.futures
import os
import shutil
import subprocess

from orchestrator import config
from orchestrator import lean_check
from orchestrator import runner


WORKTREES_DIR_NAME = ".worktrees"


### Multi-Candidate Sampling ###

def sample_proof_candidates(hypothesis, base_prompt, samples=None):
    """
    Samples several whole-proof candidates and keeps the first accepted one.

    Sequential repair (compile → fix → recompile) can dig into a single rut;
    sampling diversifies the LEAN REALIZATIONS of one strategy (§9.4, while
    §9.1 diversifies informal strategies). Candidates are verified in parallel
    inside git worktrees (§10), capped by MAX_PARALLEL; k=1 is the sober
    historical behavior. Token cost is counted per candidate by the caller.

    Args:
        hypothesis (dict): The hypothesis record being attempted.
        base_prompt (str): The prover prompt shared by every candidate.
        samples (int): Candidate count, or None for SAMPLES_PER_LEAF (§7.4).

    Returns:
        dict: {"winner": dict|None, "candidates": list[dict]} where each
            candidate is {"run", "verification", "worktree"}; winner is the
            first candidate whose verification.accepted is True.
    """

    sample_count = samples if samples is not None else config.SAMPLES_PER_LEAF
    if sample_count <= 1:
        candidate = attempt_candidate(hypothesis, base_prompt, candidate_rank=0,
                                      use_worktree=False)
        winner = candidate if candidate["verification"]["accepted"] else None
        return {"winner": winner, "candidates": [candidate]}

    parallelism = min(sample_count, config.MAX_PARALLEL)
    candidates = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=parallelism) as pool:
        futures = [pool.submit(attempt_candidate, hypothesis, base_prompt,
                               candidate_rank=rank, use_worktree=True)
                   for rank in range(sample_count)]
        for future in concurrent.futures.as_completed(futures):
            candidates.append(future.result())
    winner = next((candidate for candidate in candidates
                   if candidate["verification"]["accepted"]), None)
    cleanup_worktrees()
    return {"winner": winner, "candidates": candidates}


def attempt_candidate(hypothesis, base_prompt, candidate_rank, use_worktree):
    """
    Runs one prover invocation and verifies its proof file.

    Args:
        hypothesis (dict): The hypothesis record being attempted.
        base_prompt (str): The prover prompt shared by every candidate.
        candidate_rank (int): The candidate index (diversifies the prompt).
        use_worktree (bool): True to isolate the attempt in a git worktree.

    Returns:
        dict: {"run": dict, "verification": dict, "worktree": str|None}.
    """

    worktree_path = create_worktree(candidate_rank) if use_worktree else None
    prompt = (f"{base_prompt}\n"
              f"(Candidat n°{candidate_rank + 1} : explore une réalisation Lean "
              f"différente des autres candidats.)")
    run_result = runner.run_claude_headless(
        prompt, agent="hypothesis-prover",
        max_turns=config.MAX_TURNS_PER_INVOCATION)
    verification = lean_check.verify_proof(
        hypothesis["lien_lean"],
        theorem_name=hypothesis["id"].lower().replace(".", "_"))
    return {"run": run_result, "verification": verification,
            "worktree": worktree_path}


def build_revision_prompt(base_prompt, verification):
    """
    Builds the verifier-guided self-correction prompt (§9.4).

    Re-injecting the structured compiler diagnostic into a revision is a
    constant measured gain on long proofs.

    Args:
        base_prompt (str): The original prover prompt.
        verification (dict): The failed lean_check.verify_proof() report.

    Returns:
        str: The revision prompt embedding the structured diagnostic.
    """

    return (f"{base_prompt}\n\n"
            f"Ta tentative précédente n'est PAS acceptée.\n"
            f"Diagnostic structuré du vérificateur :\n"
            f"- compilé : {verification['compiled']}\n"
            f"- sans sorry : {verification['sorry_free']}\n"
            f"- axiomes : {verification['axioms']} (ok : {verification['axioms_ok']})\n"
            f"Sortie compilateur :\n{verification['output']}\n"
            f"Révise la preuve en corrigeant précisément ces points.")


### Git Worktrees ###

def create_worktree(candidate_rank):
    """
    Creates a detached git worktree of lean_project for one candidate (§10).

    Independent candidates write their .lean files in distinct worktrees to
    avoid write conflicts.

    Args:
        candidate_rank (int): The candidate index, used in the worktree name.

    Returns:
        str: The worktree path, or None when git worktrees are unavailable
            (the candidate then runs in the main tree, serialized by the lock).
    """

    worktrees_root = os.path.join(config.PROJECT_ROOT, WORKTREES_DIR_NAME)
    os.makedirs(worktrees_root, exist_ok=True)
    worktree_path = os.path.join(worktrees_root, f"candidate_{candidate_rank}")
    creation = subprocess.run(
        ["git", "worktree", "add", "--detach", worktree_path],
        cwd=config.PROJECT_ROOT, capture_output=True, text=True)
    return worktree_path if creation.returncode == 0 else None


def cleanup_worktrees():
    """
    Removes every candidate worktree created by the sampling round.

    Returns:
        None: Side effects only — prunes git worktrees and deletes the folder.
    """

    worktrees_root = os.path.join(config.PROJECT_ROOT, WORKTREES_DIR_NAME)
    if not os.path.isdir(worktrees_root):
        return
    for entry in os.listdir(worktrees_root):
        subprocess.run(["git", "worktree", "remove", "--force",
                        os.path.join(worktrees_root, entry)],
                       cwd=config.PROJECT_ROOT, capture_output=True, text=True)
    subprocess.run(["git", "worktree", "prune"], cwd=config.PROJECT_ROOT,
                   capture_output=True, text=True)
    shutil.rmtree(worktrees_root, ignore_errors=True)
