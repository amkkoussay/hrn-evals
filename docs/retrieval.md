# Did the retriever supply the evidence?

Run these commands from the repository root with Python 3 and SQLite FTS5. They need no
agent, account, model, network connection or package install.

```sh
python -B -m unittest discover -s scripts/retrieval
python scripts/retrieval/replay.py fts5 | python scripts/retrieval/replay.py score
```

## Inputs and comparison

The two invented projects in `scripts/retrieval/cases.json` have six questions each.
Atlas is for development. Brio is held out by project. Each project's original wording
and paraphrases stay together. The published examples are a regression check. Use fresh,
unseen projects to evaluate any system tuned after inspecting these examples.

Run `python scripts/retrieval/replay.py export` to get the input for another retriever.
For each question ID it emits the query and only the allowed passages for that project
and revision. Each passage is one whole line, identified by `project/revision/document:line`
with lines numbered from one. Rank each question independently. Keep the fixture files,
which also contain stale and excluded documents, and the separate `labels.json` answer key
outside the retriever. The baseline uses only the same exported input in memory.

Return a JSON object mapping every question ID to an ordered array of zero to three distinct
passage IDs. Use an empty array to abstain. For example, the entry for a single question
might be `"a1": ["atlas/r4/ops:1", "atlas/r4/ops:2"]`. Pipe the full object into
`python scripts/retrieval/replay.py score`. A missing, extra or duplicate question, an
out-of-scope ID, a stale revision or a repeated passage makes the submission invalid.
Keep the fixture revision fixed for all comparisons.

## Reading the report

FTS5 joins the question's words with OR, ranks matching text by the default BM25 score
and breaks ties by passage ID. It abstains only when there are no matches. Each answerable
question has one exact supporting line. Returning a different line in the correct guide
earns no credit. A related guide also cannot answer a question about an absent source.

Each split reports recall at three (hits divided by answerable questions), precision
(hits divided by all returned passages, including distractors on unanswerable questions)
and abstention (empty lists divided by unanswerable questions). Precision is null when
no passage is returned. The misses list includes both missed answers and false positives.

For a concrete smoke check, Python 3.13 with SQLite 3.50.4 returned the supporting line for
four of four Atlas questions and three of four Brio questions. It returned 15 and 14 passages
respectively and abstained on one of two unanswerable questions in each split. In Brio it
missed the compilation paraphrase and returned related text for a question about who
can download the audit log. Neither the speed of a model nor the quality of its final
answers is measured here. No performance comparison is claimed.
