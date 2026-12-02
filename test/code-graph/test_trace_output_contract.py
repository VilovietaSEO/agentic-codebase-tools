"""Verify that native graph generation preserves and accounts for runtime-trace inputs."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[2] / "code-graph"


class TraceOutputContractTest(unittest.TestCase):
    def test_generate_reports_trace_coverage_without_claiming_checkout_revision(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "backend" / "worker.py"
            source.parent.mkdir()
            source.write_text("def run():\n    return True\n", encoding="utf-8")
            operation = {"type": "write", "collection": "jobs"}
            trace = root / "runtime.jsonl"
            trace.write_text("\n".join([
                json.dumps({"module_name": "backend.worker", "db_operations": [operation, None]}),
                "{not json",
                json.dumps({"module_name": "backend.missing", "db_operations": [operation]}),
                json.dumps({"module_name": "backend.worker", "db_operations": {"write": "jobs"}}),
                json.dumps({"module_name": "backend.worker", "db_operations": [{"type": "write", "collection": " "}]}),
                json.dumps(["not a trace record"]),
                "",
                json.dumps({"module_name": "backend/worker.py", "db_operations": [
                    {"type": "read", "collection": "jobs"},
                ]}),
            ]) + "\n", encoding="utf-8")
            output = root / "graph.json"
            command = [sys.executable, str(CLI), "generate", "--runtime-traces", str(trace)]
            published = subprocess.run(
                [*command, "--output", str(output)], cwd=root, capture_output=True, text=True,
            )
            self.assertEqual(published.returncode, 0, published.stderr)
            graph = json.loads(output.read_bytes())
            self.assertEqual(graph["metadata"]["runtime_trace"], {
                "accepted_rows": 2,
                "skipped_rows": 5,
                "skipped_rows_by_reason": {
                    "malformed_json": 1,
                    "invalid_record": 2,
                    "unmatched_source": 1,
                    "ambiguous_source": 0,
                    "no_usable_operations": 1,
                },
                "source_files": 1,
                "checkout_revision": "unverified",
            })
            observed_operations = {
                (edge["source"], edge["target"], edge["type"]) for edge in graph["edges"]
                if "observed" in edge.get("attributes", {}).get("evidence", [])
            }
            self.assertEqual(observed_operations, {
                ("backend/worker.py", "collection:jobs", "reads"),
                ("backend/worker.py", "collection:jobs", "writes"),
            })
            query = [sys.executable, str(CLI), "query", "--graph", str(output), "--json"]
            stats = subprocess.run([*query, "--stats"], capture_output=True, text=True)
            self.assertEqual(stats.returncode, 0, stats.stderr)
            self.assertEqual(
                json.loads(stats.stdout)["snapshot_coverage"]["runtime_trace"],
                graph["metadata"]["runtime_trace"],
            )
            neighborhood = subprocess.run(
                [*query, "--neighborhood", "backend/worker.py"],
                capture_output=True, text=True,
            )
            self.assertEqual(neighborhood.returncode, 0, neighborhood.stderr)
            response = json.loads(neighborhood.stdout)
            self.assertEqual(response["metadata"]["snapshot_coverage"]["runtime_trace"],
                             graph["metadata"]["runtime_trace"])
            self.assertTrue(any(
                edge["source"] == "backend/worker.py" and edge["target"] == "collection:jobs"
                and edge["type"] == "writes"
                and "observed" in edge.get("attributes", {}).get("evidence", [])
                for edge in response["edges"]
            ))
            validation = subprocess.run(
                [*command, "--validate"], cwd=root, capture_output=True, text=True,
            )
            self.assertEqual(validation.returncode, 0, validation.stderr)
            for result in (published, validation):
                self.assertIn("2 accepted, 5 skipped", result.stderr)
                self.assertIn("Checkout revision is unverified.", result.stderr)

    def test_generate_preserves_runtime_trace(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "backend" / "worker.py"
            source.parent.mkdir()
            source.write_text('def run():\n    return True\n')
            trace = root / "runtime.jsonl"
            original = (json.dumps({
                "module_name": "backend.worker",
                "db_operations": [{"type": "write", "collection": "jobs"}],
            }) + "\n").encode()

            def generate(output, *flags):
                return subprocess.run(
                    [sys.executable, str(CLI), "generate", "--runtime-traces", "runtime.jsonl",
                     "--output", str(output), *flags],
                    cwd=root, capture_output=True, text=True,
                )

            (root / "nested").mkdir()
            link = root / "trace-symlink.jsonl"
            trace.write_bytes(original)
            link.symlink_to(trace)
            hard_link = root / "trace-hardlink.jsonl"
            hard_link.hardlink_to(trace)
            for path in (trace, "nested/../runtime.jsonl", link, hard_link):
                with self.subTest(output=path):
                    trace.write_bytes(original)
                    protected = generate(path)
                    self.assertNotEqual(protected.returncode, 0, protected.stderr)
                    self.assertIn("--output must differ from --runtime-traces", protected.stderr)
                    self.assertEqual(trace.read_bytes(), original)
                    self.assertEqual(Path(root, path).read_bytes(), original)

            validation = generate(trace, "--validate")
            self.assertEqual(validation.returncode, 0, validation.stderr)
            self.assertIn("Graph Validation Results", validation.stdout)
            self.assertEqual(trace.read_bytes(), original)

            output = root / "graph.json"
            published = generate(output)
            self.assertEqual(published.returncode, 0, published.stderr)
            graph = json.loads(output.read_bytes())
            self.assertTrue(any(edge["source"] == "backend/worker.py"
                                and edge["target"] == "collection:jobs" for edge in graph["edges"]))
            self.assertEqual(trace.read_bytes(), original)

    def test_only_admitted_unambiguous_files_receive_observations_and_callable_trace_keeps_file_scope(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for base in ("apps/first", "tools/second"):
                file = root / base / "worker.py"
                file.parent.mkdir(parents=True)
                file.write_text("def run(): pass\nif __name__ == '__main__': run()\n", encoding="utf-8")
            trace = root / "runtime.jsonl"
            rows = [
                {"module_name": "worker", "db_operations": [{"type": "write", "collection": "ambiguous"}]},
                {"source_path": "apps/first/worker.py", "db_operations": [{"type": "write", "collection": "jobs"}]},
                {"source_path": "ignored/worker.py", "db_operations": [{"type": "read", "collection": "omitted"}]},
            ]
            trace.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
            graph_path = root / "graph.json"
            command = [sys.executable, str(CLI)]
            result = subprocess.run([
                *command, "index-source", "--base-path", str(root), "--output", str(graph_path),
                "--python-root", "apps/first", "--python-root", "tools/second", "--runtime-traces", str(trace),
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            graph = json.loads(graph_path.read_bytes())
            coverage = graph["metadata"]["runtime_trace"]
            self.assertEqual(coverage["accepted_rows"], 1)
            self.assertEqual(coverage["skipped_rows_by_reason"]["ambiguous_source"], 1)
            self.assertEqual(coverage["skipped_rows_by_reason"]["unmatched_source"], 1)
            entry = next(node["id"] for node in graph["nodes"]
                         if node["type"] == "cli_command" and node["file_path"] == "apps/first/worker.py")
            result = subprocess.run([
                *command, "query", "--graph", str(graph_path), "--entrypoint", entry, "--json",
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            effects = json.loads(result.stdout)["metadata"]["effects"]
            self.assertEqual(effects["possible"], [])
            self.assertEqual([(effect["source"], effect["target"], effect["evidence_scope"])
                              for effect in effects["observed"]],
                             [("apps/first/worker.py", "collection:jobs", "file")])
