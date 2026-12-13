import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import fusion
import replay


class FusionTests(unittest.TestCase):
    def setUp(self):
        self.inputs = {"q": {"passages": dict.fromkeys("abcd", "line")}}

    def test_overlap_tie_and_cutoff(self):
        left = {"q": ["b", "c", "d"]}
        right = {"q": ["a", "c", "d"]}
        for x, y in ((left, right), (right, left)):
            self.assertEqual(fusion.fuse(self.inputs, x, y), {"q": ["c", "d", "a"]})
        # Same two ranks in opposite order give an exact tie.
        self.assertEqual(fusion.fuse(self.inputs, {"q": ["d", "b"]}, {"q": ["b", "d"]}),
                         {"q": ["b", "d"]})

    def test_reciprocal_ranks_break_equal_rank_sums(self):
        # First plus third beats second plus second, even with the later ID.
        result = fusion.fuse(self.inputs, {"q": ["d", "b", "a"]}, {"q": ["c", "b", "d"]})
        self.assertEqual(result, {"q": ["d", "b", "c"]})

    def test_abstention(self):
        empty, ranked = {"q": []}, {"q": ["d", "a"]}
        self.assertEqual(fusion.fuse(self.inputs, empty, empty), empty)
        self.assertEqual(fusion.fuse(self.inputs, empty, ranked), ranked)
        self.assertEqual(fusion.fuse(self.inputs, ranked, empty), ranked)

    def test_reject_invalid_rows_before_cutoff(self):
        valid = {"q": ["a", "b", "c"]}
        for bad in [None, [], {}, {"q": [], "extra": []}, {"q": "a"}, {"q": [None]},
                    {"q": [{}]}, {"q": ["a", "a"]}, {"q": ["a", "b", "c", "d"]},
                    {"q": ["a", "b", "excluded"]}]:
            for x, y in ((valid, bad), (bad, valid)):
                with self.subTest(x=x, y=y), self.assertRaises(ValueError):
                    fusion.fuse(self.inputs, x, y)

    def test_cli_scoped_export_and_scorer(self):
        spec = replay.load("cases.json")
        inputs = replay.prepare(spec)
        rows = {k: [] for k in inputs}
        rows["a1"] = ["atlas/r4/ops:1", "atlas/r4/ops:2"]
        with tempfile.TemporaryDirectory() as directory:
            a = Path(directory) / "first ranking.json"
            b = Path(directory) / "second.json"
            a.write_text(json.dumps(rows), encoding="utf-8")

            def run(raw):
                b.write_text(raw, encoding="utf-8")
                return subprocess.run([sys.executable, "-B", fusion.__file__, a, b],
                                      capture_output=True, text=True)

            other = {**rows, "a1": ["atlas/r4/ops:3", "atlas/r4/ops:2"]}
            result = run(json.dumps(other))
            self.assertEqual(result.returncode, 0, result.stderr)
            ranked = json.loads(result.stdout)
            self.assertEqual(ranked, {**rows, "a1": ["atlas/r4/ops:2", "atlas/r4/ops:1",
                                                     "atlas/r4/ops:3"]})
            report = replay.score(spec, inputs, replay.load("labels.json"), ranked)
            self.assertEqual(report["development"]["hits"], 1)
            for raw in ["broken", '{"a1": [],' + json.dumps(rows)[1:],
                        json.dumps({**rows, "a1": ["brio/r2/ops:2"]}),
                        json.dumps({**rows, "a1": ["atlas/r4/private:1"]}),
                        json.dumps({**rows, "a1": ["atlas/r3/ops:2"]})]:
                bad = run(raw)
                self.assertEqual(bad.returncode, 2)
                self.assertFalse(bad.stdout)

    def test_projects_cli_accepts_only_current_project_ids(self):
        inputs = replay.prepare(replay.load("projects.json"))
        rows = {k: [] for k in inputs}
        rows["c1"] = [next(iter(inputs["c1"]["passages"]))]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rows.json"
            cmd = [sys.executable, "-B", fusion.__file__, "--dataset", "projects", path, path]
            path.write_text(json.dumps(rows), encoding="utf-8")
            self.assertEqual(json.loads(subprocess.check_output(cmd)), rows)
            rows["c1"] = [next(iter(inputs["h1"]["passages"]))]
            path.write_text(json.dumps(rows), encoding="utf-8")
            result = subprocess.run(cmd, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)
