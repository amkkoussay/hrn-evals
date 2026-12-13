"""Rank precomputed encoder vectors against a scoped passage export."""

import argparse
import hashlib
from itertools import combinations
import json
import sys

import replay
import semantic

FORMAT = "scoped-vectors-v1"
FIELDS = {"name", "revision", "pooling", "preprocessing"}


def bind(encoder, key, case, ref, vector):
    """Bind one vector to its original batch. A null reference denotes the query."""
    payload = [FORMAT, encoder, key, case, ref, vector]
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {"sha256": hashlib.sha256(raw.encode("ascii")).hexdigest(), "vector": vector}


def check_keys(obj, expected, context):
    if not isinstance(obj, dict) or obj.keys() != expected:
        raise ValueError(f"{context}: missing or unexpected fields")


def checked_vector(encoder, key, case, ref, record):
    check_keys(record, {"sha256", "vector"}, key)
    vector = record["vector"]
    if record != bind(encoder, key, case, ref, vector):
        raise ValueError(f"{key}: vector does not match scoped input or encoder")
    return vector


def spread(vectors):
    """Largest cosine distance at the ranking precision."""
    return round(1 - min(semantic.cosine(a, b) for a, b in combinations(vectors, 2)), 12)


def evaluate(inputs, artifact, minimum):
    if not -1 <= minimum <= 1:
        raise ValueError("--min-cosine must be finite and between -1 and 1")
    check_keys(artifact, {"format", "encoder", "rows"}, "artifact")
    if artifact["format"] != FORMAT:
        raise ValueError(f"expected {FORMAT}")
    encoder = artifact["encoder"]
    check_keys(encoder, FIELDS | {"dimensions"}, "encoder")
    for field in FIELDS:
        value = encoder[field]
        if not isinstance(value, str) or not value.strip() or not value.isprintable():
            raise ValueError(f"expected nonempty encoder {field}")
    width = encoder["dimensions"]
    if type(width) is not int or width < 1:
        raise ValueError("expected a positive integer for dimensions")

    rows = artifact["rows"]
    check_keys(rows, inputs.keys(), "questions")
    rankings, queries, passages = {}, {}, {}
    for key, case in inputs.items():
        row = rows[key]
        check_keys(row, {"query", "passages"}, key)
        check_keys(row["passages"], case["passages"].keys(), key)
        ids = sorted(case["passages"])
        batch = [checked_vector(encoder, key, case, None, row["query"])]
        batch.extend(checked_vector(encoder, key, case, ref, row["passages"][ref]) for ref in ids)
        vectors = semantic.unit_vectors(batch, len(ids) + 1, width, "encoder")
        rankings[key] = semantic.rank_units(ids, vectors, minimum)
        project = ids[0].partition("/")[0]
        queries.setdefault(project, []).append(vectors[0])
        passages[key] = spread(vectors[1:])

    query_spread = {name: spread(group) for name, group in queries.items()}
    return {
        "format": FORMAT, "encoder": encoder, "min_cosine": minimum,
        "query_spread": query_spread, "passage_spread": passages,
        "collapsed": 0 in query_spread.values() or 0 in passages.values(),
        "rankings": rankings,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=["original", "projects"], default="original")
    parser.add_argument("--min-cosine", type=float, required=True, help="inclusive floor in [-1, 1]")
    args = parser.parse_args()
    try:
        cases = "projects.json" if args.dataset == "projects" else "cases.json"
        inputs = replay.prepare(replay.load(cases))
        artifact = json.load(sys.stdin.buffer, object_pairs_hook=replay.unique)
        report = evaluate(inputs, artifact, args.min_cosine)
    except (ValueError, RecursionError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps({"dataset": args.dataset, **report}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
