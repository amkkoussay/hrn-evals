# Passage retrieval on six new projects

Use this set to check a retrieval rule chosen on the [original projects](retrieval.md).
It contains 48 synthetic questions. Set thresholds and tie rules before looking at
held-out results. Keep each project's paraphrases together. Once you tune on these
results, treat the projects as regression cases and use new material for evaluation.

From the repository root, with Python 3 and SQLite FTS5, run

```sh
python -B scripts/retrieval/replay.py export --dataset projects
python -B scripts/retrieval/replay.py fts5 --dataset projects | python -B scripts/retrieval/replay.py score --dataset projects
```

Omit `--dataset` for the original Atlas and Brio replay. Use the same dataset on
both sides of the comparison. The scorer rejects a submission from the other set.
Give a retriever only the export. For each question it contains the query and eight
allowed passages at the selected revision. Return at most three distinct IDs in
rank order or an empty array. All methods use the [same scoring rules](retrieval.md#reading-the-report).

## Frozen cases

The project split was fixed before writing the question variants. Each project has
two pairs of questions about the same evidence in different words, one more
answerable question, and three questions that require an empty list. The table
identifies the three reasons to abstain.

| Project | Split | Excluded source | Missing answer line | Missing guide |
| --- | --- | --- | --- | --- |
| Cedar | Development | c1 | c7 | c6 |
| Fresco | Development | f4 | f2 | f8 |
| Harbor | Held out | h5 | h1 | h6 |
| Mosaic | Held out | m3 | m1 | m8 |
| Pollen | Held out | p2 | p5 | p7 |
| Relay | Held out | r5 | r6 | r1 |

For example, the current Relay archive guide says when recordings move to the
vault. It never gives a retention period. Only a later revision does. An earlier
revision also names a different mixer channel for remote guests. Neither revision
is eligible, even if it matches the wording better.

In `scripts/retrieval/`, `projects.json` holds the questions, source policy and
documents. Only the scorer opens `projects-labels.json`. Each positive label
identifies one whole line by its project, revision, document, line number and exact
text. An adjacent line earns no credit. The tests check isolation and exact quotes.
Deciding whether a sentence actually answers a question still requires reading it.

## Baseline

With this fixture and the unchanged FTS5 ranking, development returned the correct
line for 7 of 10 questions and correctly abstained on 2 of 6. The four held-out
projects returned 16 of 20 and 2 of 12 respectively. Of 78 held-out passages
returned, 16 were exact hits. This measures retrieval on short synthetic guides.
It does not measure generated answer quality, production latency or cost.
