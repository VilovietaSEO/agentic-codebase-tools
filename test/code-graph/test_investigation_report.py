"""Exercise the investigation report through the public CLI."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_entrypoint_trace_contract import edge, node, route


CLI = Path(__file__).resolve().parents[2] / "code-graph"


class InvestigationReportTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.snapshot = Path(scratch.name) / "snapshot.json"

    def investigate(self, nodes, edges, *args, coverage=None):
        self.snapshot.write_text(json.dumps({"nodes": nodes, "edges": edges, "metadata": coverage or {}}),
                                 encoding="utf-8")
        command = [sys.executable, str(CLI), "investigate", "--graph", str(self.snapshot), "--json", *args]
        result = subprocess.run(command, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_collects_all_encountered_stops_and_merges_duplicate_source_evidence(self):
        nodes = [route("public", "/tasks"), node("handler", "function", file_path="routes.ts"),
                 node("unrelated", "function", file_path="other.ts")]
        edges = [edge("public", "handler", "dispatches_to")]
        edges.extend(edge("handler", f"unresolved-{i}", "calls", file_path="routes.ts", line=i, column=2)
                     for i in range(1, 41))
        edges += [edge("handler", "alternate", "calls", file_path="routes.ts", line=40, column=2),
                  edge("unrelated", "hidden", "calls", file_path="other.ts", line=11)]
        report = self.investigate(nodes, edges, "--trace", "/tasks")
        self.assertEqual(report["traversal"]["unresolved_count"], 41)
        self.assertEqual(report["summary"]["custom_investigation"], 40)
        final = report["findings"][-1]
        self.assertEqual(final["site"], {"file_path": "routes.ts", "line": 40, "column": 2})
        self.assertEqual(final["occurrences"], 2)
        self.assertEqual({row["target"] for row in final["evidence"]}, {"unresolved-40", "alternate"})
        limited = self.investigate(nodes, edges, "--trace", "/tasks", "--limit", "3")
        self.assertEqual(limited["summary"]["by_action"], {"review_source": 2, "adjust_query": 1})
        self.assertTrue(limited["traversal"]["edge_limit_reached"])

    def test_missing_route_exposes_mount_candidate_and_marks_provided_anchor(self):
        routes = [route("relative", "/records", "POST"), route("wrong-method", "/records")]
        routes[0].update(file_path="local.ts", start_line=11)
        report = self.investigate(routes, [], "--trace", "/api/records", "--method", "post", "--at", "mount.ts:2")
        missing, = report["findings"]
        self.assertEqual(report["status"], "unresolved")
        self.assertEqual(missing["reason"], "route_not_indexed")
        self.assertEqual(missing["site_basis"], "provided_by_requester")
        self.assertEqual(missing["site"], {"file_path": "mount.ts", "line": 2})
        self.assertEqual([(c["id"], c["basis"]) for c in missing["candidates"]], [("relative", "path_suffix")])
        self.assertTrue(missing["custom_investigation"])
        ambiguous = self.investigate(routes + [route("alternate", "/records", "POST")], [], "--trace",
                                     "/records", "--method", "POST")
        finding, = ambiguous["findings"]
        self.assertFalse(finding["custom_investigation"])
        self.assertEqual({c["id"] for c in finding["candidates"]}, {"alternate", "relative"})

    def test_distinguishes_index_coverage_and_value_boundaries(self):
        source = node("handler", "function", metadata={"value_flow": [
            {"entrypoint": "route", "kind": "boundary", "reason": "type_only_expression",
             "property_path": ["slug"], "site": {"file_path": "handler.ts", "line": 16}},
            {"entrypoint": "elsewhere", "kind": "boundary", "reason": "mutation",
             "site": {"file_path": "other.ts", "line": 21}},
        ]})
        metadata = {"producer": "gortex", "truncated": True, "source_index_coverage": {
            "languages": {"typescript": {"syntax_error_files": 1, "skipped_files": 3}},
        }, "runtime_trace": {"skipped_rows": 2}}
        report = self.investigate([route("route", "/update"), source], [edge("route", "handler", "dispatches_to")],
                                  "--entrypoint", "route", coverage=metadata)
        self.assertEqual(report["summary"]["by_action"], {"review_source": 1, "check_coverage": 4})
        value = report["findings"][0]
        self.assertEqual(value["site"]["line"], 16)
        self.assertEqual(value["site_basis"], "value_analysis")
        self.assertEqual(value["evidence"][0]["property_path"], ["slug"])
        self.assertIn("runtime guard", value["next_step"])

    def test_explains_unrecorded_path_with_source_and_destination_anchors(self):
        nodes = [node("send", "function", file_path="Client.swift", start_line=20),
                 node("dispatch", "function", file_path="server.rs", start_line=62)]
        report = self.investigate(nodes, [], "--path", "send", "dispatch", "--edge-type", "calls")
        self.assertEqual(report["status"], "bounded_miss")
        self.assertEqual(report["last_reached"]["site"], {"file_path": "Client.swift", "line": 20})
        self.assertEqual(report["destination"]["site"], {"file_path": "server.rs", "line": 62})
        gap, = report["findings"]
        self.assertEqual(gap["reason"], "path_not_recorded")
        self.assertIn("protocol", gap["next_step"])

    def test_contract_is_a_stop_for_an_execution_investigation(self):
        nodes = [node("sender", "function", file_path="quote.ts", start_line=4),
                 node("contract", "interface", file_path="contract.ts", start_line=2),
                 node("receiver", "function", file_path="provider.ts", start_line=8)]
        edges = [edge("sender", "contract", "calls_contract", line=7),
                 edge("contract", "receiver", "calls"),
                 edge("sender", "receiver", "calls", line=9, origin="text_matched")]
        report = self.investigate(nodes, edges, "--path", "sender", "receiver")
        self.assertEqual(report["status"], "bounded_miss")
        self.assertEqual(report["findings"][0]["reason"], "contract")
        self.assertEqual(report["findings"][0]["site"]["line"], 7)
        self.assertEqual(report["findings"][0]["evidence"][0]["target_site"]["file_path"], "contract.ts")
        self.assertEqual(report["findings"][1]["reason"], "inferred_target")
        edges.append(edge("sender", "receiver", "calls", line=10))
        found = self.investigate(nodes, edges, "--path", "sender", "receiver")
        self.assertEqual(found["status"], "path_found")
        self.assertEqual(found["path_nodes"], ["sender", "receiver"])
        self.assertEqual(found["findings"], [])


if __name__ == "__main__":
    unittest.main()
