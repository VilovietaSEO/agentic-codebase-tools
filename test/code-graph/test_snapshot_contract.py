import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[2] / "code-graph"


class SnapshotContractTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "snapshot.json"

    def query(self, snapshot, *args):
        self.path.write_text(json.dumps(snapshot), encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(CLI), "query", "--graph", str(self.path), "--json", *args],
            text=True, capture_output=True, check=False,
        )

    def test_query_rejects_conflicting_modes_before_reading_the_snapshot(self):
        for first, second in (
            (("--stats",), ("--list-endpoints",)),
            (("--symbol", "run"), ("--stats",)),
            (("--path", "a", "b"), ("--neighborhood", "a")),
        ):
            with self.subTest(first=first, second=second):
                result = self.query({}, *first, *second)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn(f"argument {second[0]}: not allowed with argument {first[0]}", result.stderr)

    def test_query_keeps_individual_modes_and_json_output(self):
        snapshot = {"nodes": [{"id": "router", "endpoints": [{"path": "/items"}]}], "edges": []}
        statistics = self.query(snapshot, "--stats")
        self.assertEqual(statistics.returncode, 0, statistics.stderr)
        self.assertEqual(json.loads(statistics.stdout)["node_count"], 1)
        endpoints = self.query(snapshot, "--list-endpoints")
        self.assertEqual(endpoints.returncode, 0, endpoints.stderr)
        self.assertEqual([endpoint["path"] for endpoint in json.loads(endpoints.stdout)], ["/items"])

    def test_shared_reader_rejects_invalid_records(self):
        for nodes, edges, diagnostic in (
            ([None], [], "object for node #1"),
            ([{"id": "one"}, {"id": "one"}], [], "Duplicate node ID"),
            ({"one": {"id": "two"}}, [], "conflicting ID"),
            ([{"id": "one", "endpoints": [False]}], [], "object list for node #1 endpoints"),
            ([], [False], "object for edge #1"),
            ([], [{"source": "a", "target": [], "type": "calls"}], "string for edge #1 target"),
            ([], [
                {"id": "same", "source": "a", "target": "b", "type": "calls"},
                {"id": "same", "source": "a", "target": "b", "type": "calls", "line": 2},
            ], "Duplicate edge ID"),
        ):
            with self.subTest(diagnostic=diagnostic):
                result = self.query({"nodes": nodes, "edges": edges}, "--stats")
                self.assertEqual(result.returncode, 1)
                self.assertIn(diagnostic, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_wrapped_keyed_snapshots_and_successful_bounded_miss(self):
        snapshot = {"schema_version": "2.0", "graph": {"nodes": {"a": {}, "b": {}}, "edges": [
            {"source": "a", "target": "b", "type": "calls", "line": 1},
            {"source": "a", "target": "b", "type": "calls", "line": 2},
        ]}}
        result = self.query(snapshot, "--path", "a", "b")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual([node["id"] for node in data["nodes"]], ["a", "b"])
        self.assertEqual([edge["line"] for edge in data["edges"]], [1, 2])
        bounded_miss = self.query(snapshot, "--path", "b", "a")
        self.assertEqual(bounded_miss.returncode, 0, bounded_miss.stderr)
        self.assertFalse(json.loads(bounded_miss.stdout)["metadata"]["found"])
        for arguments in (("--neighborhood", "missing"), ("--feature", "missing"),
                          ("--trace", "/missing"), ("--symbol", "missing"), ("--path", "a", "missing")):
            with self.subTest(arguments=arguments):
                result = self.query(snapshot, *arguments)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(json.loads(result.stdout)["nodes"], [])

    def test_stats_rejects_malformed_effective_metadata(self):
        for snapshot in (
            {"nodes": [], "edges": [], "metadata": []},
            {"nodes": [], "edges": [], "metadata": {"nodes_by_layer": 1}},
            {"graph": {"nodes": [], "edges": []}, "metadata": {"nodes_by_layer": {"backend": "1"}}},
            {"graph": {"nodes": [], "edges": [], "metadata": {"nodes_by_layer": {"backend": -1}}}},
        ):
            with self.subTest(snapshot=snapshot):
                result = self.query(snapshot, "--stats")
                self.assertEqual(result.returncode, 1)
                self.assertIn("graph metadata", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_coverage_uses_effective_metadata_without_changing_legacy_responses(self):
        graph = {"nodes": [{"id": "run"}], "edges": []}
        coverage = {
            "selection_mode": "manifest",
            "checkout_revision": "unverified",
            "languages": {"python": {
                "selected_files": 2, "parsed_files": 1, "syntax_error_files": 1,
                "skipped_files": 0, "unresolved_sites": 3,
            }},
        }
        metadata = {"source_index_coverage": coverage}
        for snapshot in (
            {**graph, "metadata": metadata},
            {"graph": graph, "metadata": metadata},
            {"graph": {**graph, "metadata": metadata}, "metadata": {"runtime_trace": False}},
        ):
            with self.subTest(snapshot=snapshot):
                stats = self.query(snapshot, "--stats")
                self.assertEqual(stats.returncode, 0, stats.stderr)
                self.assertEqual(json.loads(stats.stdout)["snapshot_coverage"], metadata)
                symbol = self.query(snapshot, "--symbol", "run")
                self.assertEqual(symbol.returncode, 0, symbol.stderr)
                self.assertEqual(json.loads(symbol.stdout)["metadata"]["snapshot_coverage"], metadata)

        older = self.query(graph, "--stats")
        self.assertEqual(older.returncode, 0, older.stderr)
        self.assertNotIn("snapshot_coverage", json.loads(older.stdout))
        gortex = self.query({**graph, "metadata": {
            "producer": "gortex", "truncated": True, "exported_node_count": 1,
            "internal_field": "does not belong in coverage", **metadata,
        }}, "--stats")
        self.assertEqual(gortex.returncode, 0, gortex.stderr)
        self.assertEqual(json.loads(gortex.stdout)["snapshot_coverage"], {
            "producer": "gortex", "truncated": True, "exported_node_count": 1, **metadata,
        })

    def test_stats_rejects_malformed_coverage_at_effective_path(self):
        for metadata, field in (
            ({"runtime_trace": None}, "runtime_trace"),
            ({"runtime_trace": {"skipped_rows": True}}, "runtime_trace.skipped_rows"),
            ({"runtime_trace": {"skipped_rows_by_reason": []}}, "runtime_trace.skipped_rows_by_reason"),
            ({"runtime_trace": {"skipped_rows_by_reason": {"malformed_json": -1}}},
             "runtime_trace.skipped_rows_by_reason.malformed_json"),
            ({"runtime_trace": {"checkout_revision": False}}, "runtime_trace.checkout_revision"),
            ({"source_index_coverage": []}, "source_index_coverage"),
            ({"source_index_coverage": {"selection_mode": " "}}, "source_index_coverage.selection_mode"),
            ({"source_index_coverage": {"languages": {"python": {"parsed_files": False}}}},
             "source_index_coverage.languages.python.parsed_files"),
            ({"source_index_coverage": {"languages": {"python": None}}}, "source_index_coverage.languages.python"),
        ):
            with self.subTest(field=field):
                result = self.query({"graph": {"nodes": [], "edges": []}, "metadata": metadata}, "--stats")
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"graph metadata.{field}", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_feature_contains_exact_directory_and_resolvable_one_hop_edges(self):
        feature = "services/commerce/catalog/service.py"
        other = "services/commerce/catalogue/service.py"
        shared = "libraries/shared/adapter.py"
        caller = "clients/web/page.tsx"
        snapshot = {
            "nodes": [{"id": path} for path in (feature, other, shared, caller)],
            "edges": [
                {"source": feature, "target": shared, "type": "calls", "line": 1},
                {"source": feature, "target": shared, "type": "calls", "line": 2},
                {"source": caller, "target": feature, "type": "calls"},
                {"source": feature, "target": "function:unresolved", "type": "calls"},
                {"source": shared, "target": other, "type": "calls"},
            ],
        }
        result = self.query(snapshot, "--feature", "catalog")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        ids = {node["id"]: node for node in data["nodes"]}
        self.assertEqual(set(ids), {feature, shared, caller, "function:unresolved"})
        self.assertEqual(ids["function:unresolved"]["type"], "missing_endpoint")
        self.assertTrue(all(edge["source"] in ids and edge["target"] in ids for edge in data["edges"]))
        self.assertEqual(len(data["edges"]), 4)
        self.assertEqual(data["metadata"]["file_count"], 1)

    def test_trace_separates_source_attributed_effects_from_file_context(self):
        router = "backend/features/catalog/router.py"
        snapshot = {
            "nodes": [{
                "id": router,
                "endpoints": [
                    {"path": "/items", "function": "list_items"},
                    {"path": "/publish", "method": "POST", "function": "publish", "auth_required": False},
                ],
                "db_reads": ["catalog"],
                "db_writes": ["publications"],
            }],
            "edges": [
                {"source": router, "target": "collection:catalog", "type": "reads",
                 "attributes": {"function": "list_items"}},
                {"source": router, "target": "collection:publications", "type": "writes",
                 "attributes": {"function": "publish"}},
            ],
        }
        result = self.query(snapshot, "--trace", "/items")
        self.assertEqual(result.returncode, 0, result.stderr)
        trace = json.loads(result.stdout)["metadata"]
        self.assertIsNone(trace["handler"]["auth_required"])
        self.assertEqual(trace["side_effect_scope"], "handler_attributed")
        self.assertEqual(trace["collections_read"], ["catalog"])
        self.assertEqual(trace["collections_written"], [])
        self.assertEqual(trace["file_context_candidates"]["collections_written"], ["publications"])

        snapshot["edges"][0].pop("attributes")
        result = self.query(snapshot, "--trace", "/items")
        trace = json.loads(result.stdout)["metadata"]
        self.assertEqual(trace["side_effect_scope"], "unresolved")
        self.assertEqual(trace["collections_read"], [])
        self.assertEqual(trace["file_context_candidates"]["collections_read"], ["catalog"])
        published = self.query(snapshot, "--trace", "/publish", "--method", "POST")
        self.assertFalse(json.loads(published.stdout)["metadata"]["handler"]["auth_required"])

    def test_trace_follows_shortest_hop_to_shared_code(self):
        nodes = [{"id": "router", "endpoints": [{"path": "/items"}]}]
        nodes.extend({"id": name} for name in ("a", "b", "c", "d", "e", "f", "short", "shared", "adapter"))
        arcs = (
            ("router", "a"), ("a", "b"), ("b", "c"), ("c", "d"), ("d", "shared"),
            ("d", "e"), ("e", "f"), ("router", "short"), ("short", "shared"), ("shared", "adapter"),
        )
        edges = [{"source": source, "target": target, "type": "calls"} for source, target in arcs]
        edges.extend([
            {"source": "adapter", "target": "collection:reachable", "type": "writes"},
            {"source": "f", "target": "collection:beyond_limit", "type": "writes"},
        ])
        result = self.query({"nodes": nodes, "edges": edges}, "--trace", "/items")
        self.assertEqual(result.returncode, 0, result.stderr)
        trace = json.loads(result.stdout)
        self.assertEqual(trace["metadata"]["file_context_candidates"]["collections_written"], ["reachable"])
        self.assertNotIn("collection:beyond_limit", {node["id"] for node in trace["nodes"]})

    def test_trace_requires_exact_handler_identity_for_native_attribution(self):
        endpoint = {"path": "/items", "function": "run", "handler_line": 10, "handler_attribution": "function"}
        snapshot = {
            "nodes": [{"id": "router", "endpoints": [endpoint]}],
            "edges": [
                {"source": "router", "target": "collection:items", "type": "reads",
                 "attributes": {"function": "run", "function_line": 10}},
                {"source": "router", "target": "collection:sibling", "type": "writes",
                 "attributes": {"function": "run", "function_line": 30}},
                {"source": "router", "target": "collection:unattributed", "type": "writes",
                 "attributes": {"function": "run"}},
            ],
        }
        result = self.query(snapshot, "--trace", "/items")
        self.assertEqual(result.returncode, 0, result.stderr)
        trace = json.loads(result.stdout)["metadata"]
        self.assertEqual(trace["handler"]["handler_line"], 10)
        self.assertEqual(trace["collections_read"], ["items"])
        self.assertEqual(trace["collections_written"], [])
        self.assertEqual(trace["file_context_candidates"]["collections_written"], ["sibling", "unattributed"])

        endpoint["handler_attribution"] = "file"
        result = self.query(snapshot, "--trace", "/items")
        self.assertEqual(result.returncode, 0, result.stderr)
        trace = json.loads(result.stdout)["metadata"]
        self.assertEqual(trace["side_effect_scope"], "unresolved")
        self.assertEqual(trace["collections_read"], [])
        self.assertEqual(trace["file_context_candidates"]["collections_read"], ["items"])

    def test_directory_query_requires_an_exact_path_when_short_name_is_ambiguous(self):
        snapshot = {"nodes": [
            {"id": "first/catalog/routes.ts"},
            {"id": "second/catalog/routes.mjs"},
        ], "edges": []}
        ambiguous = self.query(snapshot, "--feature", "catalog")
        self.assertEqual(ambiguous.returncode, 1)
        self.assertIn("first/catalog, second/catalog", ambiguous.stdout)
        result = self.query(snapshot, "--feature", "second/catalog")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([node["id"] for node in json.loads(result.stdout)["nodes"]],
                         ["second/catalog/routes.mjs"])
