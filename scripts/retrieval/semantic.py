"""Rank passage IDs from a scoped replay export using local bridge embeddings."""

import argparse
import json
import math
import sys
from importlib import import_module
from pathlib import Path

from replay import K, unique

MODELS = {
    "onnx": "sentence-transformers/all-MiniLM-L6-v2",
    "lexical": "hashing-bow-not-a-model",
}
DIMENSIONS = 384


def bridge_embedder(backend, model_dir):
    if backend == "onnx" and (model_dir is None or any(
        not (model_dir / "embed" / file).is_file() for file in ("tokenizer.json", "model.onnx")
    )):
        raise ValueError("onnx requires --model-dir with embed/tokenizer.json and embed/model.onnx")

    try:
        tasks = import_module("ai_bridge.tasks")
    except ImportError:
        raise ValueError("bridge tasks unavailable; put the bridge's worker directory on PYTHONPATH") from None

    def embed(texts):
        try:
            payload = tasks.validate("embed", {"texts": texts})
            result = tasks.execute("embed", payload, backend, str(model_dir or ""), lambda *_: None)
        except Exception as exc:
            # Optional runtimes can raise native exceptions with paths and request details.
            raise ValueError(f"bridge {backend} embedding failed ({type(exc).__name__})") from None
        if (not isinstance(result, dict) or result.get("model") != MODELS[backend]
                or result.get("dimensions") != DIMENSIONS):
            raise ValueError(f"expected bridge {backend} model {MODELS[backend]} with {DIMENSIONS} dimensions")
        return result.get("vectors")

    return embed


def unit_vectors(vectors, count, dimensions=DIMENSIONS, source="bridge"):
    if not isinstance(vectors, list) or len(vectors) != count:
        raise ValueError(f"{source} returned the wrong number of vectors")
    normalized = []
    for vector in vectors:
        if not isinstance(vector, list) or len(vector) != dimensions:
            raise ValueError(f"{source} returned a vector with the wrong dimensions")
        try:
            finite = all(type(value) in (int, float) and math.isfinite(value) for value in vector)
        except OverflowError:
            finite = False
        if not finite:
            raise ValueError(f"{source} returned a non-finite or non-numeric component")
        scale = max(map(abs, vector))
        if not scale:
            raise ValueError(f"{source} returned a zero vector")
        # Scale first so large or tiny finite components can be normalized safely.
        scaled = [value / scale for value in vector]
        norm = math.hypot(*scaled)
        normalized.append([value / norm for value in scaled])
    return normalized


def rank(query, passages, embed, minimum):
    if not query.strip() or not passages:
        return []
    ids = sorted(passages)
    vectors = unit_vectors(embed([query, *(passages[i] for i in ids)]), len(ids) + 1)
    return rank_units(ids, vectors, minimum)


def cosine(a, b):
    return round(math.fsum(x * y for x, y in zip(a, b)), 12)


def rank_units(ids, vectors, minimum):
    query_vector, *passage_vectors = vectors
    scored = []
    for ref, vector in zip(ids, passage_vectors):
        similarity = cosine(query_vector, vector)
        if similarity >= minimum:
            scored.append((-similarity, ref))
    return [ref for _, ref in sorted(scored)[:K]]


def rankings(inputs, embed, minimum):
    if not isinstance(inputs, dict):
        raise ValueError("expected a scoped export object")
    result = {}
    for key, case in inputs.items():
        if (not isinstance(case, dict) or set(case) != {"query", "passages"}
                or not isinstance(case["query"], str) or not isinstance(case["passages"], dict)
                or any(not isinstance(text, str) for text in case["passages"].values())):
            raise ValueError(f"{key}: expected a query and a passage ID to text map")
        result[key] = rank(**case, embed=embed, minimum=minimum)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", required=True, choices=MODELS, help="onnx model or lexical demo")
    parser.add_argument("--model-dir", type=Path, help="local bridge model directory for onnx")
    parser.add_argument("--min-cosine", type=float, required=True, help="inclusive similarity floor in [-1, 1]")
    args = parser.parse_args()
    if not -1 <= args.min_cosine <= 1:
        parser.error("--min-cosine must be finite and between -1 and 1")
    try:
        inputs = json.load(sys.stdin, object_pairs_hook=unique)
        embed = bridge_embedder(args.backend, args.model_dir)
        result = rankings(inputs, embed, args.min_cosine)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
