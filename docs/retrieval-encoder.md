# Replay saved text encoder vectors

Use the [original](retrieval.md) or [six-project](retrieval-projects.md) export to compare
a candidate such as a trained Text-JEPA context encoder, Nomic or Qwen. The evaluator
reads plain JSON. It never imports a candidate or loads a checkpoint.
Only the scorer needs labels.

## Preparing an exchange

Choose one dataset and freeze the cosine floor using separate development data before
examining held-out results. Export from the repository root with Python 3.

```sh
python -B scripts/retrieval/replay.py export --dataset projects > scoped.json
```

Give the external encoder only that export. Keep the saved vectors outside Git.
For each question encode the query and its allowed passages. Record the original inputs
and encoder settings at encoding time. A passage repeated under another question needs
a record in that scope too. Reuse an embedding only when its input and encoding procedure
are identical, including any query context. Preserve the exchange for later cutoff tests.

The `scoped-vectors-v1` object has exactly `format`, `encoder` and `rows`. The encoder
metadata applies to every vector. Supply a model name, immutable revision, pooling
method and preprocessing as nonblank printable strings. Include tokenizer, truncation,
prefixes and normalization where applicable. Supply one positive integer `dimensions`.
For example, the pinned bridge uses this `metadata.json`.

```json
{
  "name": "sentence-transformers/all-MiniLM-L6-v2",
  "revision": "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
  "pooling": "masked mean, L2",
  "preprocessing": "bridge a288aa660fcb08d8611cabfb13d7e0ba84e3ad14 tokenizer 256",
  "dimensions": 384
}
```

Use a separate UTF-8 JSON exchange per configuration. Each vector is a nonzero array of that
many finite numbers. Use JSON numbers representable as finite Python floats.

The following example packages existing vectors. In a separate working directory put
`scoped.json`, `vectors.json` (same shape and IDs as the export with every text replaced
by its vector) and `metadata.json` (the encoder object). Make this checkout's
`scripts/retrieval` available on `PYTHONPATH`. Use the export that actually produced the
vectors. Regenerating bindings against a different export would defeat the stale input check.

```python
import json
from pathlib import Path
import encoder
import replay

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=replay.unique)

inputs, saved, meta = map(read, ("scoped.json", "vectors.json", "metadata.json"))
rows = {}
for key, batch in saved.items():
    case = inputs[key]
    rows[key] = {
        "query": encoder.bind(meta, key, case, None, batch["query"]),
        "passages": {ref: encoder.bind(meta, key, case, ref, vector)
                     for ref, vector in batch["passages"].items()},
    }
print(json.dumps({"format": encoder.FORMAT, "encoder": meta, "rows": rows}, allow_nan=False))
```

Save stdout as `exchange.json`. Every record contains exactly `vector` and `sha256`.
The lowercase hex digest covers the ASCII bytes of the following Python JSON encoding,
without a trailing newline. `case` is the full exported question including its passage map.
`ref` is null for a query or the passage ID for a passage. Keep integer and float
representations distinct, for example `1` and `1.0`.

```python
json.dumps(["scoped-vectors-v1", meta, key, case, ref, vector],
           sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
```

The evaluator reconstructs the scoped inputs locally and rejects stale bindings, duplicate
keys, malformed records and extra or missing IDs. The digest checks consistency. It cannot
authenticate an encoder or prove which inputs or weights the producer used.

## Replay and score

Run from the checkout with paths to the saved files. Use the same dataset throughout.
Replace the example floor with the one fixed for the candidate.

```sh
python -B scripts/retrieval/encoder.py --dataset projects --min-cosine 0.7 < exchange.json > report.json
python -c 'import json,sys; r=json.load(sys.stdin); r["collapsed"] and sys.exit("Collapsed representations"); print(json.dumps(r["rankings"]))' < report.json > ranked.json
python -B scripts/retrieval/replay.py score --dataset projects < ranked.json
```

Inspect the report before using the rankings. It records the dataset, encoder metadata,
floor and diagnostics. As in the bridge replay, rank unit vectors by cosine rounded to
12 decimal places. Include the floor, break ties by passage ID and return at most three
IDs. An empty list means abstention.

`query_spread` gives the largest pairwise cosine distance between queries within each
project. `passage_spread` does the same for allowed passages per question. Both use
the ranking precision. If any group has zero spread, `collapsed` is true even when
the vectors have different lengths before normalization. The rankings remain available
to diagnose ties. Exclude such a run from quality comparisons. Positive spread alone
cannot establish that the vectors discriminate relevant passages.

At the pinned [MiniLM bridge settings](retrieval.md#replay-local-bridge-embeddings)
and a floor of 0.7, replaying its saved 384-dimensional vectors matched the bridge's
ordered IDs on all 48 project questions, including empty lists. Both split score
reports matched and no group collapsed. This checks replay parity only. It supplies
no new model, training result, runtime integration or evidence of improved retrieval.
