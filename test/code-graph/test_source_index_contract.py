"""Exercise source admission and the portable graph through the CLI."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[2] / "code-graph"


class SourceIndexContractTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.workspace = Path(workspace.name)
        self.root = self.workspace / "checkout"
        self.root.mkdir()
        self.output = self.workspace / "graph.json"

    def _file(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def _index(self, *options, root=None, manifest=None, output=None):
        args = ["index-source", "--base-path", str(root or self.root), "--output", str(output or self.output)]
        if manifest is not None:
            args.extend(("--file-manifest", str(manifest)))
        return subprocess.run([sys.executable, str(CLI), *args, *options], capture_output=True, text=True)

    def _snapshot(self):
        return json.loads(self.output.read_text(encoding="utf-8"))

    def _manifest(self, names):
        path = self.workspace / "files.json"
        path.write_text(json.dumps(names), encoding="utf-8")
        return path

    @staticmethod
    def _file_ids(graph):
        return {node["id"] for node in graph["nodes"] if node["type"] == "file"}

    def _git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.root), *args], capture_output=True, text=True, check=True,
        ).stdout.strip()

    def test_custom_import_roots_resolve_local_calls_and_keep_collisions_unresolved(self):
        self._file("apps/worker/python/catalog/jobs.py", "def process(): pass\n")
        self._file("scripts/main.py", "from catalog.jobs import process\nprocess()\n")
        options = ("--python-root", "apps/worker/python")
        indexed = self._index(*options)
        self.assertEqual(indexed.returncode, 0, indexed.stderr)
        snapshot = self._snapshot()
        graph_nodes = {node["id"]: node for node in snapshot["nodes"]}
        call = next(edge for edge in snapshot["edges"] if edge["type"] == "calls")
        self.assertEqual(graph_nodes[call["target"]]["file_path"], "apps/worker/python/catalog/jobs.py")
        self._file("tools/tasks/python/catalog/jobs.py", "def process(): pass\n")
        ambiguous = self._index(*options, "--python-root", "tools/tasks/python")
        self.assertEqual(ambiguous.returncode, 0, ambiguous.stderr)
        snapshot = self._snapshot()
        graph_nodes = {node["id"]: node for node in snapshot["nodes"]}
        call = next(edge for edge in snapshot["edges"] if edge["type"] == "calls")
        self.assertEqual(graph_nodes[call["target"]]["type"], "missing_endpoint")
        self.assertEqual(call["line"], 2)
        self.assertTrue(any(edge["type"] == "imports"
                            and edge["attributes"].get("resolution_reason") == "ambiguous_import"
                            for edge in snapshot["edges"]))

    def test_cli_uses_normal_try_body_and_unwraps_standard_exit_calls(self):
        self._file("commands/worker.py", """import sys
def run(): pass
def report(): pass
if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:
        report()
""")
        self._file("jobs/job.py", """def execute(): pass
if __name__ == "__main__":
    raise SystemExit(execute())
