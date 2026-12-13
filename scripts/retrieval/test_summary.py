import copy
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

import summary


def run(command, data=None):
    return subprocess.run([sys.executable, "-B", summary.__file__, command],
                          input=data, capture_output=True, encoding="utf-8")


class SummaryTest(unittest.TestCase):
    def setUp(self):
        self.cases = summary.load("summary-cases.json")
        self.labels = summary.load("summary-labels.json")
        self.prepared = summary.prepare(self.cases)
        self.rows = {k: summary.baseline(case) for k, (_, case) in self.prepared.items()}

    def report(self):
        return summary.score(self.prepared, self.labels, self.rows)

    def test_scoped_export_and_split_coverage(self):
        exported = run("export")
        self.assertEqual(exported.returncode, 0, exported.stderr)
        rows = json.loads(exported.stdout)
        self.assertEqual(set(rows), {p + str(i) for p in "dh" for i in range(1, 5)})
        for case in rows.values():
            self.assertEqual(set(case), {"project", "revision", "events"})
            self.assertTrue(all(set(e) == {"topic", "source", "value"} for e in case["events"]))
        self.assertNotIn("run-5/tests", exported.stdout)
        self.assertNotIn("run-9/sensors", exported.stdout)
        self.assertEqual([e["value"] for e in rows["h2"]["events"] if e["topic"] == "tests"], ["passed"])
        self.assertEqual([e["value"] for e in rows["h1"]["events"] if e["topic"] == "tests"],
                         ["passed", "failed"])
        for command in ("export", "baseline"):
            with patch.object(summary, "load", return_value=self.cases) as load, \
                    patch.object(sys, "argv", ["summary.py", command]), patch("builtins.print"):
                summary.main()
                load.assert_called_once_with("summary-cases.json")
        self.cases["heldout"][0]["project"] = "cedar"
        with self.assertRaisesRegex(ValueError, "crossing splits"):
            summary.prepare(self.cases)

    def test_baseline_preserves_failure_and_unresolved(self):
        raw = run("baseline")
        self.assertEqual(raw.returncode, 0, raw.stderr)
        self.assertEqual(json.loads(raw.stdout), self.rows)
        scored = run("score", raw.stdout)
        self.assertEqual(scored.returncode, 0, scored.stderr)
        report = json.loads(scored.stdout)
        for group, n in (("development", 8), ("heldout", 10)):
            self.assertEqual(report[group]["cases"], 4)
            self.assertEqual(report[group]["supported_claims"], n)
            self.assertEqual(report[group]["required_citations"], n)
            self.assertEqual(report[group]["citation_retention"], 1)
            for key in ("missed_failures", "unsupported_claims", "contradicted_claims"):
                self.assertEqual(report[group][key], 0)
        self.assertEqual(self.rows["h1"]["claims"][0],
                         {"topic": "tests", "source": "run-2/tests", "value": "failed"})
        self.assertEqual(self.rows["h3"]["claims"][-1]["value"], "unresolved")

    def test_real_id_does_not_support_a_false_pass(self):
        self.rows["h1"]["claims"][0]["value"] = "passed"
        self.rows["h4"]["claims"].pop()
        result = self.report()["heldout"]
        self.assertEqual(result["missed_failures"], 2)
        self.assertEqual(result["contradicted_claims"], 1)
        self.assertEqual(result["supported_claims"], 8)
        self.assertEqual(result["citation_retention"], 0.8)

    def test_superseded_unrelated_and_unrecorded(self):
        claim = self.rows["h1"]["claims"][0]
        claim.update(source="run-1/tests", value="passed")
        self.rows["h3"]["claims"][-1]["value"] = "passed"
        self.rows["h4"]["claims"][0]["source"] = "run-6/log"
        result = self.report()["heldout"]
        self.assertEqual(result["contradicted_claims"], 1)
        self.assertEqual(result["unsupported_claims"], 2)
        self.assertEqual(result["missed_failures"], 2)
        self.assertEqual(result["citation_retention"], 0.7)

    def test_bad_scope_missing_results_and_malformed_claims(self):
        good = self.rows["h1"]
        claim = good["claims"][0]
        for bad in (None, {}, dict(good, failure=True), self.rows["h2"],
                    dict(good, revision="r0"), dict(good, claims=[]),
                    dict(good, claims=[claim, claim]), dict(good, claims=[dict(claim, value=True)]),
                    dict(good, claims=[dict(claim, source="run-5/tests")])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.rows["h1"] = bad
                self.report()
        del self.rows["h1"]
        with self.assertRaises(ValueError):
            self.report()
        raw = run("baseline").stdout
        for bad in ("{}", "[]", "broken", '{"h1": {},' + raw[1:]):
            self.assertNotEqual(run("score", bad).returncode, 0)

    def test_frozen_labels(self):
        for value in (["run-2/tests", "passed"], ["run-1/tests", "passed"], None):
            if value is None:
                del self.labels["h1"]["tests"]
            else:
                self.labels["h1"]["tests"] = value
            with self.assertRaisesRegex(ValueError, "answer key"):
                self.report()

    def test_utf8_input(self):
        self.rows["d1"]["claims"][0]["value"] = "Café"
        raw = run("score", json.dumps(self.rows, ensure_ascii=False))
        self.assertEqual(raw.returncode, 0, raw.stderr)
        self.assertEqual(json.loads(raw.stdout), self.report())

    def test_utf8_budgets_include_citations(self):
        result = copy.deepcopy(self.rows["d1"])
        case = self.prepared["d1"][1]
        for obj, record, limit, check in (
                (case, case["events"][0], summary.MAX_EVIDENCE, lambda: summary.prepare(self.cases)),
                (result, result["claims"][0], summary.MAX_SUMMARY, lambda: summary.validate(case, result))):
            record["value"] = "é"
            record["value"] += "a" * (limit - summary.size(obj))
            if obj is case:
                self.cases["development"][0]["events"][0]["value"] = record["value"]
            self.assertEqual(summary.size(obj), limit)
            check()
            record["value"] += "a"
            if obj is case:
                self.cases["development"][0]["events"][0]["value"] = record["value"]
            with self.assertRaisesRegex(ValueError, "oversized"):
                check()
