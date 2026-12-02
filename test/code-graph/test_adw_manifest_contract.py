"""Check that native graph generation validates ADW manifests before publication."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[2] / "code-graph"


class AdwManifestContractTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.contracts = self.root / ".agents" / "contracts"
        self.contracts.mkdir(parents=True)
        self.output = self.root / "graph.json"

    def write_manifest(self, name, payload):
        (self.contracts / f"{name}.manifest.json").write_text(json.dumps(payload), encoding="utf-8")

    def generate(self):
        return subprocess.run(
            [sys.executable, str(CLI), "generate", "--output", str(self.output)],
            cwd=self.root, capture_output=True, text=True,
        )

    def test_invalid_manifest_dependencies_preserve_output(self):
        self.write_manifest("runtime", [{"id": "setup"}])
        baseline = self.generate()
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        prior_snapshot = self.output.read_bytes()

        self.write_manifest("runtime", [{"id": "bad", "dependencies": 42}])
        rejected = self.generate()
        self.assertEqual(rejected.returncode, 1, rejected.stderr)
        self.assertIn(".agents/contracts/runtime.manifest.json", rejected.stderr)
        self.assertIn("tasks[0] (task 'bad').dependencies", rejected.stderr)
        self.assertNotIn("Traceback", rejected.stderr)
        self.assertEqual(self.output.read_bytes(), prior_snapshot)

    def test_invalid_nested_rows_have_field_diagnostics(self):
        cases = (
            ({"stages": [42]}, "stages[0] must be an object"),
            ({"phases": {}}, "phases must be an array"),
            ({"phases": [{"tasks": 42}]}, "phases[0].tasks must be an array"),
            ({"phases": [{"agentRole": [], "tasks": []}]}, "phases[0].agentRole"),
            ({"stages": [{"taskId": "bad", "role": []}]}, "stages[0] (task 'bad').role"),
            ({"stages": [{"taskId": []}]}, "stages[0].taskId"),
            ({"phases": [{"tasks": [{"taskId": "bad", "dependsOn": [42]}]}]},
             "phases[0].tasks[0] (task 'bad').dependsOn"),
        )
        for payload, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                self.write_manifest("runtime", payload)
                result = self.generate()
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("runtime.manifest.json", result.stderr)
                self.assertIn(diagnostic, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(self.output.exists())

    def test_list_phase_and_stage_manifests_index_supported_aliases(self):
        self.write_manifest("list", [
            {"id": "setup", "role": "list-role", "dependencies": None},
            {"id": "review", "dependencies": ["setup"]},
            {"id": None, "role": None},
        ])
        self.write_manifest("phased", {"phases": [{"agentRole": "phase-role", "tasks": [
            {"taskId": "setup"},
            {"taskId": "review", "agentRole": None, "role": "override", "dependsOn": ["setup"]},
        ]}]})
        self.write_manifest("staged", {"stages": [
            {"taskId": "setup", "agentRole": "stage-role"},
            {"taskId": "review", "dependsOn": [], "dependencies": ["setup"]},
        ]})

        result = self.generate()
        self.assertEqual(result.returncode, 0, result.stderr)
        snapshot = json.loads(self.output.read_bytes())
        tasks = {node["id"]: node.get("metadata", {}).get("role")
                 for node in snapshot["nodes"] if node["id"].startswith("adw:")}
        self.assertEqual(tasks, {
            "adw:list:setup": "list-role", "adw:list:review": None,
            "adw:phased:setup": "phase-role", "adw:phased:review": "override",
            "adw:staged:setup": "stage-role", "adw:staged:review": None,
        })
        dependencies = {(edge["source"], edge["target"]) for edge in snapshot["edges"]
                        if edge.get("context") == "declared_prerequisite"}
        self.assertEqual(dependencies, {(f"adw:{name}:review", f"adw:{name}:setup")
                                        for name in ("list", "phased", "staged")})

    def test_opt_in_declarations_preserve_roles_and_dependencies(self):
        self.write_manifest("runtime", [
            {"id": "inventory", "role": "scout"},
            {"id": "review", "role": "scout", "dependencies": ["inventory"]},
        ])
        role = self.root / ".codex" / "agents" / "scout.toml"
        role.parent.mkdir(parents=True)
        role.write_text('name = "scout"\ninstructions = "Read .agents/skills/runtime/worker.md."\n',
                        encoding="utf-8")
        worker = self.root / ".agents" / "skills" / "runtime" / "worker.md"
        worker.parent.mkdir(parents=True)
        worker.write_text("# Worker directions\n", encoding="utf-8")

        result = self.generate()
        self.assertEqual(result.returncode, 0, result.stderr)
        snapshot = json.loads(self.output.read_bytes())
        relations = {(edge["source"], edge["target"], edge["context"]) for edge in snapshot["edges"]}
        self.assertIn(("adw:runtime:review", "adw:runtime:inventory", "declared_prerequisite"), relations)
        self.assertIn(("adw:runtime:review", ".codex/agents/scout.toml", "assigned_role"), relations)
        self.assertIn((".codex/agents/scout.toml", ".agents/skills/runtime/worker.md", "worker_directions"), relations)
