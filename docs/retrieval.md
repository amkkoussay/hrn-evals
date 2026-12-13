# Did the retriever supply the evidence?

Run these baseline commands from the repository root with Python 3 and SQLite FTS5. They need no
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

For other encoders, [replay saved vectors](retrieval-encoder.md) against the same export
and check for collapsed representations before scoring.

## Replay local bridge embeddings

The opt-in replay reads the scoped export on stdin and submits one batch per question to
the PHP/Python bridge's `embed` task in-process. Each batch contains the query and only
its allowed passage texts. It normalizes the returned vectors, rounds cosine similarity
to 12 decimal places, keeps scores at or above the specified floor, and breaks ties by
passage ID. Every question gets up to three IDs or an empty list. `lexical` explicitly
selects the bridge's `hashing-bow-not-a-model` demo. `onnx` requires the local MiniLM
files and runtime and fails if they cannot be used.

Use a checkout of [the bridge](https://github.com/cristiangirlea/php-python-ai-bridge)
at `a288aa660fcb08d8611cabfb13d7e0ba84e3ad14`. For a fresh Linux cache, put the checkout
directly under a private parent directory created with `mktemp -d`. Set `BRIDGE_CHECKOUT`
to the checkout's absolute path and run the following from the eval repository root. Docker
Compose's `fetcher` downloads the hash-locked Linux wheels and the two files for
`sentence-transformers/all-MiniLM-L6-v2` at Hugging Face revision
`1110a243fdf4706b3f48f1d95db1a4f5529b4d41`. The bridge verifies both model files
against their pinned SHA-256 hashes. Skip the two fetch commands if the pinned files
and wheels are already cached. The bridge fetcher runs as container UID 65532. The
recipe creates a writable `.cache` for a fresh checkout. For an existing cache, ensure
that UID can write to it before acquisition. The model runs inside the bridge's
isolated container with the scoped export mounted read-only and no server or remote
model API.

```sh
(
  set -eu
  bridge=$(cd "${BRIDGE_CHECKOUT:?Set BRIDGE_CHECKOUT to the pinned bridge checkout}" && pwd -P)
  scratch=$(mktemp -d)
  cp scripts/retrieval/replay.py scripts/retrieval/semantic.py "$scratch/"
  python -B scripts/retrieval/replay.py export > "$scratch/scoped.json"
  chmod a+rx "$scratch"
  chmod a+r "$scratch/replay.py" "$scratch/semantic.py" "$scratch/scoped.json"

  BRIDGE_TOKEN=$(python -c 'import secrets; print(secrets.token_urlsafe(36))')
  export BRIDGE_TOKEN
  compose() { docker compose -p hrn-semantic-replay -f "$bridge/docker/compose.yaml" "$@"; }
  if [ ! -e "$bridge/.cache" ]; then
    if [ "$(stat -c '%a:%u' "$bridge/..")" != "700:$(id -u)" ]; then
      printf '%s\n' 'Put the bridge checkout directly under a private directory created with mktemp -d.' >&2
      exit 1
    fi
    mkdir -m 0777 "$bridge/.cache"
  fi
  compose run --rm --no-deps fetcher python -m pip download --require-hashes \
    --only-binary=:all: --dest /cache/wheels -r requirements-model.lock
  compose run --rm --no-deps fetcher python -c \
    "from scripts.fetch_model import fetch, MODELS; print(fetch('embed', MODELS['embed'])['revision'])"

  compose run -T --rm --no-deps -v "$scratch:/replay:ro" model-worker sh -ec '
    python -m pip install -q --require-hashes --no-compile --no-index --find-links=/cache/wheels \
      --only-binary=:all: --target /deps -r requirements-model.lock
    exec python -B /replay/semantic.py --backend onnx --model-dir /cache/models --min-cosine 0.7 \
      < /replay/scoped.json
  ' > "$scratch/onnx.json"
  PYTHONPATH="$bridge/worker" python -B scripts/retrieval/semantic.py \
    --backend lexical --min-cosine 0.2 < "$scratch/scoped.json" > "$scratch/lexical.json"
  python -B scripts/retrieval/replay.py score < "$scratch/onnx.json"
  python -B scripts/retrieval/replay.py score < "$scratch/lexical.json"
  python -B scripts/retrieval/replay.py fts5 > "$scratch/fts5.json"
  python -B scripts/retrieval/replay.py score < "$scratch/fts5.json"
)
```

The demo needs only the bridge source and standard-library Python. To run it on its own,
export `scoped.json` and run the lexical command and its scorer without the Compose commands.

Before ranking Brio, each bridge backend replayed only Atlas at floors from 0.0 to 0.9
in steps of 0.1. To reproduce selection, export only the development project with
`replay.prepare`, rank that subset at each floor, and supply empty lists for Brio to
complete the scorer's required input. Use only its development report. Maximize
exact-line hits, then correct abstentions, then precision (count null as zero), then
the floor. The resulting floors were 0.7 for ONNX and 0.2 for the demo. Those floors
were fixed before running the full scoped export. FTS5 used its existing match rule.

### Frozen fixture results

Three repetitions per arm produced identical rankings within each arm. The bridge arms
ran on one machine in a network-isolated Linux container with Python 3.12.14,
ONNX Runtime 1.32.0, Tokenizers 0.23.3 and NumPy 2.5.5. FTS5 ran with Python 3.13.7
and SQLite 3.50.4. The table gives measured counts and precision on the frozen fixture.

| Arm | Split | Recall at 3 | Returned | Precision | Correct abstentions | Misses |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| FTS5 | Atlas | 4/4 | 15 | 4/15 | 1/2 | `a5` |
| FTS5 | Brio | 3/4 | 14 | 3/14 | 1/2 | `b2`, `b5` |
| Hashing demo | Atlas | 4/4 | 13 | 4/13 | 1/2 | `a5` |
| Hashing demo | Brio | 3/4 | 11 | 3/11 | 1/2 | `b2`, `b5` |
| MiniLM ONNX | Atlas | 4/4 | 6 | 4/6 | 2/2 | None |
| MiniLM ONNX | Brio | 3/4 | 3 | 3/3 | 2/2 | `b2` |

All three missed the compilation paraphrase (`b2`). MiniLM abstained on it while the
other arms returned distractors. FTS5 and the demo also returned related passages
for the unavailable import journal retention (`a5`) and audit log downloader (`b5`).
MiniLM abstained on both unavailable answers. These counts describe the two small
synthetic projects. They provide no estimate of ranking quality on real histories,
answer quality, runtime or cost. The [publication gate](publication-gate.md) requires
paired uncertainty evidence for a quality claim.
