from copy import deepcopy
import json
import os
import subprocess
import sys
import unittest

import encoder
import replay
import semantic


META = {"name": "test", "revision": "v1", "pooling": "mean",
        "preprocessing": "none", "dimensions": 2}


def artifact(inputs, width=2, name="test"):
    meta = dict(META, dimensions=width, name=name)
    rows = {}
    for i, (key, case) in enumerate(inputs.items()):
        def record(ref, xy):
            return encoder.bind(meta, key, case, ref, list(xy) + [0] * (width - 2))

        axes = [(3, 4), (6, 8), (1e-300, 0), (4, 3)] + [(-1, 0)] * 4
        rows[key] = {
            "query": record(None, (1e308, 0) if i % 2 == 0 else (0, 1)),
            "passages": {ref: record(ref, xy) for ref, xy in zip(sorted(case["passages"]), axes)},
        }
    return {"format": "scoped-vectors-v1", "encoder": meta, "rows": rows}


def run(raw, *args):
    return subprocess.run([sys.executable, "-B", encoder.__file__, *args],
                          input=raw, text=True, capture_output=True)


class EncoderTest(unittest.TestCase):
    def setUp(self):
        self.inputs = replay.prepare(replay.load("cases.json"))
        self.data = artifact(self.inputs)

    def test_wire_digest(self):
        case = {"query": "Q?", "passages": {"b": "B", "a": "a"}}
        self.assertEqual(encoder.bind(META, "id", case, None, [1, -0.5])["sha256"],
                         "53e1c9dc70371b922112960bae1b8074e654d6553235755dbb5c0034100e694b")

    def test_normalization_inclusive_tie_budget_and_abstention(self):
        def rank(floor):
            return encoder.evaluate(self.inputs, self.data, floor)["rankings"]["a1"]

        self.assertEqual(rank(0.6), ["atlas/r4/ops:1", "atlas/r4/ops:2", "atlas/r4/exports:1"])
        self.assertEqual(rank(0.600001), ["atlas/r4/ops:1", "atlas/r4/ops:2"])
        self.assertEqual(rank(1), ["atlas/r4/ops:1"])
        self.assertEqual(encoder.evaluate(self.inputs, self.data, 1)["rankings"]["a2"], [])

    def test_twelve_decimal_boundary(self):
        passages = self.data["rows"]["a1"]["passages"]
        for ref, delta in (("atlas/r4/exports:1", 9e-7), ("atlas/r4/exports:2", 1.1e-6)):
            passages[ref] = encoder.bind(META, "a1", self.inputs["a1"], ref, [1, delta])
        ranked = encoder.evaluate(self.inputs, self.data, 1)["rankings"]
        self.assertEqual(ranked["a1"], ["atlas/r4/exports:1", "atlas/r4/ops:1"])

    def test_cli_utf8_metadata_on_legacy_console(self):
        data = artifact(self.inputs, name="café")
        args = ["--min-cosine", "0.7"]
        expected = run(json.dumps(data), *args)
        self.assertEqual(expected.returncode, 0, expected.stderr)
        result = subprocess.run([sys.executable, "-B", encoder.__file__, *args],
                                input=json.dumps(data, ensure_ascii=False).encode("utf-8"),
                                env=dict(os.environ, PYTHONIOENCODING="cp1252"), capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), json.loads(expected.stdout))

    def test_duplicate_key_cannot_control_terminal(self):
        bad = r'{"\u001b":1,"\u001b":2}'
        result = run(bad, "--min-cosine", "0")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("\x1b", result.stderr)
        self.assertIn("duplicate key", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_both_datasets_bridge_parity_and_scoring(self):
        for dataset, cases, labels in (("original", "cases.json", "labels.json"),
                                       ("projects", "projects.json", "projects-labels.json")):
            spec = replay.load(cases)
            inputs = replay.prepare(spec)
            data = artifact(inputs, 384)
            raw = json.dumps(data, sort_keys=True)
            result = run(raw, "--dataset", dataset, "--min-cosine", "0.6")
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["dataset"], dataset)
            self.assertEqual(report["encoder"], data["encoder"])
            self.assertEqual(report["min_cosine"], 0.6)
            self.assertFalse(report["collapsed"])
            self.assertEqual(report["query_spread"], dict.fromkeys(spec, 1.0))
            self.assertEqual(report["passage_spread"], dict.fromkeys(inputs, 2.0))
            expected = {}
            for key, case in inputs.items():
                row = data["rows"][key]
                batch = [row["query"]["vector"]]
                batch.extend(row["passages"][ref]["vector"] for ref in sorted(case["passages"]))
                expected[key] = semantic.rank(**case, embed=lambda _: batch, minimum=0.6)
            self.assertEqual(report["rankings"], expected)
            scores = replay.score(spec, inputs, replay.load(labels), report["rankings"])
            self.assertEqual(scores["heldout"]["returned"], 3 * scores["heldout"]["answerable"]
                             + 3 * scores["heldout"]["unanswerable"])

    def test_collapsed_queries_or_passages_even_with_distinct_magnitudes(self):
        for role in ("query", "passages"):
            data = deepcopy(self.data)
            for i, (key, case) in enumerate(self.inputs.items(), 1):
                row = data["rows"][key]
                if role == "query" and key.startswith("a"):
                    row["query"] = encoder.bind(META, key, case, None, [0, i])
                if role == "passages" and key == "b3":
                    for j, ref in enumerate(case["passages"], 1):
                        row["passages"][ref] = encoder.bind(META, key, case, ref, [j, 1e-9])
            report = encoder.evaluate(self.inputs, data, 0)
            self.assertTrue(report["collapsed"])
            self.assertEqual(report["query_spread"]["atlas"], 0 if role == "query" else 1)
            self.assertEqual(report["passage_spread"]["b3"], 0 if role == "passages" else 2)

    def test_changed_text_metadata_or_swapped_vectors(self):
        for field in ("query", "passages"):
            inputs = deepcopy(self.inputs)
            if field == "query":
                inputs["a1"]["query"] += " "
            else:
                inputs["a1"]["passages"]["atlas/r4/ops:2"] += " "
            with self.assertRaisesRegex(ValueError, "does not match"):
                encoder.evaluate(inputs, self.data, 0)

        for field in META:
            data = deepcopy(self.data)
            data["encoder"][field] = 3 if field == "dimensions" else "changed"
            with self.assertRaisesRegex(ValueError, "does not match"):
                encoder.evaluate(self.inputs, data, 0)
        rows = self.data["rows"]
        passages = rows["a1"]["passages"]
        for wrong in (rows["a2"]["query"], passages["atlas/r4/ops:1"],
                      dict(rows["a1"]["query"], vector=[0, 1])):
            data = deepcopy(self.data)
            data["rows"]["a1"]["query"] = wrong
            with self.assertRaisesRegex(ValueError, "does not match"):
                encoder.evaluate(self.inputs, data, 0)
        passages["atlas/r4/ops:1"] = rows["a2"]["passages"]["atlas/r4/ops:1"]
        with self.assertRaisesRegex(ValueError, "does not match"):
            encoder.evaluate(self.inputs, self.data, 0)

    def test_invalid_vectors_including_unranked_passage(self):
        ref = "brio/r2/ops:3"
        for bad in (None, {}, [], [1], [1, 0, 0], [0, 0], [1, True], ["2", 3],
                    [10**400, 0], [None, 1], [[], 1]):
            record = encoder.bind(META, "b6", self.inputs["b6"], ref, bad)
            self.data["rows"]["b6"]["passages"][ref] = record
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                encoder.evaluate(self.inputs, self.data, 1)

    def test_reject_incompatible_metadata_and_rows(self):
        for bad in (None, 3, 0.1, " ", "name\n", []):
            for field in ("name", "pooling", "revision", "preprocessing"):
                with self.assertRaisesRegex(ValueError, "nonempty"):
                    encoder.evaluate(self.inputs, dict(self.data, encoder={**META, field: bad}), 0)
        for width in (None, [], -1, 0, False, 2.0, "2"):
            with self.assertRaisesRegex(ValueError, "positive"):
                encoder.evaluate(self.inputs, dict(self.data, encoder=dict(META, dimensions=width)), 0)
        rows = self.data["rows"]
        passages = rows["a1"]["passages"]
        for bad in [None, {}, [], dict(self.data, format="v2"), dict(self.data, labels={}),
                    dict(self.data, encoder={}), dict(self.data, rows=dict(rows, extra={})),
                    dict(self.data, rows=dict(rows, a1={"query": {}}))]:
            with self.assertRaises(ValueError):
                encoder.evaluate(self.inputs, bad, 0)
        original = passages.pop("atlas/r4/ops:1")
        for extra in ({}, {"atlas/r3/ops:1": original}, {"atlas/r4/private:1": original},
                      {"brio/r2/ops:1": original}):
            rows["a1"]["passages"] = {**passages, **extra}
            with self.assertRaises(ValueError):
                encoder.evaluate(self.inputs, self.data, 0)
        del rows["a1"]
        with self.assertRaises(ValueError):
            encoder.evaluate(self.inputs, self.data, 0)

    def test_cli_fails_without_partial_output(self):
        raw = json.dumps(self.data)
        args = ["--min-cosine", "0.7"]
        last = self.data["rows"]["b6"]["passages"]
        ref = list(last)[-1]
        last[ref] = encoder.bind(META, "b6", self.inputs["b6"], ref, [0, 0])
        duplicate = raw.replace('"query":', '"query": {}, "query":', 1)
        for text, flags in [("broken", args), (duplicate, args), (raw, []),
                            (json.dumps(self.data), args),
                            (raw, [*args, "--dataset", "projects"]),
                            *((raw, ["--min-cosine", floor]) for floor in ("nan", "inf", "1.1", "-2")),
                            *((raw.replace("1e+308", value, 1), args) for value in ("NaN", "1e999"))]:
            result = run(text, *flags)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertNotIn("Traceback", result.stderr)
