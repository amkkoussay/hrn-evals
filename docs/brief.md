# Checking a project brief offline

Kiln v1 is a synthetic export project frozen at revision `r2`. A brief should tell
someone returning to the project what changed, which check needs attention,
the current batch size, the code relationship if known and one suggested action.
The grader checks structured claims. It never runs the action.

Run from the checkout root with Go 1.26 and Git Bash or bash.

```bash
go test -count=1 -run '^TestBrief' ./scripts/
base=fixtures/brief
go run ./$base/checks/grade < "$base/checks/expected.json"
```

## What goes into a brief

Give the author only `snapshot.json` and, when available, `index.json` under
`fixtures/brief/`. They hold typed excerpts from the two revisions
and an optional code index. The file spans are inclusive line numbers in the
fictional project. All evidence is inline. No path in an answer is opened.
Keep `checks/` separate. It holds the expected brief, a different project with
overlapping source IDs, and the grader.

Supply a JSON array on stdin with one record per topic. Each record has five
nonempty string fields, each present once.

| Field | Meaning |
|---|---|
| `project`, `revision` | `kiln`, `r2`. An earlier revision is stale. |
| `source` | Exact run/check ID or file span within that revision. |
| `topic` | One of `change`, `quoted-row`, `batch-size`, `caller`, `proposal`. |
| `value` | Exact typed value. The proposal in the answer key is a suggestion justified by the failing check. |

With no current evidence for a fact, give `"source":"none","value":"unknown"`.
If the check is withheld, abstain on both its outcome and the proposal.
To replay without code evidence, replace the caller's source and value this way
and pass `-no-index`, leave out the index file or supply an empty array.
A malformed index fails.

The grader prints a verdict for each topic and exits zero only for a complete
brief with support or justified abstentions. A real citation to an unrelated fact
gets `does not address`. An opposite outcome gets `contradicts`. Disagreement
between current sources gets `conflict`, even if the answer cites one correctly.
Unknown references, missing answers and claims about the excluded project fail.

## Offline baseline

Kiln v1 pins the SHA-256 of the concatenated bytes of `snapshot.json`,
`index.json`, `checks/expected.json` and `checks/excluded.json`, in that order.

```text
35528723b51ba28d85b8539a36285e7a798217ea816af364b36b696ddcf8631c
```

Measured with Go 1.26.4 on Windows, all 36 cases matched their expected
verdicts. Seven valid briefs passed, including abstentions when the guide lost
the answer line, the check was withheld or the index was absent. Twenty-nine invalid cases
failed. The tests also mix the excluded project into the evidence and check
that its distinctive text cannot pass or appear in diagnostics.

This checks the grader against known answers. No model or retrieval service
ran. Free prose, retrieval quality and live permission enforcement are untested.
