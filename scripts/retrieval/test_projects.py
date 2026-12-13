import hashlib
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

import replay


def run(*args, stdin=None):
    return subprocess.run([sys.executable, "-B", replay.__file__, *args],
                          input=stdin, capture_output=True, text=True)


class ProjectsTest(unittest.TestCase):
    def setUp(self):
        self.spec = replay.load("projects.json")
        self.labels = replay.load("projects-labels.json")
        self.inputs = replay.prepare(self.spec)

    def test_scoped_export(self):
        self.assertEqual({name: case["split"] for name, case in self.spec.items()}, {
            "cedar": "development", "fresco": "development", "harbor": "heldout",
            "mosaic": "heldout", "pollen": "heldout", "relay": "heldout",
        })
        self.assertEqual(len(self.inputs), 48)
        self.assertEqual(self.labels.keys(), self.inputs.keys())
        for project, case in self.spec.items():
            rev = case["revision"]
            docs = case["documents"]
            current = docs[rev]
            self.assertEqual(set(case["allowed"]), set(current) - {"restricted"})
            self.assertEqual(len(case["queries"]), 8)
            excluded = {line for r, sources in docs.items() for name, lines in sources.items()
                        if r != rev or name == "restricted" for line in lines}
            self.assertEqual(len(excluded), 3)
            for key, query in case["queries"].items():
                row = self.inputs[key]
                self.assertEqual(set(row), {"query", "passages"})
                self.assertEqual(row["query"], query)
                self.assertEqual(len(row["passages"]), 8)
                for ref, text in row["passages"].items():
                    prefix, name, source = ref.split("/")
                    self.assertEqual((prefix, name), (project, rev))
                    doc, line = source.split(":")
                    self.assertNotIn(text, excluded)
                    self.assertGreater(int(line), 0)
                    self.assertEqual(text, current[doc][int(line)-1])
        exported = run("export", "--dataset", "projects")
        self.assertEqual(exported.returncode, 0, exported.stderr)
        self.assertEqual(json.loads(exported.stdout), self.inputs)
        with patch.object(replay, "load", return_value=self.spec) as load, \
                patch.object(sys, "argv", ["replay.py", "export", "--dataset", "projects"]), \
                patch("builtins.print") as output:
            replay.main()
            load.assert_called_once_with("projects.json")
            self.assertEqual(json.loads(output.call_args.args[0]), self.inputs)

    def test_reviewed_evidence_groups(self):
        negatives = "c1 c6 c7 f2 f4 f8 h1 h5 h6 m1 m3 m8 p2 p5 p7 r1 r5 r6"
        self.assertEqual({k for k, v in self.labels.items() if v is None},
                         set(negatives.split()))
        pairs = ("c2 c3", "c5 c8", "f3 f7", "f5 f6", "h2 h8", "h3 h4",
                 "m2 m6", "m4 m5", "p1 p6", "p3 p8", "r2 r3", "r4 r8")
        for pair in pairs:
            left, right = pair.split()
            self.assertEqual(self.labels[left], self.labels[right], pair)
        self.assertEqual(self.labels["r4"][0], "relay/r7/mix:2")

    def test_exact_support_and_abstention(self):
        rows = {}
        for case in self.spec.values():
            refs = []
            for key in case["queries"]:
                rows[key] = []
                if self.labels[key] is not None:
                    ref, quote = self.labels[key]
                    passages = self.inputs[key]["passages"]
                    self.assertEqual([k for k, v in passages.items() if v == quote], [ref])
                    rows[key] = [ref]
                    refs.append(ref)
            self.assertEqual(sorted(refs.count(ref) for ref in set(refs)), [1, 2, 2])
        result = run("score", "--dataset", "projects", stdin=json.dumps(rows))
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        for split, count in (("development", 2), ("heldout", 4)):
            self.assertEqual(report[split]["hits"], 5 * count)
            self.assertEqual(report[split]["correct_abstentions"], 3 * count)
            self.assertEqual(report[split]["misses"], [])

    def test_reject_invalid_rankings(self):
        rows = {q: [] for q in self.inputs}
        for ref in ("cedar/r5/holds:1", "cedar/r7/addendum:1", "cedar/r6/restricted:1",
                    "harbor/r8/pier:1", "cedar/r6/lending:0"):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                replay.score(self.spec, self.inputs, self.labels, {**rows, "c1": [ref]})
        for bad in ("{}", "[]", "broken", '{"c1": [],' + json.dumps(rows)[1:]):
            self.assertNotEqual(run("score", "--dataset", "projects", stdin=bad).returncode, 0)

    def test_original_outputs(self):
        # Captured before dataset selection, with subprocess text mode normalizing CRLF.
        hashes = {
            "export": "f057878013e4ee6d45422c19b6aa4df727f899cd0f3fc8f7f52c5fbcb554116a",
            "fts5": "6fe867d3f0776f7004a12724305a8dadcd9e9c35dea2c9d87e3ca70a461ec82c",
            "score": "a6312d46d81c0d8559b538139e6ba46db487eb4ea20558429869d006eed1da9f",
        }
        stdin = None
        for command, digest in hashes.items():
            default = run(command, stdin=stdin)
            explicit = run(command, "--dataset", "original", stdin=stdin)
            self.assertEqual(default.returncode, 0, default.stderr)
            self.assertEqual(explicit.returncode, 0, explicit.stderr)
            self.assertEqual(default.stdout, explicit.stdout)
            self.assertEqual(hashlib.sha256(default.stdout.encode()).hexdigest(), digest)
            if command == "fts5":
                stdin = default.stdout

    def test_projects_fts_replay(self):
        ranking = run("fts5", "--dataset", "projects")
        self.assertEqual(ranking.returncode, 0, ranking.stderr)
        self.assertEqual(json.loads(ranking.stdout).keys(), self.inputs.keys())
        result = run("score", "--dataset", "projects", stdin=ranking.stdout)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        for split, count, expected in (("development", 2, (7, 40, 2)), ("heldout", 4, (16, 78, 2))):
            row = report[split]
            self.assertEqual(row["answerable"], 5 * count)
            self.assertEqual(row["unanswerable"], 3 * count)
            self.assertEqual((row["hits"], row["returned"], row["correct_abstentions"]), expected)
        self.assertNotEqual(run("score", stdin=ranking.stdout).returncode, 0)
        self.assertNotEqual(run("export", "--dataset", "typo").returncode, 0)
