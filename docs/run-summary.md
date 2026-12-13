# Can a shorter summary preserve failed checks?

This offline exercise compares typed summaries against eight synthetic run histories
from six projects. Use the same evidence for an extractive baseline, a conventional
generator or a future Next-Concept Modeling candidate. It measures the claims a
candidate returns. It cannot judge an explanation in free text or show how much
time a model saves. No checkpoint or agent is needed.

## Run locally

From the repository root with Python 3, export only the evidence to a candidate.
Keep the scoring files out of its working directory. Both splits are public, so
use fresh projects for a decision after tuning on these examples.

```sh
python -B scripts/retrieval/summary.py export
python -B scripts/retrieval/summary.py baseline | python -B scripts/retrieval/summary.py score
python -B -m unittest discover -s scripts/retrieval
```

The first command reads [the cases](../scripts/retrieval/summary-cases.json)
and filters events to the target project and revision. The second runs the
extractive baseline. Only the scorer opens [the answer key](../scripts/retrieval/summary-labels.json).
To compare another candidate, pipe its JSON response to the same `score` command.
Record the model, settings, runtime, memory use and any rejected outputs separately.

## Input and response

The export is a UTF-8 JSON object keyed by case ID. Each case contains `project`,
`revision` and an `events` array ordered from oldest to newest. Each event
has a case-local `source`, a `topic` and a `value`. A source only identifies a
record together with its case, project and revision. `note` is background prose.
For each remaining topic, use the most recent event, even when it replaces a pass
with a failure. Copy the change verbatim. Keep each check's `passed` or `failed`
value, and represent a missing result (null) as `unresolved`.

Return the same case IDs exactly once. For example, the entry for `d1` is

```json
{
  "project": "cedar",
  "revision": "r6",
  "claims": [
    {"topic": "change", "source": "run-2/change", "value": "Return bins are grouped by branch."},
    {"topic": "tests", "source": "run-2/tests", "value": "passed"}
  ]
}
```

Use exactly these fields and at least one claim per case. Empty strings, duplicate
keys or topics, notes as claims, wrong scope and unknown sources invalidate the
submission. Each exported case must fit in 8 KiB and each response in 1 KiB.
Count the entire case value including citations in compact UTF-8 JSON, without
ASCII escaping or the enclosing case ID. The scorer also caps the entire
UTF-8 submission at 128 KiB before parsing, including whitespace and escapes.

## Reading the result

- A supported claim matches the current topic, value and citation. Retention
  divides supported claims by all required citations, including omitted ones.
- An opposite pass or fail is a contradiction. Other mismatches are unsupported,
  including a guessed outcome for an unresolved check or a correct value cited
  to an unrelated record. These three claim counts are disjoint.
- A missed failure is a required failed check with no exact supporting claim.
  Two failing checks in one run count separately.

The baseline keeps the latest event for each non-note topic. This simple rule
matches the fixture contract exactly, so the scores below check the grader.
They establish no result for a learned generator.

| Split | Cases | Supported / required | Contradictions | Unsupported | Missed failures | Mean bytes |
|---|---:|---:|---:|---:|---:|---:|
| Development | 4 | 8/8 | 0 | 0 | 0 | 189.5 |
| Held out | 4 | 10/10 | 0 | 0 | 0 | 216.75 |

Change the latest failed test to a pass and keep the real citation.

```sh
python -B scripts/retrieval/summary.py baseline | python -c "import json,sys; x=json.load(sys.stdin); x['h1']['claims'][0]['value']='passed'; print(json.dumps(x))" | python -B scripts/retrieval/summary.py score
```

Held-out retention falls to 9/10 with one contradiction and one missed failure.
Development scores stay the same.
