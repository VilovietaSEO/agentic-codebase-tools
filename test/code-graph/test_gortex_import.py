"""Verify that a Gortex export can be queried without losing relationship evidence."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[2] / "code-graph"


class GortexImportTest(unittest.TestCase):
    def test_symbol_lookup_and_parallel_call_sites(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            source = root / "source.json"
            imported = root / "graph.json"
            caller = "demo/src/index.ts::run"
            worker = "demo/scripts/worker.py::execute"
            unrelated = "demo/src/other.ts::runOther"
            source.write_text(json.dumps({
                "nodes": [
                    {"id": caller, "kind": "function", "name": "run", "language": "typescript"},
                    {"id": worker, "kind": "function", "name": "execute", "language": "python"},
                    {"id": unrelated, "kind": "function", "name": "runOther", "language": "typescript"},
                ],
                "edges": [
                    {"from": caller, "to": worker, "kind": "calls", "line": 11, "origin": "ast_resolved"},
                    {"from": caller, "to": worker, "kind": "calls", "line": 12, "origin": "text_matched"},
                    {"from": caller, "to": "unresolved::exec", "kind": "calls", "line": 15},
                    {"from": unrelated, "to": "unresolved::exec", "kind": "calls", "line": 27},
                ],
                "truncated": True,
            }))

            def run(*args):
                return subprocess.run([sys.executable, str(CLI), *map(str, args)],
                                      check=True, capture_output=True, text=True).stdout

            run("import-gortex", source, "-o", imported)
            symbol = json.loads(run("query", "--graph", imported, "--symbol", "execute",
                                    "--language", "python", "--json"))
            self.assertEqual([node["id"] for node in symbol["nodes"]], [worker])
            result = json.loads(run("query", "--graph", imported, "--neighborhood", worker,
                                    "--direction", "incoming", "--edge-type", "calls", "--json"))
            self.assertEqual({(edge["line"], edge["origin"]) for edge in result["edges"]},
                             {(11, "ast_resolved"), (12, "text_matched")})
            snapshot = json.loads(imported.read_text())
            self.assertTrue(snapshot["metadata"]["truncated"])
            self.assertEqual(snapshot["metadata"]["missing_endpoint_count"], 1)
            caller_view = json.loads(run("query", "--graph", imported, "--neighborhood", caller,
                                         "--depth", 2, "--edge-type", "calls", "--json"))
            unresolved = next(node for node in caller_view["nodes"] if node["id"] == "unresolved::exec")
            self.assertEqual(unresolved["type"], "missing_endpoint")
            self.assertTrue(unresolved["metadata"]["missing_from_export"])
            self.assertEqual({edge["line"] for edge in caller_view["edges"]}, {11, 12, 15})
            self.assertNotIn(unrelated, {node["id"] for node in caller_view["nodes"]})
            self.assertEqual(caller_view["metadata"]["levels_traversed"], 1)
            self.assertEqual(caller_view["metadata"]["missing_endpoint_count"], 1)
            self.assertTrue(caller_view["metadata"]["snapshot_coverage"]["truncated"])
            self.assertFalse(symbol["metadata"]["truncated"])
            self.assertTrue(symbol["metadata"]["snapshot_coverage"]["truncated"])

            unresolved_view = json.loads(run("query", "--graph", imported, "--neighborhood",
                                             "unresolved::exec", "--direction", "incoming", "--json"))
            self.assertEqual({edge["source"] for edge in unresolved_view["edges"]}, {caller, unrelated})
            route = json.loads(run("query", "--graph", imported, "--path", caller, worker,
                                   "--edge-type", "calls", "--json"))
            self.assertEqual([node["id"] for node in route["nodes"]], [caller, worker])
            self.assertEqual([edge["line"] for edge in route["edges"]], [11, 12])
            no_route = json.loads(run("query", "--graph", imported, "--path", worker, caller, "--json"))
            self.assertFalse(no_route["metadata"]["found"])

    def test_source_enrichment_recovers_a_python_launch_and_filters_dynamic_calls(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            source = root / "source.json"
            imported = root / "graph.json"
            runner_path = "demo/runner.ts"
            python_path = "demo/task.py"
            caller = f"{runner_path}::Runner.run"
            entry = f"{runner_path}::start"
            runner = '''import * as cp from 'node:child_process';
import * as path from 'node:path';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
const launch = promisify(cp.execFile);
const dir = path.dirname(fileURLToPath(import.meta.url));
class Runner {
  readonly script: string;
  constructor() { this.script = path.join(dir, 'task.py'); }
  run(dynamic: string) {
    launch('python3', [this.script]);
    launch('python3', [dynamic]);
    launch('python3', [path.join(dir, 'missing.py')]);
    launch('python3', ['task.py']);
  }
  fake(launch: Function) { launch('python3', [this.script]); }
}
class Ambiguous {
  readonly script: string;
  constructor(flag: boolean) {
    this.script = path.join(dir, 'task.py');
    if (flag) this.script = path.join(dir, 'other.py');
  }
  run() { launch('python3', [this.script]); }
}
function start() { return new Runner().run(''); }
'''
            (root / "runner.ts").write_text(runner)
            (root / "task.py").write_text("pass\n")
            (root / "other.py").write_text("pass\n")
            source.write_text(json.dumps({
                "nodes": [
                    {"id": runner_path, "kind": "file", "file_path": runner_path, "repo_prefix": "demo"},
                    {"id": caller, "kind": "method", "name": "run", "start_line": 10,
                     "file_path": runner_path, "repo_prefix": "demo"},
                    {"id": entry, "kind": "function", "name": "start", "start_line": 26,
                     "file_path": runner_path, "repo_prefix": "demo"},
                ],
                "edges": [{"from": entry, "to": caller, "kind": "calls", "origin": "ast_resolved"}],
            }))

            def run(*args):
                return subprocess.run([sys.executable, str(CLI), *map(str, args)],
                                      check=True, capture_output=True, text=True).stdout

            run("import-gortex", source, "--source-root", root, "-o", imported)
            result = json.loads(run("query", "--graph", imported, "--path", entry, python_path,
                                    "--edge-type", "calls", "--edge-type", "spawns", "--json"))
            self.assertEqual([node["id"] for node in result["nodes"]], [entry, caller, python_path])
            self.assertEqual(result["metadata"]["hops"], 2)
            self.assertEqual(result["metadata"]["snapshot_coverage"]["source_python_launch_count"], 1)
            self.assertEqual([(edge["type"], edge["origin"]) for edge in result["edges"]],
                             [("calls", "ast_resolved"), ("spawns", "adw_static_subprocess")])
            self.assertEqual(result["edges"][1]["line"], 11)
            bounded = json.loads(run("query", "--graph", imported, "--path", entry, python_path,
                                     "--depth", 1, "--json"))
            self.assertFalse(bounded["metadata"]["found"])

    def test_source_enrichment_resolves_zod_calls_and_type_derivation(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            source = root / "source.json"
            imported = root / "graph.json"
            (root / "schema.ts").write_text(
                'import { z as schema } from "zod";\n'
                'export const Payload = schema.object({ value: schema.string() }).strict();\n'
                'export type PayloadInput = schema.input<typeof Payload>;\n'
            )
            (root / "barrel.ts").write_text('export { Payload as Shape } from "./schema.js";\n')
            (root / "runner.ts").write_text(
                'import { Shape as validator } from "./barrel.js";\n'
                'export function run(input: unknown) {\n'
                '  const checked = validator.safeParse(input);\n'
                '  return validator.parse(JSON.parse("{}"));\n'
                '}\n'
                'export function unrelated(validator: { parse(x: unknown): unknown }) {\n'
                '  return validator.parse({});\n'
                '}\n'
            )
            validator_id = "demo/schema.ts::Payload"
            type_id = "demo/schema.ts::PayloadInput"
            runner_id = "demo/runner.ts::run"
            nodes = [
                {"id": f"demo/{name}.ts", "kind": "file", "file_path": f"demo/{name}.ts", "repo_prefix": "demo"}
                for name in ("schema", "barrel", "runner")
            ] + [
                {"id": validator_id, "kind": "variable", "name": "Payload", "start_line": 2,
                 "file_path": "demo/schema.ts", "repo_prefix": "demo"},
                {"id": type_id, "kind": "type", "name": "PayloadInput", "start_line": 3,
                 "file_path": "demo/schema.ts", "repo_prefix": "demo"},
                {"id": runner_id, "kind": "function", "name": "run", "start_line": 2,
                 "file_path": "demo/runner.ts", "repo_prefix": "demo"},
            ]
            source.write_text(json.dumps({"nodes": nodes, "edges": []}))

            def run(*args):
                return subprocess.run([sys.executable, str(CLI), *map(str, args)],
                                      check=True, capture_output=True, text=True).stdout

            run("import-gortex", source, "--source-root", root, "-o", imported)
            result = json.loads(run("query", "--graph", imported, "--neighborhood", validator_id,
                                    "--direction", "incoming", "--edge-type", "validates_with",
                                    "--edge-type", "derives_from", "--json"))
            self.assertEqual(result["metadata"]["snapshot_coverage"]["source_zod_relationship_count"], 3)
            self.assertEqual({(e["source"], e["line"], e["attributes"]["method"]) for e in result["edges"]}, {
                (runner_id, 3, "safeParse"), (runner_id, 4, "parse"), (type_id, 3, "input"),
            })
            call_sites = {edge["line"]: edge["attributes"] for edge in result["edges"] if edge["source"] == runner_id}
            self.assertEqual(call_sites[3]["input_binding"], "input")
            self.assertEqual(call_sites[3]["result_binding"], "checked")
            self.assertEqual(call_sites[4]["result"], "return")
            self.assertEqual(call_sites[4]["input_call"], "JSON.parse")

    def test_python_process_flow_distinguishes_validated_values_and_reassigned_stdout(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            source = root / "source.json"
            imported = root / "graph.json"
            runner = '''import { execFile } from 'node:child_process';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { z } from 'zod';
const launch = promisify(execFile);
const script = join(dirname(fileURLToPath(import.meta.url)), 'job.py');
const Input = z.object({ payload: z.string() });
const Output = z.object({ result: z.string() });
async function checked(input: unknown) {
  const value = Input.parse(input);
  const alias = value;
  let stdout: string;
  ({ stdout } = await launch('python3', [script, '--input', JSON.stringify(alias)]));
  return Output.parse(JSON.parse(stdout));
}
async function raw(input: unknown) {
  Input.parse(input);
  const { stdout } = await launch('python3', [script, JSON.stringify(input)]);
  return Output.parse(JSON.parse(stdout));
}
async function overwritten(input: unknown) {
  let stdout: string;
  ({ stdout } = await launch('python3', [script, JSON.stringify(input)]));
  stdout = '{}';
  return Output.parse(JSON.parse(stdout));
}
'''
            (root / "runner.ts").write_text(runner)
            (root / "job.py").write_text("pass\n")
            runner_id = "demo/runner.ts"
            nodes = [{"id": runner_id, "kind": "file", "file_path": runner_id, "repo_prefix": "demo"}]
            for index, line in enumerate(runner.splitlines(), 1):
                if line.startswith("async function "):
                    name = line.removeprefix("async function ").split("(")[0]
                    nodes.append({"id": f"{runner_id}::{name}", "kind": "function", "name": name,
                                  "start_line": index, "file_path": runner_id, "repo_prefix": "demo"})
            source.write_text(json.dumps({"nodes": nodes, "edges": []}))
            subprocess.run([sys.executable, str(CLI), "import-gortex", str(source), "--source-root", str(root),
                            "-o", str(imported)], check=True, capture_output=True, text=True)
            graph = json.loads(imported.read_text())
            flows = {edge["source"].split("::")[-1]: edge["attributes"]["value_flow"]
                     for edge in graph["edges"] if edge["type"] == "spawns"}
            self.assertEqual(set(flows), {"checked", "raw", "overwritten"})
            argument, = flows["checked"]["arguments"]
            self.assertEqual((argument["index"], argument["origin"], argument["validation"]["line"]),
                             (2, "zod_parse_result", 11))
            self.assertEqual([step["kind"] for step in argument["steps"]],
                             ["const_binding", "const_binding", "json_stringify"])
            self.assertEqual(flows["checked"]["stdout"][0]["validation"]["line"], 15)
            self.assertTrue(flows["checked"]["stdout"][0]["returned"])
            self.assertEqual(flows["raw"]["arguments"][0]["origin"], "parameter")
            self.assertEqual(flows["raw"]["stdout"][0]["binding"], "stdout")
            self.assertNotIn("stdout", flows["overwritten"])


    def test_partial_source_enrichment_exposes_coverage(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "valid.ts").write_text("export const ready = true;")
            (root / "invalid.ts").write_text("const =")
            source = root / "source.json"
            graph = root / "graph.json"
            source.write_text(json.dumps({"nodes": [
                {"id": name, "kind": "file", "file_path": name}
                for name in ("valid.ts", "invalid.ts", "missing.ts")
            ], "edges": []}))
            result = subprocess.run([sys.executable, str(CLI), "import-gortex", str(source),
                                     "--source-root", str(root), "-o", str(graph)],
                                    check=True, capture_output=True, text=True)
            self.assertIn("parsed 1 of 3 indexed files", result.stdout)
            result = subprocess.run([sys.executable, str(CLI), "query", "--graph", str(graph), "--stats", "--json"],
                                    check=True, capture_output=True, text=True)
            coverage = json.loads(result.stdout)["snapshot_coverage"]["source_enrichment_coverage"]
            self.assertEqual((coverage["indexed_files"], coverage["submitted_files"], coverage["parsed_files"],
                              coverage["missing_files"], coverage["syntax_error_files"]), (3, 2, 1, 1, 1))


    def test_node_entrypoints_resolve_handlers_and_contracts(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            source = root / "source.json"
            imported = root / "graph.json"
            (root / "runner.ts").write_text('''import type { McpServer as Server } from '@modelcontextprotocol/server';
import { Hono as Router } from 'hono';
const Input = { type: 'object' };
const Output = { type: 'object' };
const toolName = 'demo_tool';
function execute(input: unknown) { return { input }; }
function guard() {}
export function register(server: Server, dynamicName: string) {
  server.registerTool(toolName, { inputSchema: Input, outputSchema: Output }, (input) => execute(input));
  const add = server.registerTool.bind(server) as typeof server.registerTool;
  add(dynamicName, { inputSchema: Input }, execute);
}
const router = new Router();
router.get('/demo', guard, (context) => execute(context));
const fake = { get() {}, registerTool() {} };
fake.get('/unrelated', execute);
fake.registerTool('unrelated', {}, execute);
''')
            node = {"id": "demo/runner.ts", "kind": "file", "file_path": "demo/runner.ts", "repo_prefix": "demo"}
            source.write_text(json.dumps({"nodes": [node], "edges": []}))
            subprocess.run([sys.executable, str(CLI), "import-gortex", str(source), "--source-root", str(root),
                            "-o", str(imported)], check=True, capture_output=True, text=True)
            graph = json.loads(imported.read_text())
            by_id = {n["id"]: n for n in graph["nodes"]}
            entries = {n["name"]: n for n in graph["nodes"] if n["kind"] in {"http_route", "mcp_tool"}}
            self.assertEqual(set(entries), {"demo_tool", "[dynamic tool name]", "GET /demo"})
            self.assertEqual(entries["[dynamic tool name]"]["metadata"]["name_resolution"], "dynamic")
            self.assertEqual(entries["GET /demo"]["metadata"]["path_scope"], "router_relative")

            def outgoing(node_id):
                return [e for e in graph["edges"] if e["source"] == node_id]

            tool_edges = outgoing(entries["demo_tool"]["id"])
            schemas = {e["attributes"]["role"]: by_id[e["target"]]["name"]
                       for e in tool_edges if e["type"] == "declares_schema"}
            self.assertEqual(schemas, {"inputSchema": "Input", "outputSchema": "Output"})
            tool_handler, = (e["target"] for e in tool_edges if e["type"] == "dispatches_to")
            called, = outgoing(tool_handler)
            self.assertEqual((called["type"], by_id[called["target"]]["name"], called["line"]), ("calls", "execute", 9))
            route_edges = outgoing(entries["GET /demo"]["id"])
            self.assertEqual([(e["type"], e["attributes"]["callback_index"]) for e in route_edges],
                             [("uses_middleware", 0), ("dispatches_to", 1)])

    def test_chained_callback_calls_preserve_each_relationship(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            source = root / "source.json"
            imported = root / "graph.json"
            (root / "runner.ts").write_text('''import { Hono } from 'hono';
class Service {
  verify() { return this; }
}
function service() { return new Service(); }
const router = new Hono();
router.get('/demo', () => service().verify()
  .verify());
''', encoding="utf-8")
            node = {"id": "runner.ts", "kind": "file", "file_path": "runner.ts"}
            source.write_text(json.dumps({"nodes": [node], "edges": []}), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(CLI), "import-gortex", str(source), "--source-root", str(root),
                 "--output", str(imported)], capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            graph = json.loads(imported.read_text(encoding="utf-8"))
            target_names = {n["id"]: n.get("name") for n in graph["nodes"]}
            handler, = (e["target"] for e in graph["edges"] if e["type"] == "dispatches_to")
            calls = [e for e in graph["edges"] if e["source"] == handler and e["type"] == "calls"]
            self.assertEqual(len(calls), 3)
            self.assertEqual(len({e["id"] for e in calls}), 3)
            self.assertEqual({(e["line"], e["column"]) for e in calls}, {(7, 27)})
            self.assertEqual({(target_names[e["target"]], e["end_line"], e["end_column"]) for e in calls},
                             {("service", 7, 36), ("verify", 7, 45), ("verify", 8, 12)})

            query = subprocess.run(
                [sys.executable, str(CLI), "query", "--graph", str(imported), "--neighborhood", handler,
                 "--direction", "outgoing", "--edge-type", "calls", "--json"],
                check=True, capture_output=True, text=True,
            )
            result = json.loads(query.stdout)
            self.assertCountEqual(result["edges"], calls)
            self.assertTrue({e["target"] for e in calls}.issubset({n["id"] for n in result["nodes"]}))


if __name__ == "__main__":
    unittest.main()
