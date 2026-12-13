"""Export scoped questions, retrieve with SQLite FTS5, or grade passage IDs."""
import argparse
import json
from pathlib import Path
import re
import sqlite3
import sys
from contextlib import closing

K = 3


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key: {key!a}")
        result[key] = value
    return result


def load(name):
    with Path(__file__).with_name(name).open(encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=unique)


def prepare(spec):
    """Filter before ranking. One project and all its variations share one split."""
    inputs = {}
    seen = set()
    for project, case in spec.items():
        if case["split"] not in ("development", "heldout"):
            raise ValueError(f"{project}: unknown split")
        revision = case["revision"]
        docs = case["documents"][revision]
        passages = {}
        for source in case["allowed"]:
            for line, text in enumerate(docs[source], 1):
                passages[f"{project}/{revision}/{source}:{line}"] = text
        for key, query in case["queries"].items():
            if key in inputs or query in seen:
                raise ValueError(f"repeated question: {key}")
            seen.add(query)
            inputs[key] = {"query": query, "passages": passages}
    return inputs


def rank(query, passages):
    # Quote individual words so the question cannot supply FTS operators.
    words = re.findall(r"\w+", query)
    if not words:
        return []
    match = " OR ".join(f'"{word}"' for word in words)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE docs USING fts5(id UNINDEXED, body)")
        db.executemany("INSERT INTO docs VALUES (?, ?)", passages.items())
        rows = db.execute(
            "SELECT id FROM docs WHERE docs MATCH ? ORDER BY rank, id LIMIT ?",
            (match, K),
        )
        return [row[0] for row in rows]


def score(spec, inputs, labels, rows):
    if not isinstance(rows, dict) or rows.keys() != inputs.keys() or labels.keys() != inputs.keys():
        raise ValueError("expected exactly one ranking and label per question")
    report = {}
    for split in ("development", "heldout"):
        hits = returned = positives = negatives = abstained = 0
        misses = []
        for project in spec.values():
            if project["split"] != split:
                continue
            for key in project["queries"]:
                ids = rows[key]
                passages = inputs[key]["passages"]
                if (not isinstance(ids, list) or len(ids) > K
                        or any(not isinstance(i, str) or i not in passages for i in ids)
                        or len(ids) != len(set(ids))):
                    raise ValueError(f"{key}: expected up to {K} distinct allowed passage IDs")
                returned += len(ids)
                label = labels[key]
                if label is None:
                    negatives += 1
                    abstained += not ids
                    correct = not ids
                else:
                    if not isinstance(label, list) or len(label) != 2:
                        raise ValueError(f"{key}: expected one passage and quote")
                    ref, text = label
                    if ref not in passages or passages[ref] != text:
                        raise ValueError(f"{key}: expected evidence changed")
                    positives += 1
                    correct = ref in ids
                    hits += correct
                if not correct:
                    misses.append(key)
        if not positives or not negatives:
            raise ValueError(f"{split}: need answerable and unanswerable cases")
        report[split] = {
            "hits": hits, "answerable": positives, "returned": returned,
            "unanswerable": negatives, "correct_abstentions": abstained,
            f"recall@{K}": hits / positives,
            "precision": hits / returned if returned else None,
            "abstention": abstained / negatives,
            "misses": misses,
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["export", "fts5", "score"])
    parser.add_argument("--dataset", choices=["original", "projects"], default="original",
                        help="select the same fixture for export, retrieval and scoring")
    args = parser.parse_args()
    cases, labels = {
        "original": ("cases.json", "labels.json"),
        "projects": ("projects.json", "projects-labels.json"),
    }[args.dataset]
    try:
        spec = load(cases)
        inputs = prepare(spec)
        if args.command == "export":
            result = inputs
        elif args.command == "fts5":
            result = {key: rank(**case) for key, case in inputs.items()}
        else:
            rows = json.load(sys.stdin, object_pairs_hook=unique)
            result = score(spec, inputs, load(labels), rows)
    except (ValueError, KeyError, TypeError, AttributeError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