""")
        result = self._index()
        self.assertEqual(result.returncode, 0, result.stderr)
        graph = self._snapshot()
        nodes = {node["id"]: node for node in graph["nodes"]}
        dispatches = {(nodes[edge["source"]]["file_path"], nodes[edge["target"]]["name"], edge["line"])
                      for edge in graph["edges"] if edge["type"] == "dispatches_to"}
        self.assertEqual(dispatches, {("commands/worker.py", "run", 6), ("jobs/job.py", "execute", 3)})

    def test_copied_tree_builds_deterministic_snapshot_and_prunes_dependencies(self):
        self._file("a.py", "pass\n")
        self._file("lib/b.js", "const b = 1;\n")
        self._file("types.d.ts", "export type Sample = string;\n")
        self._file("node_modules/pkg/index.js", "module.exports = true;\n")
        self._file(".venv/site.py", "pass\n")
        self._file("renamed-env/pyvenv.cfg", "version = 3.10.0\n")
        self._file("renamed-env/python.py", "pass\n")
        self._file("docs.md", "example")
        first = self._index()
        self.assertEqual(first.returncode, 0, first.stderr)
        first_graph = self._snapshot()
        self.assertEqual(self._file_ids(first_graph), {"a.py", "lib/b.js", "types.d.ts"})
        coverage = first_graph["metadata"]["source_index_coverage"]
        self.assertEqual(coverage["selection_mode"], "walk")
        self.assertEqual(coverage["checkout_revision"], "unverified")
        self.assertEqual({key: counts["selected_files"] for key, counts in coverage["languages"].items()},
                         {"javascript": 1, "python": 1, "typescript": 1})
        result = self._index()
        self.assertEqual(result.returncode, 0, result.stderr)
        second_graph = self._snapshot()
        self.assertIn("generated_at", first_graph)
        self.assertIn("generated_at", second_graph)
        del first_graph["generated_at"]
        del second_graph["generated_at"]
        self.assertEqual(first_graph, second_graph)

    def test_explicit_manifest_controls_scope_and_must_name_regular_files(self):
        self._file("included.py", "pass\n")
        self._file("excluded.py", "pass\n")
        self._file("docs.md", "example")
        manifest = self._manifest(["./included.py", "docs.md", "included.py"])
        result = self._index(manifest=manifest)
        self.assertEqual(result.returncode, 0, result.stderr)
        graph = self._snapshot()
        self.assertEqual(self._file_ids(graph), {"included.py"})
        coverage = graph["metadata"]["source_index_coverage"]
        self.assertEqual(coverage["selection_mode"], "manifest")
        self.assertEqual(coverage["languages"]["python"]["selected_files"], 1)

        published = self.output.read_bytes()
        for invalid in ([1], ["missing.py"], ["../files.json"], [str(self.root / "included.py")], [".."]):
            with self.subTest(paths=invalid):
                result = self._index(manifest=self._manifest(invalid))
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(self.output.read_bytes(), published)

    def test_checkout_uses_git_ignore_and_scopes_selection_to_requested_subtree(self):
        self._git("init", "-q")
        self._file(".gitignore", "ignored.py\n")
        self._file("sibling.py", "pass\n")
        self._file("scope/tracked.py", "pass\n")
        self._file("scope/ignored.py", "pass\n")
        self._git("add", ".")
        self._git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.com",
                  "-c", "commit.gpgSign=false", "commit", "-qm", "Initial")
        subdirectory = self.root / "scope"
        result = self._index(root=subdirectory)
        self.assertEqual(result.returncode, 0, result.stderr)
        clean = self._snapshot()
        self.assertEqual(self._file_ids(clean), {"tracked.py"})
        coverage = clean["metadata"]["source_index_coverage"]
        self.assertEqual(coverage["selection_mode"], "git")
        self.assertEqual(coverage["checkout_revision"], self._git("rev-parse", "HEAD"))

        result = self._index(root=subdirectory, manifest=self._manifest(["ignored.py"]))
        self.assertEqual(result.returncode, 0, result.stderr)
        selected = self._snapshot()
        self.assertEqual(self._file_ids(selected), {"ignored.py"})
        self.assertEqual(selected["metadata"]["source_index_coverage"]["checkout_revision"], "unverified")

        self._file("scope/untracked.py", "pass\n")
        result = self._index(root=subdirectory)
        self.assertEqual(result.returncode, 0, result.stderr)
        dirty = self._snapshot()
        self.assertEqual(self._file_ids(dirty), {"tracked.py", "untracked.py"})
        self.assertEqual(dirty["metadata"]["source_index_coverage"]["checkout_revision"], "unverified")

    def test_does_not_follow_directory_links_or_read_source_links_outside_root(self):
        self._file("nested/local.py", "pass\n")
        external = self.workspace / "outside.py"
        external.write_text("pass\n", encoding="utf-8")
        (self.root / "outside.py").symlink_to(external)
        (self.root / "alias").symlink_to(self.root / "nested", target_is_directory=True)
        result = self._index()
        self.assertEqual(result.returncode, 0, result.stderr)
        graph = self._snapshot()
        self.assertEqual(self._file_ids(graph), {"nested/local.py"})
        coverage = graph["metadata"]["source_index_coverage"]["languages"]["python"]
        self.assertEqual(coverage["selected_files"], 2)
        self.assertGreaterEqual(coverage["skipped_files"], 1)
        for path in ["outside.py", "alias/local.py"]:
            with self.subTest(path=path):
                rejected = self._index(manifest=self._manifest([path]))
                self.assertEqual(rejected.returncode, 1, rejected.stderr)

    def test_git_revision_check_leaves_configured_filters_unexecuted(self):
        self._git("init", "-q")
        self._file(".gitattributes", "*.py filter=fixture\n")
        source = self._file("module.py", "count = 10\n")
        self._git("add", ".")
        self._git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.com",
                  "-c", "commit.gpgSign=false", "commit", "-qm", "Initial")
        self._git("config", "filter.fixture.clean", "touch unexpected-filter-marker; cat")
        source.write_text("count = 200\n", encoding="utf-8")

        result = self._index()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "unexpected-filter-marker").exists())
        self.assertEqual(self._snapshot()["metadata"]["source_index_coverage"]["checkout_revision"], "unverified")

    def test_git_attribute_scan_handles_long_path_lists(self):
        self._git("init")
        self._git("config", "filter.example.clean", "false")
        self._file("worker.py", "pass\n")
        for index in range(200):
            self._file(f"docs/entry-{index:03d}-{'a' * 32}.txt", "")
        self._git("add", ".")
        self._git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "Fixture")
        result = subprocess.run([
            sys.executable, str(CLI), "index-source", "--base-path", str(self.root),
            "--output", str(self.output),
        ], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._snapshot()["metadata"]["source_index_coverage"]["checkout_revision"],
                         self._git("rev-parse", "HEAD"))

    def test_output_alias_protection_and_empty_selection_leave_prior_bytes(self):
        source = self._file("keep.py", "pass\n")
        document = self._file("preserve.md", "An explicit manifest input.\n")
        manifest = self._manifest(["keep.py", "preserve.md"])
        alias = self.workspace / "alias"
        alias.hardlink_to(source)
        manifest_alias = self.workspace / "manifest-link"
        manifest_alias.symlink_to(manifest)
        for destination in [source, manifest, alias, manifest_alias, document]:
            with self.subTest(destination=destination):
                original = destination.read_bytes()
                result = self._index(manifest=manifest, output=destination)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("--output must differ", result.stderr)
                self.assertEqual(destination.read_bytes(), original)

        self.output.write_text("already published", encoding="utf-8")
        result = self._index(manifest=self._manifest([]))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("No supported source", result.stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "already published")

    def test_node_package_commands_preserve_declarations_and_unresolved_bins(self):
        self._file("pkg/package.json", '''{
  "name": "@scope/project",
  "deprecated": {"bin": "nested.json"},
  "bin": {
    "run-job": "./runner.js",
    "missing": "./built.js",
    "external": "../beyond.js"
  }
}
''')
        self._file("pkg/runner.js", "function run() {}\nrun();\n")
        self._file("beyond.js", "function other() {}\n")
        self._file("solo/package.json", '{"name": "@scope/sole", "bin": "entry.js"}\n')
        self._file("solo/entry.js", "function main() {}\nmain();\n")
        self._file("broken/package.json", '{"bin":\n')

        result = self._index()

        self.assertEqual(result.returncode, 0, result.stderr)
        graph = self._snapshot()
        by_id = {node["id"]: node for node in graph["nodes"]}
        commands = {node["name"]: node for node in graph["nodes"] if node["type"] == "cli_command"}
        self.assertEqual(set(commands), {"run-job", "missing", "external", "sole"})
        self.assertEqual(commands["run-job"]["start_line"], 5)
        self.assertEqual(commands["run-job"]["start_column"], 5)
        for name, expected in (("run-job", "pkg/runner.js"), ("sole", "solo/entry.js"),
                               ("missing", None), ("external", None)):
            node = commands[name]
            registration, = [edge for edge in graph["edges"] if edge["target"] == node["id"]]
            self.assertEqual((registration["type"], registration["source"]), ("registers", node["file_path"]))
            dispatch, = [edge for edge in graph["edges"] if edge["source"] == node["id"]]
            self.assertEqual(dispatch["type"], "dispatches_to")
            if expected:
                self.assertEqual(dispatch["target"], expected)
            else:
                self.assertEqual(by_id[dispatch["target"]]["type"], "missing_endpoint")
        coverage = graph["metadata"]["source_index_coverage"]["languages"]["json"]
        self.assertEqual((coverage["parsed_files"], coverage["syntax_error_files"], coverage["unresolved_sites"]),
                         (2, 1, 2))

    def test_node_local_imports_cross_file_handler_and_same_name_decoy(self):
        self._file("lib/catalog.ts", '''import { writeFile } from 'node:fs/promises';
export function record() { return writeFile('entries.json', 'saved'); }
export type Job = { id: string };
''')
        self._file("lib/api.ts", '''export { record as writeEntry } from './catalog.js';
export { serve } from './handler.js';
''')
        self._file("lib/handler.ts", '''import * as catalog from './catalog.js';
import type { Job } from './catalog.js';
export function serve() { catalog.record(); catalog.record(); }
export function decoy() { const record = () => false; return record(); }
export function dynamic(callback: () => Job) { return callback(); }
''')
        self._file("app.ts", '''import { Hono } from 'hono';
import { schedule } from 'node-cron';
import { serve, writeEntry } from './lib/api.js';
const router = new Hono();
router.post('/save', serve);
schedule('0 2 * * *', writeEntry);
''')
        self._file("legacy.cjs", "var worker = require('./worker.cjs');\nworker.run();\n")
        self._file("worker.cjs", "function run() {}\nexports.run = run;\nclass Worker { start() {} }\n")

        result = self._index()

        self.assertEqual(result.returncode, 0, result.stderr)
        graph = self._snapshot()
        nodes = {node["id"]: node for node in graph["nodes"]}

        def symbol(file, name, kind="function"):
            node, = [node for node in nodes.values() if node.get("file_path") == file
                     and node.get("name") == name and node["type"] == kind]
            return node["id"]

        def targets(source, kind):
            return [edge for edge in graph["edges"] if edge["source"] == source and edge["type"] == kind]

        handler = symbol("lib/handler.ts", "serve")
        record = symbol("lib/catalog.ts", "record")
        route = symbol("app.ts", "POST /save", "http_route")
        dispatch, = targets(route, "dispatches_to")
        self.assertEqual(dispatch["target"], handler)
        record_calls = [edge for edge in targets(handler, "calls") if edge["target"] == record]
        self.assertEqual(len(record_calls), 2)
        self.assertEqual({edge["line"] for edge in record_calls}, {3})
        self.assertEqual(len({edge["column"] for edge in record_calls}), 2)
        self.assertEqual(len({edge["id"] for edge in record_calls}), 2)
        self.assertTrue(all(edge["end_column"] > edge["column"] for edge in record_calls))
        decoy = symbol("lib/handler.ts", "decoy")
        self.assertTrue(targets(decoy, "calls"))
        self.assertNotIn(record, {edge["target"] for edge in targets(decoy, "calls")})
        dynamic = symbol("lib/handler.ts", "dynamic")
        edge, = targets(dynamic, "calls")
        self.assertEqual(nodes[edge["target"]]["type"], "missing_endpoint")
        self.assertIn("lib/catalog.ts", {edge["target"] for edge in targets("lib/handler.ts", "imports_type")})
        cron, = [node for node in nodes.values() if node["type"] == "scheduled_job"]
        self.assertEqual([edge["target"] for edge in targets(cron["id"], "dispatches_to")], [record])
        self.assertIn("worker.cjs", {edge["target"] for edge in targets("legacy.cjs", "imports")})
        self.assertIn(symbol("worker.cjs", "run"), {edge["target"] for edge in targets("legacy.cjs", "calls")})
        write = targets(record, "writes")
        self.assertEqual(len(write), 1)
        self.assertEqual(nodes[write[0]["target"]]["type"], "file_resource")
        self.assertEqual(write[0]["line"], 2)
        qualified = subprocess.run(
            [sys.executable, str(CLI), "query", "--graph", str(self.output), "--symbol", "Worker.start", "--json"],
            capture_output=True, text=True,
        )
        self.assertEqual(qualified.returncode, 0, qualified.stderr)
        self.assertEqual([node["id"] for node in json.loads(qualified.stdout)["nodes"]],
                         [symbol("worker.cjs", "start", "method")])

    def test_python_layout_local_alias_effect_and_node_subprocess_to_cli(self):
        self._file("src/shop/__init__.py", "")
        self._file("src/shop/writer.py", '''from pathlib import Path
def save():
    Path('orders.json').write_text('saved')
''')
        self._file("src/shop/worker.py", '''from fastapi import FastAPI as Framework
from .writer import save as persist

service = Framework()

@service.post('/save')
def submit():
    return persist()

def run_job():
    return persist()

def shadowed(persist):
    return persist()

if __name__ == '__main__':
    run_job()
''')
        self._file("invalid.py", "def broken(\n")
        self._file("index.ts", '''import { execFile } from 'node:child_process';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { writeFile } from 'node:fs/promises';
const worker = join(dirname(fileURLToPath(import.meta.url)), 'src', 'shop', 'worker.py');
execFile('python3', [worker]);
writeFile('orders.json', 'queued');
''')

        result = self._index()

        self.assertEqual(result.returncode, 0, result.stderr)
        graph = self._snapshot()
        by_id = {node["id"]: node for node in graph["nodes"]}
        named = {(node.get("file_path"), node.get("name")): node["id"] for node in by_id.values()}
        worker = "src/shop/worker.py"
        save = named[("src/shop/writer.py", "save")]

        def targets(source, kind):
            return [edge["target"] for edge in graph["edges"] if edge["source"] == source and edge["type"] == kind]

        self.assertEqual(targets("index.ts", "spawns"), [worker])
        self.assertIn("src/shop/writer.py", targets(worker, "imports"))
        cli, = [node["id"] for node in by_id.values() if node["type"] == "cli_command"]
        route, = [node["id"] for node in by_id.values() if node["type"] == "http_route"]
        self.assertEqual(by_id[route]["metadata"]["declared_path"], "/save")
        self.assertIn(cli, targets(worker, "registers"))
        self.assertEqual(targets(cli, "dispatches_to"), [named[(worker, "run_job")]])
        self.assertEqual(targets(route, "dispatches_to"), [named[(worker, "submit")]])
        self.assertEqual(targets(named[(worker, "submit")], "calls"), [save])
        self.assertEqual(targets(named[(worker, "run_job")], "calls"), [save])
        unknown, = targets(named[(worker, "shadowed")], "calls")
        self.assertEqual(by_id[unknown]["type"], "missing_endpoint")
        resource, = targets(save, "writes")
        self.assertEqual(by_id[resource]["type"], "file_resource")
        self.assertEqual(targets("index.ts", "writes"), [resource])
        coverage = graph["metadata"]["source_index_coverage"]["languages"]["python"]
        self.assertEqual((coverage["selected_files"], coverage["parsed_files"], coverage["syntax_error_files"]), (4, 3, 1))
        qualified = subprocess.run(
            [sys.executable, str(CLI), "query", "--graph", str(self.output), "--symbol", "shop.writer.save", "--json"],
            capture_output=True, text=True,
        )
        self.assertEqual(qualified.returncode, 0, qualified.stderr)
        self.assertEqual([node["id"] for node in json.loads(qualified.stdout)["nodes"]], [save])

        result = self._index(manifest=self._manifest(["index.ts"]))
        self.assertEqual(result.returncode, 0, result.stderr)
        limited = self._snapshot()
        self.assertNotIn(worker, self._file_ids(limited))
        self.assertFalse(any(edge["type"] == "spawns" and edge["target"] == worker for edge in limited["edges"]))


if __name__ == "__main__":
    unittest.main()
