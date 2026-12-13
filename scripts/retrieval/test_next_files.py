import json
import subprocess
import sys
import unittest
from unittest.mock import patch

import next_files as replay


def run(command, stdin=None):
    return subprocess.run([sys.executable, "-B", replay.__file__, command],
                          input=stdin, capture_output=True, encoding="utf-8")


class NextFilesTest(unittest.TestCase):
    def setUp(self):
        self.spec = replay.load("next-files.json")
        self.labels = replay.load("next-files-labels.json")
        self.cases, self.splits = replay.prepare(self.spec)
        self.rows = {k: replay.baseline(case, "demand") for k, case in self.cases.items()}

    def score(self):
        return replay.score(self.cases, self.splits, self.labels, self.rows)

    def test_scoped_snapshot(self):
        self.assertEqual({name: row["split"] for name, row in self.spec.items()}, {
            "kiln": "development", "pond": "development", "press": "heldout", "tram": "heldout",
        })
        result = run("export")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), self.cases)
        self.assertNotIn("notes.md", result.stdout)
        self.assertNotIn("Supplier stock sheet", result.stdout)
        self.assertEqual(self.cases["t07"]["history"],
                         ["press/r3/core.py", "press/r3/test_core.py", "press/r3/test_core.py"])
        for case in self.cases.values():
            self.assertEqual(set(case), {"project", "revision", "task", "files", "history"})
            self.assertTrue(set(case["history"]) <= case["files"].keys())
            for ref in case["files"]:
                self.assertTrue(ref.startswith(f"{case['project']}/{case['revision']}/"))

    def test_export_matches_visible_inputs_without_future_evidence(self):
        exported = json.loads(run("export").stdout)
        self.assertEqual(exported.keys(), self.labels.keys())
        for project, snapshot in self.spec.items():
            for key, task in snapshot["tasks"].items():
                row = exported[key]
                self.assertEqual(row["task"], task["task"])
                self.assertTrue(row["task"].strip())
                self.assertEqual((row["project"], row["revision"]), (project, snapshot["revision"]))
                expected = {f"{project}/{snapshot['revision']}/{name}": description
                            for name, description in snapshot["files"].items()
                            if name in task["allowed"]}
                self.assertEqual(row["files"], expected)
        visible = json.dumps(exported)
        for label in self.labels.values():
            self.assertNotIn(label["outcome"], visible)
            for reason in label["useful"].values():
                self.assertNotIn(reason, visible)

    def test_only_prior_reads_and_no_labels(self):
        task = self.spec["press"]["tasks"]["t07"]
        task["reads"].extend([[7, "press/r3/ink.py"], [8, "press/r3/trim.py"]])
        task["outcome"] = "canceled"
        self.assertEqual(replay.prepare(self.spec), (self.cases, self.splits))
        for command in ("export", "demand", "frequency"):
            with patch.object(replay, "load", return_value=self.spec) as load, \
                    patch.object(sys, "argv", ["next_files.py", command]), patch("builtins.print"):
                replay.main()
                load.assert_called_once_with("next-files.json")

    def test_invalid_label_documents(self):
        for malformed in (None, []):
            self.labels = malformed
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                self.score()

    def test_invalid_fixtures(self):
        self.spec["pond"]["tasks"]["t01"] = self.spec["pond"]["tasks"]["t04"]
        with self.assertRaisesRegex(ValueError, "repeated task"):
            replay.prepare(self.spec)
        with self.assertRaisesRegex(ValueError, "both project splits"):
            replay.prepare({"kiln": self.spec["kiln"]})
        for label in ({"outcome": "completed", "useful": {"press/r3/notes.md": "revoked"}},
                      {"outcome": "completed", "useful": {"press/r3/core.py": ""}},
                      {"outcome": "canceled", "useful": self.labels["t07"]["useful"]},
                      {"outcome": "unknown", "useful": {}}):
            self.labels["t07"] = label
            with self.assertRaisesRegex(ValueError, "future evidence"):
                self.score()
        del self.labels["t07"]
        with self.assertRaises(ValueError):
            self.score()

    def test_demand_and_frequency(self):
        for command in ("demand", "frequency"):
            predictions = run(command)
            self.assertEqual(predictions.returncode, 0, predictions.stderr)
            rows = json.loads(predictions.stdout)
            scored = run("score", predictions.stdout)
            self.assertEqual(scored.returncode, 0, scored.stderr)
            if command == "demand":
                self.assertEqual(rows, self.rows)
            else:
                self.assertEqual(rows["t04"]["files"], [])
                self.assertEqual(rows["t07"]["files"], ["press/r3/test_core.py", "press/r3/core.py"])
                self.assertEqual(rows["t08"]["files"],
                                 ["press/r3/ink.py", "press/r3/core.py", "press/r3/test_core.py"])
            for split, first, wasted, canceled in (("development", 3, 6, 3), ("heldout", 2, 9, 2)):
                demand = command == "demand"
                self.assertEqual(json.loads(scored.stdout)[split], {
                    "tasks": 6, "useful_files": 6, "hits": 0 if demand else 4,
                    "first_hits": 0 if demand else first, "misses": 6 if demand else 2,
                    "wasted_reads": 0 if demand else wasted, "no_target_tasks": 2,
                    "correct_abstentions": 2 if demand else 0, "canceled_tasks": 1,
                    "canceled_reads": 0 if demand else canceled,
                })

    def test_saved_rankings_order_and_abstention(self):
        for key, row in self.rows.items():
            row["files"] = list(self.labels[key]["useful"])
        for report in self.score().values():
            self.assertEqual(report["hits"], 6)
            self.assertEqual(report["first_hits"], 4)
            self.assertEqual(report["wasted_reads"], 0)
            self.assertEqual(report["correct_abstentions"], 2)
        self.rows["t08"]["files"].insert(0, "press/r3/core.py")
        heldout = self.score()["heldout"]
        self.assertEqual(heldout["hits"], 6)
        self.assertEqual(heldout["first_hits"], 3)
        self.assertEqual(heldout["wasted_reads"], 1)

    def test_reject_bad_predictions(self):
        row = self.rows["t07"]
        for invalid in (None, {}, dict(row, project="kiln"), dict(row, revision="r2"),
                        dict(row, outcome="completed")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.rows["t07"] = invalid
                self.score()
        for files in ("", None, [None], [[]], ["press/r2/core.py"], ["kiln/r3/core.py"],
                      ["press/r3/notes.md"], ["press/r3/unknown.py"], ["press/r3/core.py"] * 2,
                      list(self.cases["t07"]["files"])):
            with self.subTest(files=files), self.assertRaises(ValueError):
                self.rows["t07"] = dict(row, files=files)
                self.score()
        del self.rows["t07"]
        with self.assertRaises(ValueError):
            self.score()
        result = run("demand").stdout
        for bad in ("{}", "[]", "broken", '{"t07": null,' + result[1:],
                    result.replace('"files": []', '"files": [], "files": []', 1)):
            self.assertNotEqual(run("score", bad).returncode, 0)
