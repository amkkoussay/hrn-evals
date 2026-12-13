# Would predicting the next files save a read?

Replay 12 synthetic decisions with Python 3. This exercise counts file requests
a predictor might save or waste. It never prefetches files, loads a model,
reads real task logs or starts an agent.

## Compare the baselines

From the repository root, run

```sh
python -B scripts/retrieval/next_files.py export
python -B scripts/retrieval/next_files.py demand | python -B scripts/retrieval/next_files.py score
python -B scripts/retrieval/next_files.py frequency | python -B scripts/retrieval/next_files.py score
python -B -m unittest discover -s scripts/retrieval
```

Demand loading predicts nothing. Every useful file still needs an on-demand
read. Frequency ranks previously read files by descending read count, breaking
ties by ascending file ID. It stops at three and never pads the list with
unseen files.

| Split | Method | Hits | First hits | Misses | Wasted reads | Of which canceled | Correct abstentions |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Development | Demand | 0 | 0 | 6 | 0 | 0 | 2/2 |
| Development | Frequency | 4 | 3 | 2 | 6 | 3 | 0/2 |
| Held out | Demand | 0 | 0 | 6 | 0 | 0 | 2/2 |
| Held out | Frequency | 4 | 2 | 2 | 9 | 2 | 0/2 |

Each split has six tasks and six useful files across four of those tasks.
A hit is a useful file in the list. A first hit counts a task whose first
prediction is useful. A miss means the file still needs fetching. A wasted
read is any prediction outside the useful set. Count a file once per task.
Each split has two tasks with no useful file, including one canceled before
any file was needed. An empty prediction on either is a correct abstention.
Canceled reads are already included in wasted reads.

For example, the frequency rule finds both booklet files on `t07`. On `t08`,
the file describing bleed falls below the three-file cutoff on a tie. On
`t09`, the allowed filenames alone answer the question, so even one predicted
read is wasted. This baseline does not justify enabling prefetch. The replay
assumes a useful prediction would be available when needed. It measures
neither latency nor downstream task success.

## Score saved predictions

Give a predictor only the export. Keep the [snapshots](../scripts/retrieval/next-files.json)
and [later evidence](../scripts/retrieval/next-files-labels.json) outside its
working directory. Use Kiln and Pond for development and reserve Press and
Tram for the held-out comparison. These cases are public. Use new projects
after tuning on the held-out results.

Each task entry supplies the project, revision, request (`task`), a `files` map
of currently permitted file IDs to short descriptions and the `history` of
prior reads in chronological order. Each snapshot uses its own step numbers.
Only reads strictly before the decision that still match an allowed file at
this revision survive. For example, `t07` excludes a different project's
`core.py`, an earlier `trim.py` and a revoked `notes.md`. Only the scorer opens
the later evidence, which records task outcomes and the reason each useful
file was needed. A predictor cannot grant access. A live system would still
need to recheck permissions and freshness before opening a file.

Return a UTF-8 JSON object with the same task IDs exactly once. Each value
has exactly `project`, `revision` and `files`. Echo both scope fields even for
an empty list. List up to three distinct permitted IDs in rank order. For
example, the frequency entry for `t07` is

```json
{
  "project": "press",
  "revision": "r3",
  "files": ["press/r3/test_core.py", "press/r3/core.py"]
}
```

Pipe the complete object to `python -B scripts/retrieval/next_files.py score`.
The same interface can compare saved rankings from a graph, embeddings or a
learned predictor. None of those methods ran here.
