"""Export synthetic run evidence, extract current facts or grade typed summaries."""
import argparse
import json
import sys

from replay import load, unique

MAX_EVIDENCE = 8192
MAX_SUMMARY = 1024
MAX_INPUT = 128 * 1024
OUTCOMES = ("passed", "failed", "unresolved")


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def size(value):
    return len(compact(value).encode("utf-8"))


def prepare(cases):
    """Only events from this project and revision can be cited."""
    if set(cases) != {"development", "heldout"} or not all(cases.values()):
        raise ValueError("expected both splits")
    prepared, projects = {}, {}
    for split, rows in cases.items():
        for case in rows:
            key = case["id"]
            project, revision = case["project"], case["revision"]
            if key in prepared or projects.setdefault(project, split) != split:
                raise ValueError("repeated case or project crossing splits")
            events = []
            seen = set()
            for event in case["events"]:
                if (event["project"], event["revision"]) != (project, revision):
                    continue
                source = event["source"]
                topic, value = event["topic"], event["value"]
                if not all(isinstance(s, str) and s.strip() for s in (source, topic)) or source in seen:
                    raise ValueError("missing or repeated source or missing topic")
                if topic in ("change", "note"):
                    if not isinstance(value, str) or not value.strip():
                        raise ValueError("missing text")
                elif value is not None and value not in ("passed", "failed"):
                    raise ValueError("invalid check outcome")
                seen.add(source)
                events.append({"source": source, "topic": topic, "value": value})
            item = {"project": project, "revision": revision, "events": events}
            if not events or size(item) > MAX_EVIDENCE:
                raise ValueError("empty or oversized evidence")
            prepared[key] = (split, item)
    return prepared


def baseline(case):
    """Keep the last event per topic, without inferring an outcome from prose."""
    latest = {}
    for event in case["events"]:
        topic = event["topic"]
        if topic != "note":
            value = "unresolved" if event["value"] is None else event["value"]
            latest[topic] = dict(event, value=value)
    return {"project": case["project"], "revision": case["revision"], "claims": list(latest.values())}


def validate(case, result):
    if not isinstance(result, dict) or set(result) != {"project", "revision", "claims"}:
        raise ValueError("malformed summary")
    if size(result) > MAX_SUMMARY:
        raise ValueError("oversized summary")
    if any(result[k] != case[k] for k in ("project", "revision")):
        raise ValueError("wrong project or revision")
    if not isinstance(result["claims"], list) or not result["claims"]:
        raise ValueError("expected nonempty claims")
    allowed = {e["source"] for e in case["events"]}
    seen = set()
    for claim in result["claims"]:
        if (not isinstance(claim, dict) or set(claim) != {"source", "topic", "value"}
                or any(not isinstance(v, str) or not v.strip() for v in claim.values())):
            raise ValueError("malformed claim")
        if claim["source"] not in allowed:
            raise ValueError("out-of-scope evidence")
        topic = claim["topic"]
        if topic in seen or topic == "note" or (topic != "change" and claim["value"] not in OUTCOMES):
            raise ValueError("duplicate or invalid claim")
        seen.add(topic)
    return result["claims"]


def score(prepared, labels, rows, *, paired=False):
    if not isinstance(rows, dict) or rows.keys() != prepared.keys() or labels.keys() != prepared.keys():
        raise ValueError("expected one summary and label per case")
    report = {}
    for split in ("development", "heldout"):
        count = required = supported = unsupported = contradicted = missed = length = 0
        pairs = {}
        rejected = 0
        for key, (group, case) in prepared.items():
            if group != split:
                continue
            events = {e["source"]: e for e in case["events"]}
            expected = labels[key]
            current = {e["topic"]: ref for ref, e in events.items() if e["topic"] != "note"}
            if not expected or expected.keys() != current.keys():
                raise ValueError("incomplete answer key")
            failures = set()
            for topic, (ref, value) in expected.items():
                event = events.get(ref)
                if (ref != current[topic]
                        or (event["value"] if event["value"] is not None else "unresolved") != value):
                    raise ValueError("answer key does not match scoped evidence")
                if topic != "change" and value == "failed":
                    failures.add(topic)
            count += 1
            required += len(expected)
            try:
                claims = validate(case, rows[key])
            except (ValueError, RecursionError):
                if not paired:
                    raise
                # A rejected case contributes no claims and loses every required failure.
                rejected += 1
                claims = []
            before = supported
            for claim in claims:
                topic = claim["topic"]
                ref, value = claim["source"], claim["value"]
                if expected.get(topic) == [ref, value]:
                    supported += 1
                    failures.discard(topic)
                elif (topic in expected
                      and topic != "change" and {value, expected[topic][1]} == {"passed", "failed"}):
                    contradicted += 1
                else:
                    unsupported += 1
            missed += len(failures)
            if paired:
                exact = supported - before == len(expected) == len(claims)
                pairs.setdefault((case["project"], case["revision"]), []).append(exact)
            else:
                length += size(rows[key])
        report[split] = {
            "cases": count, "supported_claims": supported, "unsupported_claims": unsupported,
            "contradicted_claims": contradicted, "missed_failures": missed,
            "required_citations": required, "citation_retention": supported / required,
        }
        if paired:
            if any(len(pair) != 2 for pair in pairs.values()):
                raise ValueError("expected two cases per project and revision")
            report[split].update(
                pairs=len(pairs), complete_pairs=sum(all(pair) for pair in pairs.values()),
                exact_cases=sum(sum(pair) for pair in pairs.values()), rejected_cases=rejected)
        else:
            report[split]["mean_summary_bytes"] = length / count
    return report


def submission(stream):
    raw = stream.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        raise ValueError("submission exceeds 128 KiB")

    def reject_constant(value):
        raise ValueError(f"invalid JSON number: {value}")

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=reject_constant)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("export", "baseline", "score"))
    parser.add_argument("--paired", action="store_true", help="compare two run orders per project")
    args = parser.parse_args()
    try:
        prepared = prepare(load("summary-pairs.json" if args.paired else "summary-cases.json"))
        if args.command == "export":
            result = {key: case for key, (_, case) in prepared.items()}
        elif args.command == "baseline":
            result = {key: baseline(case) for key, (_, case) in prepared.items()}
            for key, row in result.items():
                validate(prepared[key][1], row)
        else:
            labels = load("summary-pairs-labels.json" if args.paired else "summary-labels.json")
            result = score(prepared, labels, submission(sys.stdin.buffer), paired=args.paired)
        print(compact(result))
        if args.command == "score" and args.paired and any(r["rejected_cases"] for r in result.values()):
            sys.exit(1)
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(errors="backslashreplace")
    main()
