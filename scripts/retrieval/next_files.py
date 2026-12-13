"""Replay advisory next-file rankings without opening the predicted files."""
import argparse
from collections import Counter
import json
import sys

from replay import K, load, unique


SPLITS = ("development", "heldout")


def prepare(projects):
    """One split per project. Project, revision and current permissions apply to history too."""
    cases, splits = {}, {}
    for project, snapshot in projects.items():
        revision = snapshot["revision"]
        for key, task in snapshot["tasks"].items():
            if key in cases:
                raise ValueError(f"{key}: repeated task")
            files = {f"{project}/{revision}/{path}": snapshot["files"][path]
                     for path in task["allowed"]}
            history = [ref for step, ref in task["reads"]
                       if step < task["decision"] and ref in files]
            cases[key] = {"project": project, "revision": revision, "task": task["task"],
                          "files": files, "history": history}
            splits[key] = snapshot["split"]
    if set(splits.values()) != set(SPLITS):
        raise ValueError("expected both project splits")
    return cases, splits


def baseline(case, method):
    files = []
    if method == "frequency":
        counts = Counter(case["history"])
        files = sorted(counts, key=lambda ref: (-counts[ref], ref))[:K]
    return {"project": case["project"], "revision": case["revision"], "files": files}


def ranking(key, case, row):
    if (not isinstance(row, dict) or set(row) != {"project", "revision", "files"}
            or any(row[k] != case[k] for k in ("project", "revision"))):
        raise ValueError(f"{key}: malformed ranking or wrong scope")
    refs = row["files"]
    if (not isinstance(refs, list) or len(refs) > K
            or any(not isinstance(ref, str) or ref not in case["files"] for ref in refs)
            or len(refs) != len(set(refs))):
        raise ValueError(f"{key}: expected at most {K} distinct allowed file IDs")
    return refs


def score(cases, splits, labels, rows):
    if (not isinstance(rows, dict) or not isinstance(labels, dict)
            or rows.keys() != cases.keys() or labels.keys() != cases.keys()):
        raise ValueError("expected one ranking and one label per task")
    report = {}
    for split in SPLITS:
        tasks = targets = hits = first = wasted = canceled = canceled_reads = empty = abstained = 0
        for key, case in cases.items():
            if splits[key] != split:
                continue
            refs = ranking(key, case, rows[key])
            useful, outcome = labels[key]["useful"], labels[key]["outcome"]
            if (not isinstance(useful, dict) or not useful.keys() <= case["files"].keys()
                    or any(not isinstance(v, str) or not v.strip() for v in useful.values())
                    or outcome not in ("completed", "canceled") or (outcome == "canceled" and useful)):
                raise ValueError(f"{key}: invalid future evidence")
            tasks += 1
            targets += len(useful)
            hits += len(useful.keys() & set(refs))
            first += bool(refs and refs[0] in useful)
            wasted += len(set(refs) - useful.keys())
            if not useful:
                empty += 1
                abstained += not refs
            if outcome == "canceled":
                canceled += 1
                canceled_reads += len(refs)
        report[split] = {
            "tasks": tasks, "useful_files": targets, "hits": hits, "first_hits": first,
            "misses": targets - hits, "wasted_reads": wasted,
            "no_target_tasks": empty, "correct_abstentions": abstained,
            "canceled_tasks": canceled, "canceled_reads": canceled_reads,
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["export", "demand", "frequency", "score"])
    args = parser.parse_args()
    try:
        cases, splits = prepare(load("next-files.json"))
        if args.command == "export":
            result = cases
        elif args.command == "score":
            rows = json.load(sys.stdin, object_pairs_hook=unique)
            result = score(cases, splits, load("next-files-labels.json"), rows)
        else:
            result = {key: baseline(case, args.command) for key, case in cases.items()}
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    main()
