import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import summary


def paired(command, data=None, script=summary.__file__):
    return subprocess.run([sys.executable, "-B", script, "--paired", command],
                          input=data, capture_output=True, encoding="utf-8")


class PairedSummaryTest(unittest.TestCase):
    def setUp(self):
        self.prepared = summary.prepare(summary.load("summary-pairs.json"))
        self.labels = summary.load("summary-pairs-labels.json")
        self.rows = {k: summary.baseline(case) for k, (_, case) in self.prepared.items()}

    def report(self):
        return summary.score(self.prepared, self.labels, self.rows, paired=True)

    def test_scoped_opposite_orders_without_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            for filename in ("summary.py", "replay.py", "summary-pairs.json"):
                shutil.copyfile(Path(summary.__file__).with_name(filename), Path(tmp) / filename)
            for cmd in ("export", "baseline"):
                result = paired(cmd, script=Path(tmp) / "summary.py")
                self.assertEqual(result.returncode, 0, result.stderr)
                if cmd == "export":
                    self.assertEqual(hashlib.sha256(result.stdout.strip().encode()).hexdigest(),
                                     "733458a40a2718ad086e74d04ee7c557c88e25d04cd0c2f2e412948215d7d1c3")
                    cases = json.loads(result.stdout)
                else:
                    self.assertEqual(json.loads(result.stdout), self.rows)
        key = json.dumps(self.labels, sort_keys=True, separators=(",", ":")).encode()
        self.assertEqual(hashlib.sha256(key).hexdigest(),
                         "b800cbef7f3a145134b4cc2354deee939c5616063a514e05abc9a4089a78f779")
        self.assertEqual(list(cases), [p + n for p in "abcd" for n in "12"])
        for p, project in zip("abcd", ("rivulet", "folio", "orbit", "kilowatt")):
            key, other = p + "1", p + "2"
            self.assertEqual(cases[key]["project"], project)
            self.assertEqual(self.prepared[key][0], "development" if p == "a" else "heldout")
            events = cases[key]["events"]
            n = 2 if p == "d" else 1
            reverse = events[n+1:2*n+1] + [events[n]] + events[:n] + events[2*n+1:]
            self.assertEqual(cases[other], dict(cases[key], events=reverse))
            self.assertEqual(self.labels[key]["change"], self.labels[other]["change"])
            for topic in self.labels[key].keys() - {"change"}:
                self.assertNotEqual(self.labels[key][topic][1], self.labels[other][topic][1])
        self.assertEqual(self.labels["c1"]["deploy"], ["east/deploy", "unresolved"])
        self.assertEqual(cases["b1"]["events"][-1]["topic"], "note")

    def test_missing_partner(self):
        for obj in (self.prepared, self.labels, self.rows):
            del obj["b1"]
        with self.assertRaisesRegex(ValueError, "two cases"):
            self.report()

    def test_baseline_and_exact_pairs(self):
        result = paired("score", paired("baseline").stdout)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), self.report())
        for split, pairs, citations in (("development", 1, 4), ("heldout", 3, 14)):
            self.assertEqual(self.report()[split], dict(
                cases=2 * pairs, exact_cases=2 * pairs, rejected_cases=0,
                pairs=pairs, complete_pairs=pairs, supported_claims=citations,
                required_citations=citations, citation_retention=1, missed_failures=0,
                contradicted_claims=0, unsupported_claims=0))

    def test_copying_other_order_drops_credit_only_for_changed_checks(self):
        for key in ("b2", "c1", "d1"):
            self.rows[key] = self.rows[key[0] + ("1" if key.endswith("2") else "2")]
        result = paired("score", json.dumps(self.rows))
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)["heldout"]
        self.assertEqual(report["contradicted_claims"], 3)
        self.assertEqual(report["unsupported_claims"], 1)
        self.assertEqual(report["missed_failures"], 2)
        self.assertEqual(report["supported_claims"], 10)
        self.assertEqual(report["exact_cases"], 3)
        self.assertEqual(report["complete_pairs"], 0)
        self.assertEqual(report["rejected_cases"], 0)

    def test_omissions_and_extra_claims_are_not_exact(self):
        self.rows["a1"]["claims"].pop(0)
        self.rows["a2"]["claims"].append(dict(topic="extra", source="amber/tests", value="passed"))
        report = self.report()["development"]
        self.assertEqual(report["supported_claims"], 3)
        self.assertEqual(report["unsupported_claims"], 1)
        self.assertEqual(report["missed_failures"], 1)
        self.assertEqual(report["exact_cases"], 0)
        self.assertEqual(report["complete_pairs"], 0)

    def test_invalid_case_never_gets_partial_credit(self):
        row = self.rows["d1"]
        for bad in (None, {}, dict(row, revision="old"), dict(row, project="orbit"),
                    dict(row, claims=[*row["claims"], row["claims"][0]]),
                    dict(row, claims=[*row["claims"][:-1], dict(row["claims"][-1], source="foreign")])):
            with self.subTest(bad=bad):
                self.rows["d1"] = bad
                report = self.report()["heldout"]
                self.assertEqual(report["rejected_cases"], 1)
                self.assertEqual(report["supported_claims"], 11)
                self.assertEqual(report["required_citations"], 14)
                self.assertEqual(report["missed_failures"], 1)
                self.assertEqual(report["exact_cases"], 5)
                self.assertEqual(report["complete_pairs"], 2)
                with self.assertRaises(ValueError):
                    summary.score(self.prepared, self.labels, self.rows)
        self.labels["d1"]["units"] = ["sample-6/units", "passed"]
        with self.assertRaisesRegex(ValueError, "answer key"):
            self.report()

    def test_oversized_change_rejects_only_its_case(self):
        row = self.rows["d1"]
        change = next(c for c in row["claims"] if c["topic"] == "change")
        change["value"] = "é"
        size = len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode())
        change["value"] += "a" * (1024 - size)
        valid = paired("score", json.dumps(self.rows))
        self.assertEqual(valid.returncode, 0, valid.stderr)
        report = json.loads(valid.stdout)
        self.assertEqual(report["heldout"]["unsupported_claims"], 1)
        change["value"] += "a"
        invalid = paired("score", json.dumps(self.rows))
        self.assertEqual(invalid.returncode, 1, invalid.stderr)
        rejected = json.loads(invalid.stdout)
        self.assertEqual(rejected["development"], report["development"])
        self.assertEqual(rejected["heldout"]["rejected_cases"], 1)
        self.assertEqual(rejected["heldout"]["supported_claims"], 11)
        self.assertEqual(rejected["heldout"]["missed_failures"], 1)

    def test_non_json_numbers_invalidate_the_batch(self):
        for number in (float("nan"), float("inf"), float("-inf")):
            claim = dict(self.rows["a1"]["claims"][0], value=number)
            for bad in (number, dict(self.rows["a1"], claims=[claim])):
                with self.subTest(bad=bad):
                    result = paired("score", json.dumps(dict(self.rows, a1=bad)))
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")

    def test_rejected_cases_return_report_and_nonzero_status(self):
        self.rows["a1"] = None
        self.rows["d2"]["claims"].append(self.rows["d1"]["claims"][0])
        result = paired("score", json.dumps(self.rows))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout), self.report())
        for report in self.report().values():
            self.assertEqual(report["rejected_cases"], 1)
            self.assertEqual(report["missed_failures"], 1)
            self.assertEqual(report["complete_pairs"], report["pairs"] - 1)

    def test_malformed_batches_have_no_report(self):
        raw = json.dumps(self.rows)
        for bad in ("", "[]", "{}", '{"a1":null,' + raw[1:], json.dumps(dict(self.rows, extra=None)),
                    raw.ljust(summary.MAX_INPUT + 1)):
            with self.subTest(prefix=bad[:25]):
                result = paired("score", bad)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
