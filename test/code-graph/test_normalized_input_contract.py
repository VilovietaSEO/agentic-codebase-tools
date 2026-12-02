import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[2] / "code-graph"
ROUTER = "backend/features/catalog/router.py"


class NormalizedInputContractTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.export = root / "export.json"
        self.output = root / "graph.json"
        self.missing_root = root / "missing-root"

    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *map(str, args)],
            text=True, capture_output=True, check=False,
        )

    def assert_rejected(self, result, field):
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(field, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_rejects_invalid_input_before_publish(self):
        previous = b"previous snapshot\n"
        for fields, options, field in (
            ({"language": 4}, (), "language"),
            ({"repo_prefix": ["demo"]}, ("--source-root", self.missing_root), "repo_prefix"),
            ({"metadata": []}, (), "metadata"),
            ({"cache_reads": [False]}, (), "cache_reads"),
        ):
            with self.subTest(field=field):
                self.export.write_text(json.dumps({
                    "nodes": [{"id": ROUTER, "kind": "file", **fields}], "edges": [],
                }), encoding="utf-8")
                self.output.write_bytes(previous)
                result = self.invoke("import-gortex", self.export, "-o", self.output, *options)
                self.assert_rejected(result, field)
                self.assertEqual(self.output.read_bytes(), previous)

    def test_query_and_analysis_reject_malformed_endpoint_scalars(self):
        for fields, field in (
            ({"method": ["GET"]}, "method"),
            ({"path": 5}, "path"),
            ({"line": True}, "line"),
            ({"handler_line": False}, "handler_line"),
            ({"auth_required": "false"}, "auth_required"),
        ):
            with self.subTest(field=field):
                self.output.write_text(json.dumps({
                    "nodes": [{"id": ROUTER, "endpoints": [{"path": "/items", **fields}]}],
                    "edges": [],
                }), encoding="utf-8")
                self.assert_rejected(self.invoke("query", "--graph", self.output, "--list-endpoints"), field)
                self.assert_rejected(self.invoke("analyze", "--graph", self.output, "--feature", "catalog"), field)

    def test_rejects_untyped_edge_handler_evidence(self):
        graph = {"nodes": [{"id": ROUTER}], "edges": [{
            "source": ROUTER, "target": "collection:items", "type": "reads",
            "attributes": {"function": "list_items", "function_line": True},
        }]}
        self.output.write_text(json.dumps(graph), encoding="utf-8")
        self.assert_rejected(self.invoke("query", "--graph", self.output, "--stats"), "function_line")
        self.assert_rejected(self.invoke("analyze", "--graph", self.output, "--feature", "catalog"), "function_line")

    def test_valid_import_preserves_typed_and_missing_evidence(self):
        endpoint = {"path": "/items", "function": "list_items", "handler_line": 23,
                    "handler_attribution": "function", "line": None, "auth_required": None}
        other = {"path": "/publish", "method": "POST", "auth_required": False}
        self.export.write_text(json.dumps({
            "nodes": [{"id": ROUTER, "kind": "file", "language": None, "repo_prefix": None,
                       "metadata": {}, "cache_reads": ["items"], "endpoints": [endpoint, other]}],
            "edges": [{"from": ROUTER, "to": "collection:items", "kind": "reads",
                       "attributes": {"function": "list_items", "function_line": 23}}],
        }), encoding="utf-8")
        imported = self.invoke("import-gortex", self.export, "-o", self.output)
        self.assertEqual(imported.returncode, 0, imported.stderr)
        trace = self.invoke("query", "--graph", self.output, "--trace", "/items", "--json")
        self.assertEqual(trace.returncode, 0, trace.stderr)
        metadata = json.loads(trace.stdout)["metadata"]
        self.assertEqual(metadata["collections_read"], ["items"])
        self.assertEqual(metadata["handler"]["handler_line"], 23)
        self.assertIsNone(metadata["handler"]["line"])
        self.assertIsNone(metadata["handler"]["auth_required"])

    def test_legacy_wrapped_keyed_snapshot_preserves_defaults(self):
        self.output.write_text(json.dumps({"schema_version": "2.0", "graph": {
            "nodes": {ROUTER: {"endpoints": [{"path": "/items", "function": "list_items"}]}},
            "edges": [{"source": ROUTER, "target": "collection:items", "type": "reads",
                       "attributes": {"function": "list_items", "function_line": None}}],
        }}), encoding="utf-8")
        trace = self.invoke("query", "--graph", self.output, "--trace", "/items", "--json")
        analysis = self.invoke("analyze", "--graph", self.output, "--feature", "catalog")
        self.assertEqual(trace.returncode, 0, trace.stderr)
        self.assertEqual(analysis.returncode, 0, analysis.stderr)
        metadata = json.loads(trace.stdout)["metadata"]
        self.assertEqual(metadata["collections_read"], ["items"])
        self.assertIsNone(metadata["handler"]["auth_required"])
