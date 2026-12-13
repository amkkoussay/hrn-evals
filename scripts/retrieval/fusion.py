"""Fuse two saved passage rankings with equal reciprocal ranks."""

import argparse
import json
from pathlib import Path

import replay

OFFSET = 60


def fuse(inputs, left, right):
    for rows in (left, right):
        if not isinstance(rows, dict) or rows.keys() != inputs.keys():
            raise ValueError("expected exactly one ranking per question")

    result = {}
    for key, case in inputs.items():
        scores = {}
        for ids in (left[key], right[key]):
            if (not isinstance(ids, list) or len(ids) > replay.K
                    or any(not isinstance(i, str) or i not in case["passages"] for i in ids)
                    or len(ids) != len(set(ids))):
                raise ValueError(f"{key}: expected up to {replay.K} distinct allowed passage IDs")
            for rank, ref in enumerate(ids, 1):
                scores[ref] = scores.get(ref, 0) + 1 / (OFFSET + rank)
        result[key] = sorted(scores, key=lambda ref: (-scores[ref], ref))[:replay.K]
    return result


def read(path):
    with path.open(encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=replay.unique)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("left", type=Path)
    parser.add_argument("right", type=Path)
    parser.add_argument("--dataset", choices=["original", "projects"], default="original",
                        help="use the same fixture as replay.py")
    args = parser.parse_args()
    try:
        cases = "projects.json" if args.dataset == "projects" else "cases.json"
        inputs = replay.prepare(replay.load(cases))
        result = fuse(inputs, read(args.left), read(args.right))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
