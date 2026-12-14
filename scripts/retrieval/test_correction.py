import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import correction


def run(command, data=None, script=correction.__file__):
    return subprocess.run([sys.executable, "-B", script, command],
                          input=data, capture_output=True, encoding="utf-8")


class CorrectionReplayTest(unittest.TestCase):
    def setUp(self):
        self.exported = correction.export()
        self.labels = correction.load("correction-labels.json")
        self.rows = {c: correction.baseline(case)
                     for c, case in self.exported.items()}

    def test_same_question_only_cutoff_changes(self):
        tuesday, thursday = self.exported["tuesday"], self.exported["thursday"]
        self.assertEqual(tuesday["question"], thursday["question"])
        self.assertEqual(tuesday["question_day"], "tuesday")
        self.assertEqual(thursday["question_day"], "tuesday")
        self.assertEqual([r["source"] for r in tuesday["records"]],
                         ["tuesday/deadline"])
        self.assertNotIn("thursday/deadline-correction",
                         [r["source"] for r in tuesday["records"]])
        self.assertEqual([r["source"] for r in thursday["records"]],
                         ["tuesday/deadline", "thursday/deadline-correction"])

    def test_baseline_cites_what_was_known_at_each_cutoff(self):
        self.assertEqual(self.rows["tuesday"],
                         {"topic": "deadline", "source": "tuesday/deadline",
                          "value": "June 12"})
        self.assertEqual(self.rows["thursday"],
                         {"topic": "deadline",
                          "source": "thursday/deadline-correction",
                          "value": "June 15"})
        report = correction.score(self.exported, self.labels, self.rows)
        self.assertEqual(report["supported"], 2)
        self.assertEqual(report["required"], 2)

    def test_tuesday_answer_citing_thursday_record_gets_zero(self):
        self.rows["tuesday"] = dict(self.rows["thursday"])
        report = correction.score(self.exported, self.labels, self.rows)
        self.assertEqual(report["tuesday"],
                         {"supported": 0, "required": 1, "rejected": 1})
        result = run("score", json.dumps(self.rows))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["tuesday"]["supported"], 0)

    def test_wrong_topic_with_right_citation_and_value_gets_zero(self):
        for row in self.rows.values():
            row["topic"] = "budget"
        report = correction.score(self.exported, self.labels, self.rows)
        self.assertEqual(report["tuesday"],
                         {"supported": 0, "required": 1, "rejected": 0})
        self.assertEqual(report["thursday"],
                         {"supported": 0, "required": 1, "rejected": 0})
        self.assertEqual(report["supported"], 0)

    def test_export_and_baseline_need_no_answer_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            for filename in ("correction.py", "correction-cases.json"):
                shutil.copyfile(Path(correction.__file__).with_name(filename),
                                Path(tmp) / filename)
            for command in ("export", "baseline"):
                result = run(command, script=Path(tmp) / "correction.py")
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), self.rows)

    def test_cli_baseline_scores_full_credit(self):
        result = run("score", run("baseline").stdout)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["supported"], 2)


if __name__ == "__main__":
    unittest.main()
