"""Normalize Gortex JSON graph exports for the local snapshot reader."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from ..snapshot import graph_data, write_snapshot
from .typescript_relationships import add_typescript_relationships


def _required_string(record: dict, key: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"Expected a non-empty {key!r} on each Gortex record.")
    return value


def load_export(path: Path) -> dict:
    with path.open(encoding="utf-8") as source:
        export = json.load(source)
    if not isinstance(export, dict):
        raise ValueError("Expected a Gortex graph object.")
    nodes, edges = export.get("nodes"), export.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise ValueError("Expected Gortex JSON with nodes and edges arrays.")

    node_ids = set()
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError("Expected a Gortex node object.")
        node_id = _required_string(node, "id")
        if node_id in node_ids:
            raise ValueError(f"Duplicate node ID {node_id!r}.")
        node_ids.add(node_id)
        node["type"] = _required_string(node, "kind")

    missing_endpoints = set()
    for position, edge in enumerate(edges):
        if not isinstance(edge, dict):
            raise ValueError("Expected a Gortex edge object.")
        source_id = _required_string(edge, "from")
        target_id = _required_string(edge, "to")
        missing_endpoints.update(endpoint for endpoint in (source_id, target_id) if endpoint not in node_ids)
        edge["type"] = _required_string(edge, "kind")
        edge["source"] = edge.pop("from")
        edge["target"] = edge.pop("to")
        # The same endpoints can have multiple call sites and evidence records.
        edge["id"] = f"gortex-edge:{position}"

    metadata = {
        "producer": "gortex", "input_format": "json",
        "exported_node_count": len(nodes), "missing_endpoint_count": len(missing_endpoints),
    }
    # The graph dump can refer to unresolved, external, or module IDs it does
    # not include in its node array. Keep the relationship without assigning
    # a symbol kind or a source location to that endpoint.
    nodes.extend(
        {"id": endpoint, "type": "missing_endpoint", "metadata": {"missing_from_export": True}}
        for endpoint in sorted(missing_endpoints)
    )
    for key in ("view", "truncated", "total_nodes", "total_edges"):
        if key in export:
            metadata[key] = export[key]
    return {
        "schema_version": "3.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "metadata": metadata,
        "nodes": nodes,
        "edges": edges,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python3 code-graph import-gortex",
        description="Import a local Gortex JSON graph export.",
    )
    parser.add_argument("export", type=Path)
    parser.add_argument("--output", "-o", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, help="Resolve Node entry points, schemas, and subprocess relationships from indexed source")
    parser.add_argument("--repo-prefix", help="Repository prefix to enrich when the export includes multiple repositories")
    args = parser.parse_args(argv)
    if args.repo_prefix is not None and args.source_root is None:
        parser.error("--repo-prefix requires --source-root")
    try:
        if args.output.resolve() == args.export.resolve():
            raise ValueError("Choose an output path different from the Gortex source.")
        graph = graph_data(load_export(args.export))
        exported_edges = len(graph["edges"])
        if args.source_root is not None:
            graph["metadata"].update(add_typescript_relationships(graph, args.source_root, args.repo_prefix))
            graph = graph_data(graph)
        write_snapshot(args.output, graph, indent=None)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not import Gortex graph: {error}\n")
    metadata = graph["metadata"]
    print(f"Imported {metadata['exported_node_count']} source nodes and {exported_edges} edges to {args.output}")
    if args.source_root is not None:
        print(f"Added {metadata['source_node_entrypoint_count']} Node entry points, "
              f"{metadata['source_zod_relationship_count']} Zod relationships, and "
              f"{metadata['source_python_launch_count']} Python launches from source.")
        coverage = metadata["source_enrichment_coverage"]
        if coverage["parsed_files"] < coverage["indexed_files"]:
            print(f"Source enrichment parsed {coverage['parsed_files']} of {coverage['indexed_files']} indexed files "
                  f"({coverage['missing_files']} missing, {coverage['syntax_error_files']} with syntax errors, "
                  f"{coverage['outside_root_files']} outside the source root, {coverage['alias_files']} aliases).")
    if metadata["missing_endpoint_count"]:
        print(f"Marked {metadata['missing_endpoint_count']} endpoint IDs absent from the source node list.")
    return 0
