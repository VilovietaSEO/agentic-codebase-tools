"""Verify that feature ranking uses semantic relationship types."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[2] / "code-graph"
ROUTER = "backend/features/catalog/router.py"
WRITER = "backend/features/catalog/writer.py"
READER = "backend/features/catalog/reader.py"
COLLECTION = "collection:catalog"


class CanonicalRankContractTest(unittest.TestCase):
    def run_cli(self, *arguments):
        result = subprocess.run(
            [sys.executable, str(CLI), *map(str, arguments)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_legacy_and_normalized_writes_rank_equally(self):
        reference_nodes = [f"backend/shared/helper{index}.py" for index in range(3)]
        nodes = [
            {"id": ROUTER, "type": "router", "endpoints": [{"path": "/items"}]},
            {"id": WRITER, "type": "service"},
            {"id": READER, "type": "service"},
            {"id": COLLECTION, "type": "db_collection"},
            *({"id": helper, "type": "file"} for helper in reference_nodes),
        ]
        reference_edges = [
            {"source": ROUTER, "target": WRITER, "type": "calls"},
            *({"source": READER, "target": helper, "type": "calls"} for helper in reference_nodes),
        ]
        evidence = {
            "source": WRITER,
            "target": COLLECTION,
            "line": 17,
            "origin": "source_metadata",
            "confidence": "declared",
        }

        rankings = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for physical_type in ("db_write", "writes"):
                with self.subTest(physical_type=physical_type):
                    write_edge = {**evidence, "type": physical_type}
                    graph = root / f"{physical_type}.json"
                    graph.write_text(json.dumps({"nodes": nodes, "edges": [*reference_edges, write_edge]}),
                                     encoding="utf-8")
                    output = root / f"{physical_type}_analysis.json"
                    self.run_cli("analyze", "--graph", graph, "--feature", "catalog", "--output", output)
                    view = json.loads(output.read_text(encoding="utf-8"))
                    feature = next(query["result"] for query in view["queries"] if query["type"] == "feature_index")
                    rankings.append([(item["file"], item["hotness_score"]) for item in feature["hot_spots"]])

                    trace = next(query["result"] for query in view["queries"] if query["type"] == "trace_path")
                    effect = trace["call_chains"][0][-1]
                    self.assertEqual(effect["edge_type"], "db_write")
                    for key in ("line", "origin", "confidence"):
                        self.assertEqual(effect[key], evidence[key])

                    inspection = json.loads(self.run_cli("query", "--graph", graph, "--trace", "/items", "--json"))
                    self.assertIn(write_edge, inspection["edges"])

        self.assertEqual(rankings[0], rankings[1])
        self.assertEqual(rankings[0][0], (WRITER, 9.0))


if __name__ == "__main__":
    unittest.main()
