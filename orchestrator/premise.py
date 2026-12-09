# orchestrator/premise.py — semantic premise selection over Mathlib (§8.5)
import argparse
import json
import os
import re
import subprocess

from orchestrator import config
from orchestrator import lean_server


INDEX_FILE = os.path.join(config.PREMISE_INDEX_DIR, "lemmas.faiss")
CATALOG_FILE = os.path.join(config.PREMISE_INDEX_DIR, "lemmas.json")
EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
DECLARATION_PATTERN = re.compile(
    r"^(theorem|lemma)\s+([\w.']+)\s*(.*?):=", flags=re.MULTILINE | re.DOTALL)


### Premise Retrieval ###

def retrieve_relevant_lemmas(goal_in_natural_language, top_k=16):
    """
    Retrieves the lemmas most relevant to a goal, ranked by similarity.

    Searches both Mathlib and Verified.lean (§6.3), and falls back to the Lean
    server search when the optional embedding extras are not installed.

    Args:
        goal_in_natural_language (str): The hypothesis goal, in natural language.
        top_k (int): The maximum number of candidate lemmas to return.

    Returns:
        list[dict]: Candidates as {"name", "signature", "score", "source"};
            empty when the retriever is disabled.
    """

    if not config.USE_PREMISE_RETRIEVER:
        return []
    try:
        goal_embedding = build_embedding_model().encode(goal_in_natural_language)
        return search_faiss_index(goal_embedding, top_k)
    except ImportError:
        # Graceful fallback: the SotA extras are optional, use the Lean server
        return search_lean_server(goal_in_natural_language, top_k)


def search_faiss_index(goal_embedding, top_k):
    """
    Queries the local FAISS index with a goal embedding.

    Args:
        goal_embedding (numpy.ndarray): The encoded goal vector.
        top_k (int): The maximum number of candidate lemmas to return.

    Returns:
        list[dict]: Candidates as {"name", "signature", "score", "source"};
            empty when the index has not been built yet.
    """

    # Deferred import: heavy optional dependency, fallback handled (§8.5)
    import faiss
    import numpy

    if not os.path.exists(INDEX_FILE) or not os.path.exists(CATALOG_FILE):
        return []
    index = faiss.read_index(INDEX_FILE)
    with open(CATALOG_FILE, encoding="utf-8") as handle:
        catalog = json.load(handle)
    query = numpy.asarray([goal_embedding], dtype="float32")
    faiss.normalize_L2(query)
    scores, positions = index.search(query, top_k)
    candidates = []
    for score, position in zip(scores[0], positions[0]):
        if position < 0:
            continue
        entry = catalog[int(position)]
        candidates.append({"name": entry["name"],
                           "signature": entry["signature"],
                           "score": float(score),
                           "source": entry["source"]})
    return candidates


def search_lean_server(goal_in_natural_language, top_k):
    """
    Falls back to the Lean server type search when extras are missing (§8.5).

    Degraded but functional: complemented downstream by the exact?/apply?
    tactics (§9.3) which also fix deprecated lemma names.

    Args:
        goal_in_natural_language (str): The hypothesis goal, in natural language.
        top_k (int): The maximum number of candidate lemmas to return.

    Returns:
        list[dict]: Candidates as {"name", "signature", "score", "source"}.
    """

    results = lean_server.search_theorems_by_type(goal_in_natural_language,
                                                  top_k=top_k)
    return [{"name": result.get("name", ""),
             "signature": result.get("signature", ""),
             "score": 0.0,
             "source": "lean-server"}
            for result in results]


### Index Build ###

def build_embedding_model():
    """
    Loads the sentence-embedding model on the configured device.

    VRAM cohabitation (§8.5): when the local prover (§9.3.1) occupies the GPU,
    PREMISE_DEVICE=cpu keeps the small embedding model on CPU.

    Returns:
        sentence_transformers.SentenceTransformer: The loaded encoder.
    """

    # Deferred import: heavy optional dependency, fallback handled (§8.5)
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(EMBEDDING_MODEL_NAME, device=config.PREMISE_DEVICE)


