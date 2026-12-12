import copy
import json
import io
import subprocess
import sys
import unittest
from unittest.mock import patch

import replay


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.spec = replay.load("cases.json")
        self.labels = replay.load("labels.json")
        self.inputs = replay.prepare(self.spec)
        self.rows = {q: [] for q in self.inputs}

    def test_scoped_inputs(self):
        q = self.inputs["a1"]
        self.assertEqual(set(q), {"query", "passages"})
        self.assertIn("atlas/r4/ops:2", q["passages"])
        self.assertTrue(all(k.startswith("atlas/r4/") for k in q["passages"]))
        self.assertNotIn("private", json.dumps(q))
        self.assertNotIn("atlas/r4/ops:2", self.inputs["b1"]["passages"])
        self.assertEqual(set(self.labels), set(self.inputs))

    def test_reject_repeated_question_across_projects(self):
        other = copy.deepcopy(self.spec["atlas"])
        other["split"] = "heldout"
        other["queries"] = {"x": self.spec["atlas"]["queries"]["a1"]}
        self.spec["other"] = other
        with self.assertRaises(ValueError):
            replay.prepare(self.spec)

    def test_export_and_split_boundaries(self):
        raw = subprocess.check_output([sys.executable, "-B", replay.__file__, "export"])
        self.assertEqual(json.loads(raw), self.inputs)
        self.assertEqual(self.spec["atlas"]["split"], "development")
        self.assertEqual(self.spec["brio"]["split"], "heldout")
        self.assertTrue(all(k.startswith("brio/r2/") for k in self.inputs["b1"]["passages"]))
        self.spec["brio"]["split"] = "typo"
        with self.assertRaises(ValueError):
            replay.prepare(self.spec)

    def test_score_distinguishes_wrong_line_and_missing_guide(self):
        self.rows["a1"] = ["atlas/r4/ops:1"]  # correct guide, wrong line
        self.rows["a2"] = ["atlas/r4/ops:2"]
        self.rows["a5"] = ["atlas/r4/ops:2"]  # should abstain
        stats = replay.score(self.spec, self.inputs, self.labels, self.rows)
        self.assertEqual(stats["development"]["hits"], 1)
        self.assertEqual(stats["development"]["recall@3"], 1/4)
        self.assertEqual(stats["development"]["precision"], 1/3)
        self.assertEqual(stats["development"]["abstention"], 1/2)
        self.assertEqual(stats["heldout"]["recall@3"], 0)
        self.assertIsNone(stats["heldout"]["precision"])
        self.assertEqual(stats["heldout"]["abstention"], 1)

    def test_invalid_submissions(self):
        with self.assertRaises(ValueError):
            replay.score(self.spec, self.inputs, self.labels, {**self.rows, "zz": []})
        for invalid in [["atlas/r3/ops:2"], ["atlas/r4/private:1"],
                        ["brio/r2/ops:1"], ["invented"], "atlas/r4/ops:2",
                        ["atlas/r4/ops:2"] * 2, list(self.inputs["a1"]["passages"])[:4]]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.rows["a1"] = invalid
                replay.score(self.spec, self.inputs, self.labels, self.rows)
        del self.rows["a1"]
        with self.assertRaises(ValueError):
            replay.score(self.spec, self.inputs, self.labels, self.rows)

    def test_label_must_match_exact_line(self):
        for label in [["atlas/r4/ops:1", "wait 18 minutes"],
                      ["atlas/r3/ops:2", "expired"]]:
            self.labels["a1"] = label
            with self.assertRaises(ValueError):
                replay.score(self.spec, self.inputs, self.labels, self.rows)

    def test_invalid_fixture_reports_cli_error(self):
        self.spec["atlas"]["allowed"].append("missing")
        with patch.object(replay, "load", return_value=self.spec), \
                patch.object(sys, "argv", ["replay.py", "export"]), \
                patch.object(sys, "stderr", new_callable=io.StringIO) as stderr:
            with self.assertRaises(SystemExit) as result:
                replay.main()
            self.assertEqual(result.exception.code, 2)
            self.assertIn("missing", stderr.getvalue())

    def test_fts_replay_and_import(self):
        def run(*args, stdin=None):
            return subprocess.run([sys.executable, "-B", replay.__file__, *args],
                                  input=stdin, capture_output=True, text=True)
        a = run("fts5")
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertEqual(a.stdout, run("fts5").stdout)
        ranked = json.loads(a.stdout)
        self.assertIn("atlas/r4/ops:2", ranked["a1"])
        self.assertEqual(ranked["a6"], [])
        scored = run("score", stdin=a.stdout)
        self.assertEqual(scored.returncode, 0, scored.stderr)
        report = json.loads(scored.stdout)
        for split, hits, returned in [("development", 4, 15), ("heldout", 3, 14)]:
            self.assertEqual(report[split]["hits"], hits)
            self.assertEqual(report[split]["returned"], returned)
            self.assertEqual(report[split]["correct_abstentions"], 1)
        for bad in ['{"a1": [],' + a.stdout[1:], '{}', '[]', 'broken']:
            self.assertNotEqual(run("score", stdin=bad).returncode, 0)

    def test_fts_ties_and_query_syntax(self):
        self.assertEqual(replay.rank('retry "OR":(*)', {"z": "retry", "a": "retry"}), ["a", "z"])
        self.assertEqual(replay.rank("...?", {"a": "retry"}), [])
