"""Replay one question at two evidence cutoffs after a late correction.

The question and the day it asks about never change. Only the cutoff for
which records the agent could have seen moves: a correction recorded on
Thursday, effective from Tuesday, is invisible to the Tuesday replay and
visible to the Thursday replay. Export and baseline never read the answer
key; only the scorer does. No credentials, network or model is needed.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def load(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def export(fixture=None):
    """Evidence per cutoff: records recorded no later than the cutoff."""
    fixture = load("correction-cases.json") if fixture is None else fixture
    question_day = fixture["question_day"]
    if question_day not in DAYS:
        raise ValueError("unknown question day")
    records = fixture["records"]
    sources = [r["source"] for r in records]
    if len(set(sources)) != len(sources):
        raise ValueError("repeated source")
    for record in records:
        if record["recorded_day"] not in DAYS or record["effective_day"] not in DAYS:
            raise ValueError("unknown record day")
        if not all(isinstance(record[k], str) and record[k].strip()
                   for k in ("source", "topic", "value")):
            raise ValueError("malformed record")
    exported = {}
    for cutoff in fixture["cutoffs"]:
        if cutoff not in DAYS:
            raise ValueError("unknown cutoff")
        visible = [dict(r) for r in records
                   if DAYS.index(r["recorded_day"]) <= DAYS.index(cutoff)]
        if not visible:
            raise ValueError("cutoff sees no evidence")
        exported[cutoff] = {"question": fixture["question"],
                            "question_day": question_day,
                            "cutoff": cutoff, "records": visible}
    return exported


def baseline(case):
    """Answer from the latest visible record for the asked-about day."""
    candidates = [r for r in case["records"]
                  if DAYS.index(r["effective_day"]) <= DAYS.index(case["question_day"])]
    if not candidates:
        raise ValueError("no record effective by the question day")
    latest = max(candidates, key=lambda r: DAYS.index(r["recorded_day"]))
    return {"topic": latest["topic"], "source": latest["source"],
            "value": latest["value"]}


def score(exported, labels, rows):
    """One claim per cutoff. Citing a record outside the export earns zero."""
    if rows.keys() != exported.keys() or labels.keys() != exported.keys():
        raise ValueError("expected one answer and label per cutoff")
    report = {}
    for cutoff, case in exported.items():
        expected_source, expected_value = labels[cutoff]
        row = rows[cutoff]
        visible_topics = {r["source"]: r["topic"] for r in case["records"]}
        rejected = (not isinstance(row, dict)
                    or set(row) != {"topic", "source", "value"}
                    or not isinstance(row["source"], str)
                    or row["source"] not in visible_topics)
        supported = (not rejected and row["source"] == expected_source
                     and row["topic"] == visible_topics[row["source"]]
                     and row["value"] == expected_value)
        report[cutoff] = {"supported": int(supported),
                          "required": 1,
                          "rejected": int(rejected)}
    report["supported"] = sum(r["supported"] for r in report.values())
    report["required"] = len(exported)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("export", "baseline", "score"))
    args = parser.parse_args(argv)
    exported = export()
    if args.command == "export":
        print(json.dumps(exported, indent=2))
    elif args.command == "baseline":
        print(json.dumps({c: baseline(case) for c, case in exported.items()}, indent=2))
    else:
        rows = json.load(sys.stdin)
        report = score(exported, load("correction-labels.json"), rows)
        print(json.dumps(report, indent=2))
        return 1 if any(r["rejected"] for c, r in report.items()
                        if isinstance(r, dict)) else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
