"""Analyze native features and workflows, then publish the evidence and report."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import Any, Dict

# Import query engine and modes
from .edge_index import EdgeIndex
from .feature_queries import (
    query_feature_index,
    query_trace_path,
    query_entity_card,
    query_collection_contract,
)
from .feature_boundaries import FeatureBoundaries
from .report import AnalysisReport
from .path_scope import graph_directories, resolve_directory


# =============================================================================
# SMART ORCHESTRATOR V2
# =============================================================================

class FeatureAnalysis:
    """Drill into native feature and workflow relationships."""

    def __init__(self, index: EdgeIndex, rings: list[int]):
        self.index = index
        self.rings = rings
        self.boundaries = FeatureBoundaries(index)

    def explore_feature(self, feature: str, max_drills: int) -> dict:
        path = resolve_directory(self.index.nodes.values(), feature)
        boundary = self.boundaries.expand_boundary(feature, path)
        index = query_feature_index(self.index, feature, self.boundaries.feature_files(path))
        queries = [{"type": "feature_index", "result": index.to_dict()}]
        membership = {}
        for ring, label, files in (
            (0, "Core", boundary.ring_0),
            (1, "Adjacent", boundary.ring_1),
            (2, "Infrastructure", boundary.ring_2),
        ):
            for item in files:
                membership.setdefault(item.file_path, (ring, label))

        for entry in sorted(index.entrypoints, key=lambda ep: {"GET": 0, "POST": 1}.get(ep["method"], 2)):
            if len(queries) - 1 >= max_drills:
                break
            trace = query_trace_path(self.index, entry["path"], entry["method"])
            if trace:
                queries.append({"type": "trace_path", "result": trace.to_dict()})

        files = [item["file"] for item in index.files]
        allowed = {path for path, (ring, _) in membership.items() if ring in self.rings}
        if allowed:
            files = [path for path in files if path in allowed]
        scores = {item["file"]: item["hotness_score"] for item in index.hot_spots}
        for path in sorted(files, key=lambda path: scores.get(path, 0), reverse=True):
            if len(queries) - 1 >= max_drills:
                break
            card = query_entity_card(self.index, path)
            if card:
                evidence = card.to_dict()
                if path in membership:
                    evidence["ring"], evidence["ring_label"] = membership[path]
                queries.append({"type": "entity_card", "result": evidence})

        for name in index.side_effects["collections_written"]:
            if len(queries) - 1 >= max_drills:
                break
            contract = query_collection_contract(self.index, name)
            queries.append({"type": "collection_contract", "result": contract.to_dict()})

        return {"feature": feature, "queries": queries, "boundary": boundary.to_dict()}

    def explore_workflow(self, workflow_type: str, max_drills: int) -> dict:
        boundary = self.boundaries.expand_workflow_boundary(workflow_type)
        queries = []
        membership = {}
        for ring, label, files in (
            (0, "Entry Point", boundary.ring_0),
            (1, "Orchestration", boundary.ring_1),
            (2, "Infrastructure", boundary.ring_2),
        ):
            for item in sorted(files, key=lambda item: item.file_path):
                membership.setdefault(item.file_path, (ring, label))

        for path, (ring, label) in membership.items():
            if len(queries) >= max_drills:
                break
            card = query_entity_card(self.index, path)
            if card:
                evidence = {**card.to_dict(), "ring": ring, "ring_label": label}
                queries.append({"type": "entity_card", "result": evidence})

        return {"workflow": workflow_type, "queries": queries, "boundary": boundary.to_dict()}

    def reconcile_views(self, identifier: str, max_drills: int) -> dict:
        candidates = (identifier, f"{identifier}-generation", f"{identifier}-workflow")
        workflow = next((candidate for candidate in candidates if self.boundaries.workflow_chain(candidate)), None)
        feature = self._feature_for(identifier, workflow)
        if feature is None and workflow is None:
            raise ValueError(f"No feature or workflow found for {identifier!r}.")
        feature_view = self.explore_feature(feature, max_drills) if feature else None
        workflow_view = self.explore_workflow(workflow, max_drills) if workflow else None
        return {
            "mode": "reconciled",
            "identifier": identifier,
            "feature_view": feature_view,
            "workflow_view": workflow_view,
            "reconciliation": self._merge_views(feature_view, workflow_view) if feature_view and workflow_view else None,
        }

    def _feature_for(self, identifier: str, workflow: str | None) -> str | None:
        directories = graph_directories(self.index.nodes.values())
        if workflow:
            declaration = self.boundaries.workflow_chain(workflow)
            if declaration and declaration.backend_file:
                if declaration.backend_file not in self.index.nodes:
                    return None
                path = PurePosixPath(declaration.backend_file).parent
                if str(path) not in directories:
                    return None
                return path.name if sum(PurePosixPath(item).name == path.name for item in directories) == 1 else str(path)
        try:
            resolve_directory(self.index.nodes.values(), identifier)
        except ValueError:
            return None
        return identifier

    def _merge_views(self, feature_result: Dict, workflow_result: Dict) -> Dict[str, Any]:
        """
        Merge feature and workflow views with cross-reference analysis.

        Returns:
            Reconciled data showing shared files, unique files, and cross-references
        """
        all_files = {}

        # Collect files from feature view
        if feature_result.get("boundary"):
            for ring_name in ["ring_0", "ring_1", "ring_2"]:
                for file_obj in feature_result["boundary"].get(ring_name, []):
                    file_path = file_obj["file_path"]
                    all_files[file_path] = {
                        "file_path": file_path,
                        "in_feature": True,
                        "in_workflow": False,
                        "feature_ring": ring_name.replace('ring_', ''),
                        "workflow_ring": None,
                        "file_type": file_obj["file_type"],
                    }

        # Collect files from workflow view
        if workflow_result.get("boundary"):
            for ring_name in ["ring_0", "ring_1", "ring_2"]:
                for file_obj in workflow_result["boundary"].get(ring_name, []):
                    file_path = file_obj["file_path"]
                    if file_path in all_files:
                        # CROSS-REFERENCE!
                        all_files[file_path]["in_workflow"] = True
                        all_files[file_path]["workflow_ring"] = ring_name.replace('ring_', '')
                    else:
                        all_files[file_path] = {
                            "file_path": file_path,
                            "in_feature": False,
                            "in_workflow": True,
                            "feature_ring": None,
                            "workflow_ring": ring_name.replace('ring_', ''),
                            "file_type": file_obj["file_type"],
                        }

        # Categorize
        shared_files = [f for f in all_files.values() if f["in_feature"] and f["in_workflow"]]
        feature_only = [f for f in all_files.values() if f["in_feature"] and not f["in_workflow"]]
        workflow_only = [f for f in all_files.values() if not f["in_feature"] and f["in_workflow"]]

        return {
            "total_files": len(all_files),
            "shared_files": shared_files,
            "feature_only_files": feature_only,
            "workflow_only_files": workflow_only,
            "summary": {
                "total": len(all_files),
                "shared": len(shared_files),
                "feature_only": len(feature_only),
                "workflow_only": len(workflow_only),
            }
        }


def publish_analysis(output: Path, graph: Path, results: dict, synthesis: str) -> Path:
    reports = {
        output.with_name(f"{output.stem}_{view}.json"): results[f"{view}_view"]
        for view in ("feature", "workflow") if results.get(f"{view}_view")
    }
    synthesis_path = output.with_name(f"{output.stem}_synthesis.txt")
    reports[synthesis_path] = synthesis
    reports[output] = results

    graph_path = graph.resolve()
    if any(destination.resolve() == graph_path for destination in reports):
        raise ValueError("Reports must use a different path from the input graph.")
    for destination in reports:
        if not destination.parent.is_dir():
            raise OSError(f"Report destination directory does not exist: {destination.parent}")
        if destination.exists() and not destination.is_file():
            raise OSError(f"Report destination is not a file: {destination}")

    with ExitStack() as cleanup:
        staged = {}
        for destination, report in reports.items():
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent, delete=False) as stream:
                temporary_path = Path(stream.name)
                cleanup.callback(temporary_path.unlink, missing_ok=True)
                if isinstance(report, str):
                    stream.write(report)
                else:
                    json.dump(report, stream, indent=2)
                    stream.write("\n")
                staged[destination] = temporary_path
        for destination, temporary_path in staged.items():
            temporary_path.replace(destination)
    return synthesis_path


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python3 code-graph analyze", description="Analyze a graph feature or workflow.",
    )
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--feature", help="Repository-relative directory to explore")
    modes.add_argument("--workflow", help="Workflow declared in the snapshot")
    modes.add_argument("--reconcile", help="Compare a feature and its workflow")
    parser.add_argument("--graph", type=Path, default=Path("code_graph_universal.json"))
    parser.add_argument("--output", type=Path, help="Write JSON results and a text report")
    parser.add_argument("--max-drills", type=int, default=99999, help="Maximum detailed queries per view")
    parser.add_argument("--rings", default="0,1,2,3,4,5,6", help="Comma-separated feature rings to drill")
    args = parser.parse_args(argv)
    try:
        rings = [int(ring) for ring in args.rings.split(",")]
    except ValueError:
        parser.error("--rings expects comma-separated integers")
    if args.max_drills < 0:
        parser.error("--max-drills must be non-negative")

    try:
        with args.graph.open(encoding="utf-8") as graph_file:
            querier = EdgeIndex(json.load(graph_file))
        orchestrator = FeatureAnalysis(querier, rings=rings)

        if args.feature:
            results = orchestrator.explore_feature(args.feature, args.max_drills)
        elif args.workflow:
            results = orchestrator.explore_workflow(args.workflow, args.max_drills)
        else:
            results = orchestrator.reconcile_views(args.reconcile, args.max_drills)
        synthesis = AnalysisReport(results).synthesize()
        if args.output:
            synthesis_path = publish_analysis(args.output, args.graph, results, synthesis)
            print(f"Saved analysis to {args.output} and {synthesis_path}")
        else:
            print(synthesis)
    except (OSError, SyntaxError, ValueError) as error:
        parser.exit(1, f"Could not analyze graph: {error}\n")

    return 0
