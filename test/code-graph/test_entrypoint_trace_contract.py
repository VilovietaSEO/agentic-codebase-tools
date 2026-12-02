"""Exercise bounded, source-backed entrypoint traces through the CLI."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[2] / "code-graph"


def node(node_id, node_type, **fields):
    return {"id": node_id, "type": node_type, **fields}


def route(node_id, path, method="GET"):
    return node(node_id, "http_route", metadata={
        "declared_path": path, "method": method, "path_scope": "router_relative",
    })


def edge(source, target, kind, **fields):
    return {"source": source, "target": target, "type": kind, **fields}


class EntrypointTraceContractTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.snapshot = Path(temporary.name) / "snapshot.json"

    def query(self, nodes, edges, *args, status=0, metadata=None):
        self.snapshot.write_text(json.dumps({
            "nodes": nodes, "edges": edges, "metadata": metadata or {},
        }), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(CLI), "query", "--graph", str(self.snapshot), "--json", *args],
            text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, status, result.stderr + result.stdout[:500])
        return json.loads(result.stdout)

    def test_declared_http_path_and_method_and_explicit_id(self):
        nodes = [
            route("v2", "/items", "POST"), route("v1", "/items", "POST"),
            route("read", "/items"), route("dynamic", None),
            node("items", "function", name="list_items"),
            node("legacy", "file", endpoints=[{"path": "/old", "function": "legacy_view"}]),
        ]
        edges = [edge("read", "items", "dispatches_to")]
        result = self.query(nodes, edges, "--trace", "/items")
        self.assertEqual(result["metadata"]["entrypoint_id"], "read")
        self.assertEqual(result["metadata"]["path_scope"], "router_relative")
        self.assertEqual(result["metadata"]["endpoint"], "GET /items")
        self.assertEqual(result["edges"], edges)
        duplicate = self.query(nodes, edges, "--trace", "/items", "--method", "POST", status=1)
        self.assertEqual(duplicate["metadata"]["candidate_ids"], ["v1", "v2"])
        explicit = self.query(nodes, edges, "--entrypoint", "v2")
        self.assertEqual([row["id"] for row in explicit["nodes"]], ["v2"])
        legacy = self.query(nodes, edges, "--trace", "/old")
        self.assertEqual(legacy["metadata"]["handler"]["function"], "legacy_view")
        listed = self.query(nodes, edges, "--list-endpoints")
        self.assertEqual([row["path"] for row in listed], ["/old", "/items", "/items", "/items"])
        self.assertIn({"path": "/items", "method": "GET", "entrypoint_id": "read", "handler": "items",
                       "function": "list_items", "path_scope": "router_relative", "auth_required": None}, listed)
        unknown = self.query(nodes, edges, "--entrypoint", "items", status=1)
        self.assertIn("Entrypoint not found", unknown["metadata"]["error"])

    def test_trace_follows_supported_calls_and_python_process_with_scoped_effects(self):
        nodes = [
            node("registrar", "file"),
            route("route", "/publish", "POST"),
            node("middleware", "function"),
            node("handler", "function", file_path="router.ts"),
            node("publish", "function"),
            node("contract", "interface"),
            node("unrelated", "function", file_path="router.ts"),
            node("worker.py", "file"),
            node("main-guard", "cli_command"),
            node("main", "function"),
            node("schema", "variable"),
            node("missing", "missing_endpoint"),
            node("published.txt", "file_resource"),
            node("other.txt", "file_resource"),
            node("bundle", "file_resource"),
        ]
        observed = {"evidence": ["observed"], "evidence_scope": "file"}
        edges = [
            edge("registrar", "route", "registers", line=3),
            edge("route", "middleware", "uses_middleware", line=3),
            edge("route", "handler", "dispatches_to", line=3),
            edge("route", "schema", "declares_schema", line=3),
            edge("handler", "schema", "validates_with", line=7),
            edge("handler", "publish", "calls", line=8),
            edge("handler", "contract", "calls_contract", line=9),
            edge("handler", "missing", "calls", line=10, column=3,
                 attributes={"resolution_reason": "dynamic_dispatch"}),
            edge("handler", "unrelated", "imports", line=1),
            edge("publish", "handler", "calls", line=15),
            edge("publish", "worker.py", "spawns", line=16),
            edge("worker.py", "main-guard", "registers", line=8),
            edge("worker.py", "bundle", "reads", attributes=observed),
            edge("worker.py", "other.txt", "writes", line=2),
            edge("main-guard", "main", "dispatches_to", line=9),
            edge("main", "published.txt", "writes", line=6),
            edge("contract", "other.txt", "writes"),
            edge("missing", "other.txt", "writes"),
            edge("unrelated", "other.txt", "writes"),
        ]
        coverage = {"runtime_trace": {"accepted_rows": 1, "skipped_rows": 0, "checkout_revision": "unverified"}}
        trace = self.query(nodes, edges, "--trace", "/publish", "--method", "POST", metadata=coverage)
        self.assertEqual(trace["metadata"]["snapshot_coverage"], coverage)
        self.assertEqual(trace["edges"][0], edges[0])
        self.assertEqual(trace["metadata"]["missing_endpoint_count"], 1)
        self.assertEqual(trace["metadata"]["traversal"]["unresolved_count"], 1)
        self.assertEqual(trace["metadata"]["traversal"]["contract_count"], 1)
        self.assertIn({
            "reason": "dynamic_dispatch", "source": "handler", "target": "missing", "edge_type": "calls",
            "file_path": "router.ts", "line": 10, "column": 3,
        }, trace["metadata"]["traversal"]["frontier"])
        self.assertNotIn("unrelated", {row["id"] for row in trace["nodes"]})
        self.assertTrue({"declares_schema", "validates_with", "calls_contract", "spawns"}
                        <= {row["type"] for row in trace["edges"]})
        self.assertEqual(len(trace["edges"]), 15)
        effects = trace["metadata"]["effects"]
        self.assertEqual([(row["source"], row["target"]) for row in effects["possible"]], [
            ("main", "published.txt"),
        ])
        self.assertEqual([(row["target"], row["evidence_scope"]) for row in effects["observed"]], [
            ("bundle", "file"),
        ])
        self.assertEqual([row["target"] for row in effects["file_context"]], ["other.txt"])

    def test_trace_by_tool_job_and_node_cli_ids(self):
        nodes = [
            node("tool", "mcp_tool"), node("job", "scheduled_job"), node("bin", "cli_command"),
            node("launcher", "file"), node("run", "function"), node("sink", "function"),
        ]
        edges = [
            edge("tool", "run", "dispatches_to"), edge("job", "run", "dispatches_to"),
            edge("bin", "launcher", "dispatches_to"), edge("launcher", "run", "calls"),
            edge("run", "sink", "calls"),
        ]
        for entrypoint, path in (("tool", ["tool", "run", "sink"]), ("job", ["job", "run", "sink"]),
                                 ("bin", ["bin", "launcher", "run", "sink"])):
            with self.subTest(entrypoint=entrypoint):
                result = self.query(nodes, edges, "--entrypoint", entrypoint)
                self.assertEqual([row["id"] for row in result["nodes"]], path)

    def test_trace_discloses_a_registration_with_unresolved_callbacks(self):
        registration = route("route", "/item")
        registration.update(file_path="routes.ts", start_line=5, start_column=1)
        registration["metadata"].update(callback_count=4, resolved_callback_count=1)
        result = self.query(
            [registration, node("handler", "function"),
             node("dynamic", "missing_endpoint", metadata={"reason": "dynamic_callback"})],
            [edge("route", "handler", "dispatches_to"), edge("route", "dynamic", "uses_middleware", line=5)],
            "--trace", "/item",
        )
        traversal = result["metadata"]["traversal"]
        self.assertEqual(traversal["unresolved_count"], 3)
        self.assertEqual(traversal["frontier"], [{
            "reason": "callback_unresolved", "source": "route", "target": None, "edge_type": "dispatches_to",
            "file_path": "routes.ts", "line": 5, "column": 1,
        }, {
            "reason": "dynamic_callback", "source": "route", "target": "dynamic", "edge_type": "uses_middleware",
            "file_path": "routes.ts", "line": 5,
        }])

    def test_trace_depth_edge_limits_and_byte_limit(self):
        nodes = [node("command", "cli_command"), node("handler", "function", file_path="commands.py")]
        nodes.extend(node(f"callee-{i:04}", "function") for i in range(2050))
        edges = [edge("command", "handler", "dispatches_to")]
        edges.extend(edge("handler", f"callee-{i:04}", "calls", line=i + 3) for i in range(2050))

        shallow = self.query(nodes, edges, "--entrypoint", "command", "--depth", "1")
        self.assertEqual(shallow["edges"], edges[:1])
        self.assertTrue(shallow["metadata"]["traversal"]["depth_limit_reached"])
        self.assertFalse(shallow["metadata"]["traversal"]["edge_limit_reached"])
        default = self.query(nodes, edges, "--entrypoint", "command")
        self.assertEqual(default["edges"], edges[:200])
        self.assertTrue(default["metadata"]["traversal"]["edge_limit_reached"])
        clamped = self.query(nodes, edges, "--entrypoint", "command", "--limit", "5000", "--depth", "50")
        self.assertEqual(clamped["edges"], edges[:2000])
        self.assertEqual(clamped["metadata"]["traversal"]["max_depth"], 24)
        self.assertEqual(clamped["metadata"]["traversal"]["edge_limit"], 2000)

        nodes[1]["description"] = "λ" * 200_000
        large = self.query(nodes, edges[:1], "--entrypoint", "command", status=1)
        self.assertIn("1 MiB", large["metadata"]["error"])
        self.assertEqual(large["nodes"], [])
        narrowed = self.query(nodes, edges[:1], "--entrypoint", "command", "--depth", "0")
        self.assertEqual([row["id"] for row in narrowed["nodes"]], ["command"])

    def test_path_miss_reports_depth_and_bounded_missing_frontier(self):
        nodes = [node(n, "function", file_path="calls.py") for n in ("start", "worker", "sink")]
        edges = [edge("start", "worker", "calls", line=2)]
        edges.extend(edge("worker", f"missing-{i}", "calls", line=i + 4) for i in range(40))
        edges.extend([edge("worker", "start", "calls", line=50), edge("worker", "sink", "imports", line=51)])
        shallow = self.query(nodes, edges, "--path", "start", "sink", "--edge-type", "calls", "--depth", "1")
        self.assertFalse(shallow["metadata"]["found"])
        self.assertEqual(shallow["metadata"]["search_status"], "bounded_miss")
        self.assertTrue(shallow["metadata"]["traversal"]["depth_limit_reached"])
        missed = self.query(nodes, edges, "--path", "start", "sink", "--edge-type", "calls")
        traversal = missed["metadata"]["traversal"]
        self.assertEqual(traversal["unresolved_count"], 40)
        self.assertFalse(traversal["depth_limit_reached"])
        self.assertEqual(len(traversal["frontier"]), 25)
        self.assertEqual(traversal["frontier"][0]["file_path"], "calls.py")
        self.assertEqual(traversal["frontier"][-1]["line"], 28)
        found = self.query(nodes, edges, "--path", "start", "sink")
        self.assertTrue(found["metadata"]["found"])
        self.assertEqual([row["id"] for row in found["nodes"]], ["start", "worker", "sink"])

    def test_value_evidence_keeps_the_reached_entrypoint_origin(self):
        nodes = [
            route("route", "/item"), node("tool", "mcp_tool"),
            node("shared", "function", metadata={"value_flow": [
                {"entrypoint": "tool", "kind": "source", "binding": "tool_input"},
                {"entrypoint": "route", "kind": "source", "binding": "request"},
                {"entrypoint": "route", "kind": "check", "binding": "request"},
            ]}),
        ]
        edges = [edge("route", "shared", "dispatches_to"), edge("tool", "shared", "dispatches_to")]
        trace = self.query(nodes, edges, "--entrypoint", "route")
        self.assertNotIn("value_flow", trace["nodes"][1]["metadata"])
        self.assertEqual(trace["metadata"]["value_flow"], [
            {"callable": "shared", "entrypoint": "route", "kind": "source", "binding": "request"},
            {"callable": "shared", "entrypoint": "route", "kind": "check", "binding": "request"},
        ])


class NodeValueFlowTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.graph = self.root / "snapshot.json"
        (self.root / "store.ts").write_text("export function save(value: unknown) { return value; }\n")
        (self.root / "invalid.ts").write_text("import { z } from 'zod';\nexport const broken = z.string();\nlet bad =\n")
        (self.root / "rules.ts").write_text("""import { z } from 'zod';