def build_index():
    """
    Builds the FAISS index over Mathlib declarations + Verified.lean (§8.5).

    Embeds the declarations of the PINNED Mathlib version (lean-toolchain) so
    deprecated names never enter the index, plus the capitalized lemmas of
    Verified.lean (§6.3). Rebuild whenever Verified.lean changes.

    Returns:
        int: The number of lemmas indexed.
    """

    # Deferred import: heavy optional dependencies, fallback handled (§8.5)
    import faiss
    import numpy

    catalog = collect_mathlib_declarations() + collect_verified_declarations()
    if not catalog:
        print("Aucune déclaration trouvée — le projet Lean est-il construit ?")
        return 0
    model = build_embedding_model()
    descriptions = [f"{entry['name']} : {entry['signature']}" for entry in catalog]
    embeddings = numpy.asarray(model.encode(descriptions, show_progress_bar=True),
                               dtype="float32")
    faiss.normalize_L2(embeddings)
    index = faiss.IndexFlatIP(embeddings.shape[1])
    index.add(embeddings)
    os.makedirs(config.PREMISE_INDEX_DIR, exist_ok=True)
    faiss.write_index(index, INDEX_FILE)
    with open(CATALOG_FILE, mode="w", encoding="utf-8") as handle:
        json.dump(catalog, handle, ensure_ascii=False)
    return len(catalog)


def collect_mathlib_declarations():
    """
    Collects theorem/lemma declarations from the pinned Mathlib sources.

    Returns:
        list[dict]: Entries as {"name", "signature", "source": "mathlib"};
            empty when the Mathlib checkout is absent (run setup.sh first).
    """

    mathlib_dir = os.path.join(config.LEAN_PROJECT_DIR, ".lake", "packages",
                               "mathlib", "Mathlib")
    if not os.path.isdir(mathlib_dir):
        return []
    declarations = []
    for root, _, files in os.walk(mathlib_dir):
        for file_name in files:
            if not file_name.endswith(".lean"):
                continue
            declarations.extend(
                parse_declarations(os.path.join(root, file_name), source="mathlib"))
    return declarations


def collect_verified_declarations():
    """
    Collects the capitalized lemmas of ErdosLean/Verified.lean (§6.3).

    Returns:
        list[dict]: Entries as {"name", "signature", "source": "verified"}.
    """

    if not os.path.exists(config.VERIFIED_LEAN_PATH):
        return []
    return parse_declarations(config.VERIFIED_LEAN_PATH, source="verified")


def parse_declarations(lean_file_path, source):
    """
    Extracts theorem/lemma names and signatures from one Lean file.

    Args:
        lean_file_path (str): Path to the .lean file to scan.
        source (str): The catalog source tag ("mathlib" or "verified").

    Returns:
        list[dict]: Entries as {"name", "signature", "source"}.
    """

    try:
        with open(lean_file_path, encoding="utf-8") as handle:
            content = handle.read()
    except OSError:
        return []
    declarations = []
    for match in DECLARATION_PATTERN.finditer(content):
        signature = " ".join(match.group(3).split())[:300]
        declarations.append({"name": match.group(2),
                             "signature": signature,
                             "source": source})
    return declarations


### CLI ###

def main():
    """
    Runs the premise command line: --build builds the index, --query searches it.

    Returns:
        None: Side effects only — builds the index or prints candidates.
    """

    parser = argparse.ArgumentParser(description="Semantic premise retriever (§8.5).")
    parser.add_argument("--build", action="store_true",
                        help="build the FAISS index over Mathlib + Verified.lean")
    parser.add_argument("--query", help="retrieve lemmas for a goal")
    parser.add_argument("--top-k", type=int, default=16)
    args = parser.parse_args()
    if args.build:
        indexed_count = build_index()
        print(f"Index construit : {indexed_count} lemme(s).")
    elif args.query:
        for candidate in retrieve_relevant_lemmas(args.query, top_k=args.top_k):
            print(json.dumps(candidate, ensure_ascii=False))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
