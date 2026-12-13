from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import encoder
import next_files
import replay


META = {"name": "example", "revision": "v1", "pooling": "mean",
        "preprocessing": "task and visible history", "dimensions": 2}


def artifact(inputs):
    rows = {}
    for i, (key, case) in enumerate(inputs.items()):
        vectors = ([3, 4], [6, -8], [0, 1], [-1, 0])
        rows[key] = {
            "query": encoder.bind(META, key, case, None, [0, 1] if i % 2 else [1, 0]),
            "files": {ref: encoder.bind(META, key, case, ref, vector)
                      for ref, vector in zip(sorted(case["files"]), vectors)},
        }
    return {"format": encoder.FORMAT, "encoder": dict(META), "rows": rows}


def run(raw, *args, script=encoder.__file__):
    return subprocess.run([sys.executable, "-B", script, "--dataset", "next-files",
                           "--min-cosine", "0.6", *args],
                          input=raw, text=True, capture_output=True)


class NextEncoderTest(unittest.TestCase):
    def setUp(self):
        self.inputs, _ = next_files.prepare(replay.load("next-files.json"))
        self.data = artifact(self.inputs)

    def test_scoped_rankings_and_budget(self):
        for budget in (1, 2, 3):
            report = encoder.evaluate(self.inputs, self.data, -1, file_budget=budget)
            self.assertEqual(report["budget"], budget)
            self.assertFalse(report["collapsed"])
            self.assertEqual(report["query_spread"], dict.fromkeys(("kiln", "pond", "press", "tram"), 1.0))
            for i, (key, case) in enumerate(self.inputs.items()):
                # Cosines in file ID order are (.6, .6, 0, -1) or (.8, -.8, 1, 0).
                refs = sorted(case["files"])
                order = (2, 0, 3, 1) if i % 2 else (0, 1, 2, 3)
                expected = [refs[j] for j in order if j < len(refs)][:budget]
                self.assertEqual(report["rankings"][key],
                                 {"project": case["project"], "revision": case["revision"], "files": expected})
        # The first two files tie at the inclusive floor in opposite input order.
        row = self.data["rows"]["t01"]
        row["files"] = dict(reversed(list(row["files"].items())))
        report = encoder.evaluate(self.inputs, self.data, 0.6, file_budget=3)
        self.assertEqual(report["rankings"]["t01"]["files"], ["kiln/r3/core.py", "kiln/r3/display.py"])
        strict = encoder.evaluate(self.inputs, self.data, 0.7, file_budget=1)
        self.assertEqual(strict["rankings"]["t01"]["files"], [])

    def test_full_visible_binding(self):
        for field in ("project", "revision", "task", "history", "files"):
            inputs = deepcopy(self.inputs)
            case = inputs["t01"]
            if field == "history":
                case[field].reverse()
            elif field == "files":
                case[field]["kiln/r3/core.py"] += " changed"
            else:
                case[field] += " changed"
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "does not match"):
                encoder.evaluate(inputs, self.data, 0, file_budget=1)
        self.data["encoder"]["preprocessing"] = "task only"
        with self.assertRaisesRegex(ValueError, "does not match"):
            encoder.evaluate(self.inputs, self.data, 0, file_budget=1)

    def test_invalid_budget(self):
        for budget in (0, 4, True, 1.5):
            with self.subTest(budget=budget), self.assertRaisesRegex(ValueError, "file budget"):
                encoder.evaluate(self.inputs, self.data, 0, file_budget=budget)

    def test_one_stale_file_after_history_change(self):
        ref = "kiln/r3/test_core.py"
        self.inputs["t01"]["history"].reverse()
        fresh = artifact(self.inputs)
        fresh["rows"]["t01"]["files"][ref] = self.data["rows"]["t01"]["files"][ref]
        with self.assertRaisesRegex(ValueError, "does not match"):
            encoder.evaluate(self.inputs, fresh, 1, file_budget=1)

    def test_validate_even_unranked_files(self):
        ref = "kiln/r3/test_core.py"
        files = self.data["rows"]["t01"]["files"]
        for vector in ([1], [1, 2, 3], [0, 0], [1, False]):
            files[ref] = encoder.bind(META, "t01", self.inputs["t01"], ref, vector)
            with self.assertRaises(ValueError):
                encoder.evaluate(self.inputs, self.data, 1, file_budget=1)
        files[ref] = self.data["rows"]["t02"]["files"][ref]
        with self.assertRaisesRegex(ValueError, "does not match"):
            encoder.evaluate(self.inputs, self.data, 1, file_budget=1)
        del files[ref]
        with self.assertRaises(ValueError):
            encoder.evaluate(self.inputs, self.data, 1, file_budget=1)
        files["pond/r8/core.py"] = self.data["rows"]["t04"]["query"]
        with self.assertRaises(ValueError):
            encoder.evaluate(self.inputs, self.data, 1, file_budget=1)

    def test_insufficient_spread_is_not_collapse(self):
        case = self.inputs["t01"]
        case["history"] = []
        for files in ({"kiln/r3/core.py": "Core"}, {}):
            case["files"] = files
            inputs = {"t01": case}
            report = encoder.evaluate(inputs, artifact(inputs), 0, file_budget=1)
            self.assertEqual(report["query_spread"], {"kiln": None})
            self.assertEqual(report["file_spread"], {"t01": None})
            self.assertFalse(report["collapsed"])
            self.assertEqual(report["rankings"]["t01"]["files"], list(files))

    def test_collapsed_vectors_refused_for_scoring(self):
        for field in ("files", "query"):
            data = deepcopy(self.data)
            for key, case in self.inputs.items():
                row = data["rows"][key]
                if field == "files" and key == "t07":
                    for i, ref in enumerate(case["files"], 1):
                        row["files"][ref] = encoder.bind(META, key, case, ref, [i, 0])
                if field == "query" and case["project"] == "kiln":
                    row["query"] = encoder.bind(META, key, case, None, [0, 5])
            raw = json.dumps(data)
            report = json.loads(run(raw).stdout)
            self.assertTrue(report["collapsed"])
            if field == "files":
                self.assertEqual(report["file_spread"]["t07"], 0)
            else:
                self.assertEqual(report["query_spread"]["kiln"], 0)
            rejected = run(raw, "--rankings-only")
            self.assertEqual(rejected.returncode, 2)
            self.assertIn("collapsed", rejected.stderr)
            self.assertEqual(rejected.stdout, "")

    def test_cli_without_labels_and_direct_score(self):
        raw = json.dumps(self.data)
        with tempfile.TemporaryDirectory() as tmp:
            for filename in ("encoder.py", "semantic.py", "replay.py", "next_files.py", "next-files.json"):
                shutil.copyfile(Path(encoder.__file__).with_name(filename), Path(tmp) / filename)
            script = Path(tmp) / "encoder.py"
            full = run(raw, script=script)
            self.assertEqual(full.returncode, 0, full.stderr)
            report = json.loads(full.stdout)
            self.assertEqual(report["dataset"], "next-files")
            self.assertEqual(report["budget"], 3)
            result = run(raw, "--rankings-only", "--budget", "1", script=script)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = json.loads(result.stdout)
        self.assertEqual(rows, {k: dict(v, files=v["files"][:1]) for k, v in report["rankings"].items()})
        score = subprocess.run([sys.executable, "-B", next_files.__file__, "score"],
                               input=result.stdout, text=True, capture_output=True)
        self.assertEqual(score.returncode, 0, score.stderr)
        # Budget one hits t01, t04-t06, t07 and t11, each on the first read.
        common = {"tasks": 6, "useful_files": 6, "no_target_tasks": 2,
                  "correct_abstentions": 0, "canceled_tasks": 1, "canceled_reads": 1}
        self.assertEqual(json.loads(score.stdout), {
            "development": dict(common, hits=4, first_hits=4, misses=2, wasted_reads=2),
            "heldout": dict(common, hits=2, first_hits=2, misses=4, wasted_reads=4),
        })

    def test_cli_errors_no_output(self):
        raw = json.dumps(self.data)
        for args in (["--budget", "0"], ["--budget", "4"], ["--budget", "1.5"],
                     ["--dataset", "original", "--budget", "1"],
                     ["--dataset", "projects", "--rankings-only"]):
            result = run(raw, *args)
            self.assertEqual(result.returncode, 2)
            self.assertIn("require --dataset" if "--dataset" in args else "argument --budget:", result.stderr)
            self.assertEqual(result.stdout, "")
        result = run(raw.replace('"files":', '"files": {}, "files":', 1), "--rankings-only")
        self.assertEqual(result.returncode, 2)
        self.assertIn("duplicate", result.stderr)
        self.assertEqual(result.stdout, "")