const titleRule = z.string();
export function checkTitle(value: unknown) { return titleRule.parse(value); }
function checkQuantity(value: unknown) {
  if (typeof value !== 'number' || !Number.isInteger(value)) throw Error('invalid quantity');
  if (value < 1) throw Error('quantity required');
  return value;
}
export function checkRecord(value) {
  const quantity = checkQuantity(value.quantity);
  return saveQuantity(quantity);
}
function saveQuantity(value) { return value; }
export function mayReturnUnchecked(value) {
  if (typeof value !== 'string') return value;
  return value;
}
export function recursive(value) { return recursive(value); }
export function voidGuard(value) {
  if (typeof value !== 'string') throw Error('invalid');
}
export function replaceable(value) {
  if (typeof value !== 'string') throw Error('invalid');
  return value;
}
replaceable = value => value;
""")
        self.source = """import { Hono } from 'hono';
import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { z } from 'zod';
import { save } from './store.js';
import { broken } from './invalid.js';
import { checkTitle as decode, checkRecord, mayReturnUnchecked, recursive, voidGuard, replaceable } from './rules.js';
const app = new Hono();
const server = new McpServer({name:'test', version:'1'});
const schema = z.string();
async function checked(c) {
  const raw = await c.req.json();
  const parsed = schema.parse(raw.label);
  return save(parsed);
}
app.post('/checked', checked);
server.registerTool('shared', {inputSchema: schema}, checked);
app.post('/guard', async c => {
  const raw = await c.req.json();
  let value;
  value = raw.label;
  if (typeof value !== 'string') return c.json({error:true}, 400);
  return save(value);
});
app.post('/unchecked-sibling', async c => {
  const raw = await c.req.json();
  if (typeof raw.label !== 'string') return null;
  return save(raw.description);
});
app.post('/cast', async c => {
  const raw = await c.req.json();
  const value = raw.label as string;
  return save(value);
});
app.post('/reassigned', async c => {
  const raw = await c.req.json();
  let value = raw.label;
  if (typeof value !== 'string') return null;
  value = 42;
  return save(value);
});
app.post('/shadowed', async c => {
  const raw = await c.req.json();
  const value = raw.label;
  {
    const value = raw.description;
    if (typeof value !== 'string') return null;
  }
  return save(value);
});
app.post('/fallthrough', async c => {
  const raw = await c.req.json();
  const value = raw.label;
  if (typeof value !== 'string') { c.json({error:true}, 400); }
  return save(value);
});
app.post('/capture', async c => {
  const raw = await c.req.json();
  let value = raw.label;
  function replace() { value = 123; }
  if (typeof value !== 'string') return null;
  replace();
  return save(value);
});
app.post('/unresolved', async c => {
  const raw = await c.req.json();
  const value = raw.label;
  if (typeof value !== 'string') return null;
  return handlers[Math.floor(Math.random())](value);
});
app.post('/unparsed-check', async c => {
  const raw = await c.req.json();
  return save(broken.parse(raw.label));
});
async function readInput(c) {
  try {
    const body = await c.req.json();
    return body && typeof body === 'object' ? body as Record<string, unknown> : {};
  } catch {
    return {};
  }
}
app.post('/helpers', async c => {
  try {
    const body = await readInput(c);
    const title = decode(body.title);
    save(title);
    return checkRecord({quantity: body.quantity as number});
  } catch (error) {
    return c.json({error:true}, 400);
  }
});
app.post('/helper-fallback', async c => {
  const body = await readInput(c);
  return save(mayReturnUnchecked(body.title));
});
app.post('/helper-cycle', async c => {
  const body = await readInput(c);
  return save(recursive(body.title));
});
app.post('/guard-without-return', async c => {
  const body = await readInput(c);
  voidGuard(body.title);
  return save(body.title);
});
app.post('/replaced-helper', async c => {
  const body = await readInput(c);
  return save(replaceable(body.title));
});
function overwrite(value) { value.label = 4; }
app.post('/alias-write', async c => {
  const body = await readInput(c);
  const alias = body.child as Record<string, unknown>;
  if (typeof alias.label !== 'string') return null;
  overwrite(body.child);
  return save(alias.label);
});
app.post('/projected-parser', async c => {
  const body = await readInput(c);
  return schema.safeParse({ label: body.label });
});
server.registerTool('typed', {inputSchema: schema}, (value) => {
  if ('string' !== typeof value) throw Error('invalid');
  return value;
});
server.registerTool('defaulted', {inputSchema: schema}, (value = 'local') => {
  if ('string' !== typeof value) throw Error('invalid');
  return value;
});
"""
        (self.root / "api.ts").write_text(self.source)
        self.run_cli("index-source", "--base-path", self.root, "--output", self.graph)

    def run_cli(self, *arguments):
        result = subprocess.run([sys.executable, str(CLI), *map(str, arguments)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def route(self, path):
        return json.loads(self.run_cli("query", "--graph", self.graph, "--trace", path, "--method", "POST", "--json"))

    def tool(self, name):
        graph = json.loads(self.graph.read_text())
        node, = [node for node in graph["nodes"] if node["type"] == "mcp_tool" and node["name"] == name]
        return json.loads(self.run_cli("query", "--graph", self.graph, "--entrypoint", node["id"], "--json"))

    def line_for(self, pattern):
        return next(index for index, line in enumerate(self.source.splitlines(), 1) if pattern in line)

    def test_checked_value_keeps_source_check_and_consumer_anchors(self):
        result = self.route("/checked")
        rows = result["metadata"]["value_flow"]
        check, = [row for row in rows if row["kind"] == "check"]
        consumer, = [row for row in rows if row["kind"] == "consumer"]
        self.assertEqual(consumer["origin"], "request_json")
        self.assertEqual(consumer["binding"], "parsed")
        self.assertEqual(consumer["property_path"], ["label"])
        self.assertEqual(consumer["operation"], "call_argument")
        self.assertEqual(check["site"]["line"], self.line_for("schema.parse(raw.label)"))
        self.assertEqual(consumer["validation"]["site"], check["site"])
        self.assertEqual(consumer["site"]["line"], self.line_for("save(parsed)"))
        self.assertEqual(consumer["site"]["file_path"], "api.ts")
        self.assertEqual(consumer["target"]["file_path"], "store.ts")
        self.assertEqual(consumer["target"]["name"], "save")
        self.assertLess(rows.index(check), rows.index(consumer))
        self.assertTrue(any(edge["type"] == "calls" and edge["source"] == consumer["callable"]
                            and edge["file_path"] == "api.ts" and edge["line"] == consumer["site"]["line"]
                            for edge in result["edges"]))
        tool_flow = self.tool("shared")["metadata"]["value_flow"]
        self.assertEqual({row["origin"] for row in tool_flow}, {"tool_parameter"})
        self.assertFalse(any(row["kind"] == "consumer" for row in tool_flow))

    def test_exiting_typeof_guard_and_tool_return(self):
        guard_events = self.route("/guard")["metadata"]["value_flow"]
        consumer, = [row for row in guard_events if row["kind"] == "consumer"]
        self.assertEqual(consumer["binding"], "value")
        self.assertEqual(consumer["validation"]["method"], "typeof")
        self.assertEqual(consumer["validation"]["checked_type"], "string")
        self.assertEqual(consumer["validation"]["rejected_branch"]["line"], self.line_for("400);"))
        tool_events = self.tool("typed")["metadata"]["value_flow"]
        tool_return, = [row for row in tool_events if row["kind"] == "consumer"]
        self.assertEqual(tool_return["origin"], "tool_parameter")
        self.assertEqual(tool_return["operation"], "return")
        self.assertFalse(self.tool("defaulted")["metadata"].get("value_flow"))

    def test_no_checked_consumer_after_source_boundaries(self):
        for path, reason in {
            "/unchecked-sibling": "unchecked_value",
            "/cast": "type_only_expression",
            "/reassigned": "mutation",
            "/shadowed": "unchecked_value",
            "/fallthrough": "unsupported_branch",
            "/capture": "captured_binding",
            "/unresolved": "unresolved_call",
            "/unparsed-check": "unresolved_call",
        }.items():
            with self.subTest(path=path):
                rows = self.route(path)["metadata"]["value_flow"]
                self.assertIn(reason, [event.get("reason") for event in rows if event["kind"] == "boundary"])
                self.assertFalse(any(row["kind"] == "consumer" for row in rows))

    def test_follows_helper_input_checks_and_returns_by_binding_and_call_site(self):
        rows = self.route("/helpers")["metadata"]["value_flow"]
        source, = [row for row in rows if row["kind"] == "source"]
        self.assertEqual(source["site"]["line"], self.line_for("const body = await c.req.json()"))
        self.assertEqual(source["via"][0]["target"]["name"], "readInput")
        save, = [row for row in rows if row.get("target", {}).get("name") == "save"]
        self.assertEqual(save["property_path"], ["title"])
        self.assertEqual(save["validation"]["site"]["file_path"], "rules.ts")
        self.assertEqual(save["validation"]["via"][0]["target"]["name"], "checkTitle")
        quantity, = [row for row in rows if row.get("target", {}).get("name") == "saveQuantity"]
        self.assertEqual(quantity["property_path"], ["quantity"])
        self.assertEqual([hop["target"]["name"] for hop in quantity["validation"]["via"]],
                         ["checkRecord", "checkQuantity"])
        self.assertTrue(any(row.get("predicate") == "Number.isInteger" for row in rows))
        self.assertTrue(any(row.get("reason") == "type_only_expression" and row["property_path"] == ["quantity"]
                            for row in rows))

    def test_helper_fallback_and_recursion_do_not_prove_caller_value(self):
        for path in ("/helper-fallback", "/helper-cycle", "/replaced-helper", "/alias-write", "/projected-parser"):
            with self.subTest(path=path):
                rows = self.route(path)["metadata"]["value_flow"]
                self.assertFalse(any(row.get("target", {}).get("name") == "save" for row in rows))
                if path == "/helper-cycle":
                    self.assertTrue(any(row.get("reason") == "helper_analysis_limit" for row in rows))
                if path == "/replaced-helper":
                    self.assertTrue(any(row.get("reason") == "mutable_helper_binding" for row in rows))
                if path == "/alias-write":
                    self.assertTrue(any(row.get("reason") == "callee_effects_unresolved" for row in rows))
                if path == "/projected-parser":
                    self.assertTrue(any(row.get("reason") == "unsupported_record_parse" for row in rows))

    def test_throwing_helper_proves_caller_binding_on_normal_return(self):
        rows = self.route("/guard-without-return")["metadata"]["value_flow"]
        save, = [row for row in rows if row.get("target", {}).get("name") == "save"]
        self.assertEqual(save["property_path"], ["title"])
        self.assertEqual(save["validation"]["method"], "typeof")
        self.assertEqual(save["validation"]["via"][0]["target"]["name"], "voidGuard")

    def test_shallow_trace_omits_checks_beyond_requested_helper_depth(self):
        result = json.loads(self.run_cli("query", "--graph", self.graph, "--trace", "/helpers",
                                         "--method", "POST", "--depth", 2, "--json"))
        rows = result["metadata"]["value_flow"]
        self.assertTrue(any(row["kind"] == "check" and row["site"]["file_path"] == "rules.ts" for row in rows))
        self.assertFalse(any(hop["target"]["name"] == "checkQuantity"
                             for row in rows for hop in row.get("via", [])))


if __name__ == "__main__":
    unittest.main()
