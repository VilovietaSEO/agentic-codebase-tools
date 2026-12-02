import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[2] / "code-graph"


class ScannerReplyContractTest(unittest.TestCase):
    def test_portable_reply_requires_admitted_paths_and_matching_callable_spans(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            scanner = root / "node"
            scanner.write_text('#!/bin/sh\nprintf \'%s\' "$SCANNER_REPLY"\n', encoding="utf-8")
            scanner.chmod(0o755)
            source = root / "fixture.ts"
            source.write_text("export function work() {}\nwork();\n", encoding="utf-8")
            snapshot = root / "graph.json"
            previous = b'{"nodes":[],"edges":[]}\n'
            snapshot.write_bytes(previous)
            declaration = {"file": str(source.resolve()), "line": 1, "column": 1, "endLine": 1, "endColumn": 26,
                           "kind": "function", "name": "work", "qualifiedName": "work"}
            call = {"file": str(source.resolve()), "line": 2, "column": 1, "endLine": 2, "endColumn": 7,
                    "type": "calls", "target": declaration}
            facts = {"parsedFiles": [str(source.resolve())], "syntaxErrorFiles": [], "declarations": [declaration],
                     "relationships": [call]}

            def index(payload):
                reply = {"coverage": {"parsed_files": 1, "syntax_error_files": 0},
                         "launches": [], "schemas": [], "entrypoints": [], "sourceFacts": payload}
                env = {**os.environ, "PATH": os.pathsep.join((str(root), os.defpath)), "SCANNER_REPLY": json.dumps(reply)}
                return subprocess.run([sys.executable, str(CLI), "index-source", "--base-path", str(root),
                                       "--output", str(snapshot)], capture_output=True, text=True, env=env)

            cases = [
                ({**facts, "parsedFiles": [str(root / "unsubmitted.ts")]}, "reply.sourceFacts.parsedFiles[0]"),
                ({**facts, "relationships": [{**call, "target": {**declaration, "endColumn": 27}}]},
                 "reply.sourceFacts.relationships[0].target"),
                ({**facts, "relationships": [{**call, "source": {**declaration, "endColumn": 27}}]},
                 "reply.sourceFacts.relationships[0].source"),
                ({**facts, "relationships": [{**call, "endColumn": 1}]}, "reply.sourceFacts.relationships[0]"),
            ]
            for payload, expected in cases:
                with self.subTest(field=expected):
                    result = index(payload)
                    self.assertEqual(result.returncode, 1, result)
                    self.assertIn(f"Scanner reply contract error at {expected}:", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertEqual(snapshot.read_bytes(), previous)

            accepted = index(facts)
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            output = json.loads(snapshot.read_bytes())
            call_edge, = (edge for edge in output["edges"] if edge["type"] == "calls")
            self.assertEqual(call_edge["source"], "fixture.ts")
            self.assertEqual((call_edge["line"], call_edge["end_column"]), (2, 7))
            self.assertEqual(call_edge["attributes"]["evidence_kind"], "static_resolved")

    def test_scanner_reply_validation_and_legacy_callback_compatibility(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            scanner = root / "node"
            scanner.write_text('#!/bin/sh\nprintf \'%s\' "$SCANNER_REPLY"\n', encoding="utf-8")
            scanner.chmod(0o755)
            source = root / "fixture.ts"
            source.write_text("export const fixture = true;\n", encoding="utf-8")
            export = root / "export.json"
            export.write_text(json.dumps({"nodes": [{"id": "fixture.ts", "kind": "file",
                                                      "file_path": "fixture.ts"}], "edges": []}), encoding="utf-8")
            output = root / "snapshot.json"
            previous = b'{"nodes":[],"edges":[]}\n'
            output.write_bytes(previous)
            reply = {"coverage": {"parsed_files": 1, "syntax_error_files": 0},
                     "launches": [], "schemas": [], "entrypoints": []}
            site = {"file": str(source.resolve()), "line": 1, "column": 1}
            entrypoint = {**site, "kind": "mcp_tool", "nameResolution": "static", "schemas": []}
            target = {**site, "kind": "function"}

            def with_calls(calls):
                handler = {"role": "handler", "index": 0, "target": target, "calls": calls}
                return {**reply, "entrypoints": [{**entrypoint, "name": "fixture", "handlers": [handler]}]}

            def import_reply(payload):
                env = {**os.environ, "PATH": os.pathsep.join((str(root), os.defpath)),
                       "SCANNER_REPLY": json.dumps(payload)}
                return subprocess.run(
                    [sys.executable, str(CLI), "import-gortex", str(export),
                     "--source-root", str(root), "--output", str(output)],
                    env=env, capture_output=True, text=True,
                )

            call_path = "reply.entrypoints[0].handlers[0].calls[0]"
            call = {**site, "target": {**target, "name": "execute"}}
            cases = [
                ({}, "reply.coverage"),
                ({**reply, "coverage": {"parsed_files": True, "syntax_error_files": 0}},
                 "reply.coverage.parsed_files"),
                ({**reply, "launches": [{**site, "line": "1"}]}, "reply.launches[0].line"),
                ({**reply, "schemas": [{**site, "type": "validates_with",
                                         "target": {**site, "file": str(root / "unsubmitted.ts")}}]},
                 "reply.schemas[0].target.file"),
                (with_calls([{**site, "target": None}]), f"{call_path}.target"),
                (with_calls([{**call, "endLine": 1}]), f"{call_path}.endColumn"),
                (with_calls([{**call, "endColumn": 2}]), f"{call_path}.endLine"),
                (with_calls([{**call, "endLine": 1, "endColumn": 1}]), call_path),
            ]
            for payload, expected in cases:
                with self.subTest(field=expected):
                    result = import_reply(payload)
                    self.assertEqual(result.returncode, 1, result)
                    self.assertIn(f"Scanner reply contract error at {expected}:", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertEqual(output.read_bytes(), previous)

            with self.subTest("legacy calls without ends"):
                calls = [
                    {"line": 2, "column": 3, "target": {**target, "name": "single"}},
                    {"line": 3, "column": 3, "target": {**target, "name": "outer"}},
                    {"line": 3, "column": 3, "target": {**target, "name": "inner"}},
                ]
                result = import_reply(with_calls(calls))
                self.assertEqual(result.returncode, 0, result.stderr)
                graph = json.loads(output.read_text(encoding="utf-8"))
                names_by_id = {node["id"]: node.get("name") for node in graph["nodes"]}
                edges = [edge for edge in graph["edges"] if edge["type"] == "calls"]
                prefix = "adw-node-entrypoint:fixture.ts:1:1:fixture:callback:0"
                self.assertEqual([(names_by_id[edge["target"]], edge["id"]) for edge in edges], [
                    ("single", f"{prefix}:2:3"), ("outer", f"{prefix}:3:3:legacy:2"),
                    ("inner", f"{prefix}:3:3:legacy:3"),
                ])
                for edge in edges:
                    self.assertNotIn("end_line", edge)
                    self.assertNotIn("end_column", edge)
