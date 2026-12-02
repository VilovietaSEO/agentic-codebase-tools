"""CLI regressions for publishing a complete Code Graph analysis report set."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[2] / "code-graph"
CATALOG_ROUTER = "backend/features/catalog/router.py"


class AnalysisPublicationContractTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.graph = self.root / "graph.json"
        self.graph.write_text(json.dumps({
            "nodes": [
                {"id": CATALOG_ROUTER, "type": "router"},
                {"id": "workflow:sync", "type": "workflow", "metadata": {"workflow_chain": {
                    "description": "Synchronize the catalog", "backend_file": CATALOG_ROUTER,
                }}},
            ],
            "edges": [],
        }), encoding="utf-8")
        self.primary = self.root / "review.json"
        self.feature = self.root / "review_feature.json"
        self.workflow = self.root / "review_workflow.json"
        self.synthesis = self.root / "review_synthesis.txt"

    def analyze(self, *options):
        return subprocess.run(
            [sys.executable, str(CLI), "analyze", "--graph", str(self.graph),
             "--reconcile", "sync", *options],
            cwd=self.root, capture_output=True, text=True,
        )

    def test_blocked_companion_preserves_reports(self):
        self.primary.write_bytes(b'{"prior": "primary"}\n')
        self.feature.write_bytes(b'{"prior": "feature"}\n')
        self.synthesis.mkdir()
        before = set(self.root.iterdir())
        input_bytes = self.graph.read_bytes()

        result = self.analyze("--output", str(self.primary))

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("review_synthesis.txt", result.stderr)
        self.assertEqual(self.primary.read_bytes(), b'{"prior": "primary"}\n')
        self.assertEqual(self.feature.read_bytes(), b'{"prior": "feature"}\n')
        self.assertEqual(self.graph.read_bytes(), input_bytes)
        self.assertFalse(self.workflow.exists())
        self.assertEqual(set(self.root.iterdir()), before)

    def test_success_publishes_views_and_synthesis(self):
        result = self.analyze("--output", str(self.primary))

        self.assertEqual(result.returncode, 0, result.stderr)
        combined = json.loads(self.primary.read_text(encoding="utf-8"))
        self.assertEqual(combined["feature_view"]["feature"], "catalog")
        self.assertEqual(combined["workflow_view"]["workflow"], "sync")
        self.assertEqual(json.loads(self.feature.read_text(encoding="utf-8")), combined["feature_view"])
        self.assertEqual(json.loads(self.workflow.read_text(encoding="utf-8")), combined["workflow_view"])
        self.assertTrue(self.synthesis.read_text(encoding="utf-8"))
        self.assertEqual(set(self.root.iterdir()), {
            self.graph, self.primary, self.feature, self.workflow, self.synthesis,
        })

    def test_stdout_analysis_writes_no_reports(self):
        result = self.analyze()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip())
        self.assertEqual(set(self.root.iterdir()), {self.graph})

    def test_companion_cannot_replace_input_snapshot(self):
        self.graph = self.graph.replace(self.synthesis)
        before = self.graph.read_bytes()

        result = self.analyze("--output", str(self.primary))

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Reports must use a different path from the input graph.", result.stderr)
        self.assertEqual(self.graph.read_bytes(), before)
        self.assertEqual(set(self.root.iterdir()), {self.graph})
