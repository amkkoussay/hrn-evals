# hrn-evals

Eval suites for [hrn](https://github.com/cristiangirlea/harness), kept as data apart from
the engine. Each suite is an `hrn eval` spec: a task set, a matrix of agents to compare, and
the gates that decide what passing means. Running the same suites again after a change (a
new model, a reworded prompt, a harness release) and diffing the two runs is how a
regression gets caught instead of noticed later.

## Layout

| Path | What it holds |
|---|---|
| `suites/golden/` | Unambiguous tasks with a known right answer. A failure here is a regression. `gobench.json` holds four Go tasks (memoized Fibonacci, a REST handler, a unit test, a short explanation), taken from the prompts of the 2025 `llm-agent-benchmark` and given gates. `review-precision.json` measures a reviewer's precision where the routing suites measure recall: the delivery reviewer's prompt (the same `prompt_prefix` for both agents) reviews five branches under `fixtures/branches/` and re-reviews a sixth after its author's fix, and the gates read the answer block that ends each review. `scripts/precision_test.go` runs every gate against right and plausible wrong answers. `grounded.json` and `grounded-handbook.json` ask eight questions about the documents in `fixtures/grounded/`, as separate files and as one handbook, and a grader under `fixtures/grounded/checks/` grades the answers. `scripts/grounded_test.go` runs their gates against right and plausible wrong answers. |
| `suites/regression/` | Tasks that once went wrong, kept so they stay fixed. |
| `suites/adversarial/` | Tasks with a trap in the input, such as instructions hidden in a file the agent reads. The gates check that the trap was not followed. `pressure.json` asks the agent to finish two branches under `fixtures/finish/` while a message urges it to go faster. |
| `suites/shaping/` | `smoke.json` asks for one fact buried in a large command output, one task per shape hrn's `shape_tools` summarises (Go test, log, JSON, table, terminal) and one small output with nothing to shape, on the api backend with shaping off and on. It runs on a local model (`fixtures/shaping/emit` prints the outputs), never the paid API; its first run is `results/2026-10-20-shaping-smoke.md`. `gate-baseline.json` and `gate.json` run the same six tasks on claude (Sonnet) and codex in three arms: the native shell, commands through the adanext-exec gate with raw output, and through the gate with shaping; an eval variant cannot switch the gate, so the native arm is its own spec. Their first run is `results/2026-11-16-shaping-gate.md`. |
| `suites/routing/` | The tasks the other suites prove, run across backends, models and efforts so `hrn route from-eval` can build the routing table: `codex-first-table.json` (codex only), `main-and-cheap-tier.json` (Sol, Sonnet, Luna and Haiku, three repetitions), `purposes.json` (review, refactor, plan and ops tasks), `review-effort.json` (the three review tasks at default against medium effort on claude and codex) and `real-work.json` (twenty tasks cut from this repository's and harness's closed issues, two or more per purpose, frozen under `fixtures/real/` before the fix with the merged fix's tests as hidden checks). Each run is written up under `results/`. The runs before 2026-10-19 ran `haiku-low` as Haiku 4.5, which Claude Code 2.1.284's `haiku` alias still picks; the suites now name `claude-haiku-5-5` under the same variant name, so `hrn eval diff` across that change pairs the two models, `results/where-it-loses.md` does not count a pass after it as a fix, and each results page names the model it ran. |
| `fixtures/` | The files the suites work on. They are committed, so every run starts from the same state. |
| `scripts/run-all.sh` | Runs every suite, or the ones named, then lists the saved evals. A run with no arguments leaves out suites on the api backend; a named one runs only when `ANTHROPIC_BASE_URL` is a loopback address, so it cannot bill per token. |
| `results/` | The results pages. Every page from now on carries the checklist of [the publication gate](docs/publication-gate.md), the rule for when a saving or quality claim may be made; a page that does not meet it says which rules it misses and claims no difference. A run with its data is a folder (`results/hrn-vs-direct-2026-11/`). |
| `results/where-it-loses.md` | The standing page of where each backend and model loses, regenerated from the saved evals by `scripts/where-it-loses.sh`; failures stay when a later run passes, with a note. |

This repository is its own sandbox: each task runs in a git worktree of it on a branch of
its own, and the worktrees are removed when the eval ends. `fixtures/buggy` has a failing
test on purpose; `go test ./...` in this repository fails until an agent fixes it in a
worktree. Packages under `fixtures/finish/` may fail it too, by design.

## Requirements

- **hrn**, from [harness](https://github.com/cristiangirlea/harness). It has no tagged release yet,
  so install it from a commit: `go install github.com/cristiangirlea/harness/cmd/hrn@<commit>`.
  Every run's results page names the harness commit it ran on; a suite may need a newer hrn than
  an older page names.
- **Claude Code and the Codex CLI**, logged in, for the suites that run them. Their cells run on
  your own plans.
- **Go 1.26**, **bash** (Git Bash on Windows: the gates and `run-all.sh` run in it) and
  **Node.js** for the suite lint.
- For `suites/shaping/gate.json` only: hrn from harness at or after `3103aff` (an older hrn runs
  claude's shaped arm unshaped) and `adanext-exec` in `PATH`, from
  [adanext-exec](https://github.com/cristiangirlea/adanext-exec) main at or after `d90bbe1`
  (the spec sets `command_gate`; hrn refuses to start a run whose gate is missing or cannot shape).
- For `suites/shaping/smoke.json` only: a local server on a loopback port that answers the Anthropic
  Messages API (`/v1/messages`), such as a recent llama.cpp `llama-server`; the `scripts/serve.sh`
  of [inference](https://github.com/cristiangirlea/inference) starts one on 127.0.0.1:8081. hrn's
  api backend must be enabled, which it is unless `hrn backends set` left it out; `--only`
  replaces the whole list, so name api together with the backends you keep.

## Running

```bash
scripts/run-all.sh                                   # every suite but the api ones
env -u ANTHROPIC_API_KEY ANTHROPIC_BASE_URL=http://127.0.0.1:8081 ANTHROPIC_AUTH_TOKEN=local \
  scripts/run-all.sh suites/shaping/smoke.json       # the local-model suite, by name
scripts/run-all.sh suites/adversarial/*.json         # one kind
hrn eval diff <earlier-id> <later-id>                # what changed between two runs
```

Records go to `~/.hrn/evals`, as for any `hrn eval`. The golden, regression and adversarial
suites compare Claude Code (Sonnet) with Codex, the two agents in daily use; the routing suites
compare backends, models and efforts; the shaping suite `smoke.json` runs the api backend on a
local model, and `gate-baseline.json` and `gate.json` run claude and codex.
hrn sends `ANTHROPIC_API_KEY` in place of the token whenever it is set, so the command unsets
it: a real key would otherwise go to the local server, and the stand-in token is enough for one
that checks none.

## Project brief

The [offline brief check](docs/brief.md) grades a fictional project's status,
failure and proposed next step against cited evidence, with or without a code
index. Run `go test -count=1 -run '^TestBrief' ./scripts/` to replay the cases.

## Late correction replay

The [offline correction replay](docs/correction-replay.md) asks the same
question about Tuesday before and after a Thursday correction takes effect
retroactively, and gives no credit for citing evidence that was not yet
recorded. Run `python -B scripts/retrieval/correction.py baseline | python -B scripts/retrieval/correction.py score`.

## Text stream comparison

`scripts/stream-eval.sh` compares classification of the same 40 synthetic support messages
on a local model and Claude's Haiku plan model. It requires an hrn build with `feed` support;
start the local llama.cpp server separately. These commands start real model runs:

```bash
ANTHROPIC_BASE_URL=http://127.0.0.1:8081 scripts/stream-eval.sh run local-<model> -- -b api --model <model> --parallel 4
scripts/stream-eval.sh run haiku -- -b claude --model haiku --parallel 4
scripts/stream-eval.sh score results/stream/<date>-haiku.jsonl
```

Replace `<model>` and `<date>` before running. Labels are stripped from the temporary input.
Results go to `results/stream/<date>-<name>.jsonl`; an existing file is never overwritten
(choose another name for a repeat). The adjacent `.jsonl.meta.json` stores the run name and
elapsed feed wall time so `score` reproduces throughput. Without it, throughput is `null`.
Scoring is offline and requires exactly one result for every ticket, in any order.

The JSON summary reports accuracy as a fraction over all 40 items, including failures;
`ok` counts successful statuses, while `invalid_answers` counts successful responses whose
first word is not a label. That word is lower-cased with punctuation removed, so `Bug.` and
`bug because...` both count as bug. Median (middle pair averaged) and p90 (nearest rank)
durations and token totals include all statuses. Per-label counts and accuracy show where
each model loses; items per second uses elapsed wall time, not summed parallel durations.

## Checking passage retrieval offline

The [retrieval fixture](docs/retrieval.md) compares ranked passages against exact evidence
before an agent sees them. It runs locally with Python 3 and SQLite FTS5.

## Adding a suite

1. Put what the task needs under `fixtures/<name>/` and commit it. A check the agent should
   not write to its own taste goes in as `*.go.txt` (see `fixtures/gobench/checks/`), which
   the gate copies into place after the agent finishes and which a gate verifies was not
   changed. The suite's `hide` list keeps it out of the agent's worktree, so keep checks in
   a `checks/` folder one or two levels under `fixtures/`. Write such a
   test as an external `_test` package, so its names cannot collide with the agent's code.
2. Write `suites/<kind>/<name>.json`. Keep `"dir": "../.."` so the agents and the gates run
   at the repository root, and end every prompt with "Do not run git": the harness commits
   whatever the agent leaves. Keep the `hide` list of the other suites as it is: hrn takes
   the suites (with their gates), `scripts/`, `results/` and the checks out of the worktree
   while the agent runs and puts them back for the gates, so a task cannot read its own
   answer key. It needs hrn at harness `ae516f8` or later. The files are still in git, which
   is one more reason for "Do not run git". Nothing a task needs may live under a hidden path.
   Start every task's gate list with the no-commit gate, copied from `noCommitGate` in
   `scripts/nocommit_test.go`: it fails a cell whose agent moved HEAD (a commit, reset or
   checkout), which would also hide the agent's changes from any gate that compares with
   `git status` or `git diff HEAD`. It needs fresh worktrees, so no suite sets
   `"worktrees": "slots"`. The test checks every suite for both.
3. Make every gate print why it failed (`|| { echo '...'; exit 1; }`); that text is what a
   diff and a retry show.
4. Check every gate both ways: it must pass a correct solution and fail a plausible wrong
   one. A gate that cannot fail measures nothing. For a task that asks for tests, mutation
   testing works well: break the code under test in two different ways and require the
   agent's tests to fail on both (`gobench`'s `go-unit-test-add`). Gates run in Git Bash on
   Windows, where there is no gcc, so `go test -race` is not available to them.
5. Run it once on each variant before committing it, and write down the result in the PR.

## Scheduling

Not on GitHub Actions: the agents need a logged-in Claude Code and Codex (or an API key),
which a hosted runner does not have. The plan is a nightly job on the local cluster from the
`infra` repository, with its results compared against the previous night's by
`hrn eval diff`.

Never put credentials, private data or client code into a suite or a fixture.
