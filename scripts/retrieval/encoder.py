"""Rank precomputed encoder vectors against scoped passages or next-file tasks."""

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
    if len(vectors) < 2:
        return None
    return round(1 - min(semantic.cosine(a, b) for a, b in combinations(vectors, 2)), 12)


def evaluate(inputs, artifact, minimum, *, file_budget=None):
    files = file_budget is not None
    if files and (type(file_budget) is not int or not 1 <= file_budget <= replay.K):
        raise ValueError(f"file budget must be between 1 and {replay.K}")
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
    check_keys(rows, inputs.keys(), "tasks" if files else "questions")
    field = "files" if files else "passages"
    rankings, queries, spreads = {}, {}, {}
    for key, case in inputs.items():
        row = rows[key]
        check_keys(row, {"query", field}, key)
        check_keys(row[field], case[field].keys(), key)
        ids = sorted(case[field])
        batch = [checked_vector(encoder, key, case, None, row["query"])]
        batch.extend(checked_vector(encoder, key, case, ref, row[field][ref]) for ref in ids)
        vectors = semantic.unit_vectors(batch, len(ids) + 1, width, "encoder")
        ranked = semantic.rank_units(ids, vectors, minimum)
        if files:
            project = case["project"]
            rankings[key] = {"project": project, "revision": case["revision"], "files": ranked[:file_budget]}
        else:
            project = ids[0].partition("/")[0]
            rankings[key] = ranked
        queries.setdefault(project, []).append(vectors[0])
        spreads[key] = spread(vectors[1:])

    query_spread = {name: spread(group) for name, group in queries.items()}
    report = {
        "format": FORMAT, "encoder": encoder, "min_cosine": minimum,
        "query_spread": query_spread,
        "collapsed": 0 in query_spread.values() or 0 in spreads.values(),
        "rankings": rankings,
    }
    if files:
        report.update(budget=file_budget, file_spread=spreads)
    else:
        report["passage_spread"] = spreads
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=["original", "projects", "next-files"], default="original")
    parser.add_argument("--min-cosine", type=float, required=True, help="inclusive floor in [-1, 1]")
    parser.add_argument("--budget", type=int, choices=range(1, replay.K + 1), help="maximum files per task")
    parser.add_argument("--rankings-only", action="store_true", help="emit next-file scorer input unless collapsed")
    args = parser.parse_args()
    try:
        if args.dataset == "next-files":
            import next_files
            inputs, _ = next_files.prepare(replay.load("next-files.json"))
            budget = args.budget or replay.K
        else:
            if args.budget is not None or args.rankings_only:
                parser.error("--budget and --rankings-only require --dataset next-files")
            budget = None
            cases = "projects.json" if args.dataset == "projects" else "cases.json"
            inputs = replay.prepare(replay.load(cases))
        artifact = json.load(sys.stdin.buffer, object_pairs_hook=replay.unique)
        report = evaluate(inputs, artifact, args.min_cosine, file_budget=budget)
        if args.rankings_only and report["collapsed"]:
            raise ValueError("collapsed representations, inspect the full report")
    except (ValueError, RecursionError, OSError) as exc:
        parser.error(str(exc))
    output = report["rankings"] if args.rankings_only else {"dataset": args.dataset, **report}
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
