import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import replay
import semantic


def vector(x, y):
    return [x, y] + [0] * (semantic.DIMENSIONS - 2)


class SemanticTest(unittest.TestCase):
    def test_cosine_floor_ties_and_limit(self):
        passages = {key: key for key in ("z", "m", "a", "c", "b")}
        known = {
            "query": vector(2, 0), "z": vector(3, 4), "m": vector(4, 3),
            "a": vector(6, 8), "b": vector(1e-300, 0), "c": vector(-1, 0),
        }
        embed = Mock(side_effect=lambda texts: [known[text] for text in texts])
        self.assertEqual(semantic.rank("query", passages, embed, 0.6), ["b", "m", "a"])
        embed.assert_called_once_with(["query", "a", "b", "c", "m", "z"])
        self.assertEqual(semantic.rank("query", passages, embed, 0.600001), ["b", "m"])
        self.assertEqual(semantic.rank("query", passages, embed, 1), ["b"])
        self.assertEqual(semantic.rank("query", {"c": "c"}, embed, 0), [])
        self.assertEqual(semantic.rank("query", {"c": "c"}, embed, -1), ["c"])

    def test_no_vectors_needed_for_empty_query_or_scope(self):
        embed = Mock()
        self.assertEqual(semantic.rank("query", {}, embed, 0), [])
        self.assertEqual(semantic.rank("  ", {"a": "text"}, embed, 0), [])
        embed.assert_not_called()

    def test_malformed_vectors_are_errors(self):
        valid = vector(1, 0)
        for bad in (None, {}, [valid], [valid, []], [valid, valid + [1]],
                    [valid, vector(True, 0)], [valid, vector("1", 0)],
                    [valid, vector(float("nan"), 0)], [valid, vector(float("inf"), 0)],
                    [valid, vector(10**400, 0)], [valid, vector(0, 0)]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                semantic.rank("query", {"a": "text"}, Mock(return_value=bad), 0)

    def test_bad_export_never_embeds_unscoped_data(self):
        for bad in ([], {"a1": {}}, {"a1": {"query": [], "passages": {}}},
                    {"a1": {"query": "text", "passages": {"a": 1}}},
                    {"a1": {"query": "text", "passages": {}, "label": None}}):
            embed = Mock()
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                semantic.rankings(bad, embed, 0)
            embed.assert_not_called()

    def test_cli_passes_only_scoped_texts_and_prints_scorer_rows(self):
        inputs = replay.prepare(replay.load("cases.json"))
        tasks = SimpleNamespace(
            validate=Mock(side_effect=lambda task, payload: payload),
            execute=Mock(side_effect=lambda task, payload, *_: {
                "model": "hashing-bow-not-a-model", "dimensions": 384,
                "vectors": [vector(1, 0)] * len(payload["texts"]),
            }),
        )
        with patch.object(semantic, "import_module", return_value=tasks) as importer, \
                patch.object(sys, "argv", ["semantic.py", "--backend", "lexical", "--min-cosine", "0.6"]), \
                patch.object(sys, "stdin", io.StringIO(json.dumps(inputs))), \
                patch.object(sys, "stdout", new_callable=io.StringIO) as stdout:
            semantic.main()
        importer.assert_called_once_with("ai_bridge.tasks")
        rows = json.loads(stdout.getvalue())
        spec = replay.load("cases.json")
        report = replay.score(spec, inputs, replay.load("labels.json"), rows)
        self.assertEqual(report["heldout"]["returned"], 6 * replay.K)
        self.assertEqual(tasks.execute.call_count, len(inputs))
        for case, call in zip(inputs.values(), tasks.execute.call_args_list):
            task, payload, backend, model_dir, _ = call.args
            self.assertEqual((task, backend, model_dir), ("embed", "lexical", ""))
            passages = case["passages"]
            self.assertEqual(payload, {"texts": [case["query"], *(passages[i] for i in sorted(passages))]})

    def test_missing_model_and_runtime_do_not_fall_back(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(semantic, "import_module") as importer:
                with self.assertRaisesRegex(ValueError, "--model-dir"):
                    semantic.bridge_embedder("onnx", root)
                importer.assert_not_called()

            model = root / "embed"
            model.mkdir()
            for file in ("tokenizer.json", "model.onnx"):
                (model / file).touch()
            with patch.object(semantic, "import_module", side_effect=ModuleNotFoundError):
                with self.assertRaisesRegex(ValueError, "PYTHONPATH"):
                    semantic.bridge_embedder("onnx", root)

            tasks = SimpleNamespace(validate=Mock(), execute=Mock(side_effect=ModuleNotFoundError("internal")))
            with patch.object(semantic, "import_module", return_value=tasks):
                embed = semantic.bridge_embedder("onnx", root)
                with self.assertRaisesRegex(ValueError, r"onnx embedding failed \(ModuleNotFoundError\)"):
                    embed(["query", "passage"])
            self.assertEqual(tasks.execute.call_count, 1)
            self.assertEqual(tasks.execute.call_args.args[2], "onnx")

            tasks.execute.side_effect = None
            vectors = [vector(1, 0), vector(0, 1)]
            tasks.execute.return_value = {
                "model": "sentence-transformers/all-MiniLM-L6-v2", "dimensions": 384, "vectors": vectors,
            }
            self.assertEqual(embed(["query", "passage"]), vectors)
            self.assertEqual(tasks.execute.call_args.args[2:4], ("onnx", str(root)))
            tasks.execute.return_value = {"model": "hashing-bow-not-a-model", "dimensions": 384, "vectors": vectors}
            with self.assertRaisesRegex(ValueError, "expected bridge onnx model"):
                embed(["query", "passage"])

    def test_bridge_rejects_invalid_response_metadata(self):
        vectors = [vector(1, 0), vector(0, 1)]
        for result in ([], {"model": "hashing-bow-not-a-model", "dimensions": 1, "vectors": vectors},
                       {"model": "sentence-transformers/all-MiniLM-L6-v2", "dimensions": 384, "vectors": vectors}):
            tasks = SimpleNamespace(validate=Mock(), execute=Mock(return_value=result))
            with self.subTest(result=result), patch.object(semantic, "import_module", return_value=tasks):
                embed = semantic.bridge_embedder("lexical", None)
                with self.assertRaisesRegex(ValueError, "expected bridge lexical model"):
                    embed(["query", "passage"])

    def test_cli_rejects_bad_floors_and_json(self):
        for floor, export, error in (
            ("nan", "{}", "finite"), ("inf", "{}", "finite"), ("2", "{}", "between"),
            ("0", '{"a":{},"a":{}}', "duplicate key"), ("0", '{"a":', "Expecting value"),
        ):
            with self.subTest(floor=floor, export=export), \
                    patch.object(semantic, "import_module") as importer, \
                    patch.object(sys, "argv", ["semantic.py", "--backend", "onnx", "--min-cosine", floor]), \
                    patch.object(sys, "stdin", io.StringIO(export)), \
                    patch.object(sys, "stdout", new_callable=io.StringIO) as stdout, \
                    patch.object(sys, "stderr", new_callable=io.StringIO) as stderr:
                with self.assertRaises(SystemExit) as exc:
                    semantic.main()
                self.assertEqual(exc.exception.code, 2)
                self.assertIn(error, stderr.getvalue())
                self.assertEqual(stdout.getvalue(), "")
                importer.assert_not_called()
