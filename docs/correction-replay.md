# What did the agent know before the correction?

This offline replay asks the same question about Tuesday at two evidence
cutoffs. On Tuesday the only recorded evidence says the deadline is June 12.
On Thursday a correction says it was June 15, effective from Tuesday. The
question and the day it asks about stay fixed; only what records the agent
could have seen changes. The Tuesday answer must cite the original record,
the Thursday answer the correction, and a Tuesday answer citing Thursday's
record receives no credit. It is a synthetic fixture, not a memory service.

## Run locally

From the repository root with Python 3. No credentials, network access or
model is needed:

```sh
python -B scripts/retrieval/correction.py export
python -B scripts/retrieval/correction.py baseline | python -B scripts/retrieval/correction.py score
python -B -m unittest discover -s scripts/retrieval -p 'test_correction.py'
```

The export reads [the fixture](../scripts/retrieval/correction-cases.json)
and, per cutoff, keeps only records recorded no later than that cutoff, so
the Tuesday export cannot contain the Thursday correction. Fixtures and
expected answers stay separate: only the scorer opens
[the answer key](../scripts/retrieval/correction-labels.json). To grade
another candidate, pipe its JSON answers (one `topic`/`source`/`value`
claim per cutoff) to the same `score` command. Citing a record outside the
export rejects that cutoff with zero credit and exits 1.
