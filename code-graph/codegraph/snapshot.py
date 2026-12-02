"""Publish complete graph snapshots and read supported snapshot formats."""

import json
from collections.abc import Iterable
from pathlib import Path
from tempfile import NamedTemporaryFile


def graph_data(document: dict) -> dict:
    if not isinstance(document, dict):
        raise ValueError("Expected a graph object")
    graph = document.get("graph", document)
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), (list, dict)):
        raise ValueError("Expected graph nodes")
    if not isinstance(graph.get("edges"), list):
        raise ValueError("Expected a graph edge list")
    metadata = graph.get("metadata", document.get("metadata"))
    if metadata is not None and not isinstance(metadata, dict):
        raise ValueError("Expected an object for graph metadata")
    if metadata is not None and "nodes_by_layer" in metadata:
        counts = metadata["nodes_by_layer"]
        if not isinstance(counts, dict) or any(
            not isinstance(layer, str) or type(count) is not int or count < 0 for layer, count in counts.items()
        ):
            raise ValueError("Expected non-negative counts in graph metadata nodes_by_layer")
    if metadata is not None:
        _check_coverage(metadata)

    nodes = graph["nodes"]
    if isinstance(nodes, dict):
        normalized = None
        for node_id, node in nodes.items():
            _require_string(node_id, "node key")
            _check_node(node, f"node {node_id!r}")
            if "id" not in node:
                if normalized is None:
                    normalized = nodes.copy()
                normalized[node_id] = {**node, "id": node_id}
            elif node["id"] != node_id:
                raise ValueError(f"Node {node_id!r} has a conflicting ID")
        if normalized is not None:
            graph = {**graph, "nodes": normalized}
    else:
        node_ids = set()
        for position, node in enumerate(nodes, 1):
            location = f"node #{position}"
            _check_node(node, location)
            node_id = _require_string(node.get("id"), f"{location} ID")
            if node_id in node_ids:
                raise ValueError(f"Duplicate node ID {node_id!r}")
            node_ids.add(node_id)

    edge_ids = set()
    for position, edge in enumerate(graph["edges"], 1):
        if not isinstance(edge, dict):
            raise ValueError(f"Expected an object for edge #{position}")
        for key in ("source", "target", "type"):
            value = edge.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Expected a non-empty string for edge #{position} {key}")
        attributes = edge.get("attributes")
        if attributes is not None:
            if not isinstance(attributes, dict):
                raise ValueError(f"Expected an object for edge #{position} attributes")
            _check_optional_line(attributes, "function_line", f"edge #{position} attributes")
        if "id" in edge:
            edge_id = edge["id"]
            if not isinstance(edge_id, str) or not edge_id.strip():
                raise ValueError(f"Expected a non-empty string for edge #{position} ID")
            if edge_id in edge_ids:
                raise ValueError(f"Duplicate edge ID {edge_id!r}")
            edge_ids.add(edge_id)
    return graph


def _require_string(value: object, location: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected a non-empty string for {location}")
    return value


def _check_coverage(metadata: dict) -> None:
    if "runtime_trace" in metadata:
        location = "graph metadata.runtime_trace"
        runtime = _require_object(metadata["runtime_trace"], location)
        _check_counts(runtime, ("accepted_rows", "skipped_rows", "source_files"), location)
        if "checkout_revision" in runtime:
            _require_string(runtime["checkout_revision"], f"{location}.checkout_revision")
        if "skipped_rows_by_reason" in runtime:
            reason_location = f"{location}.skipped_rows_by_reason"
            reasons = _require_object(runtime["skipped_rows_by_reason"], reason_location)
            _check_counts(reasons, reasons.keys(), reason_location)

    if "source_index_coverage" in metadata:
        location = "graph metadata.source_index_coverage"
        source_index = _require_object(metadata["source_index_coverage"], location)
        for key in ("selection_mode", "checkout_revision"):
            if key in source_index:
                _require_string(source_index[key], f"{location}.{key}")
        if "languages" in source_index:
            languages_location = f"{location}.languages"
            languages = _require_object(source_index["languages"], languages_location)
            for language, counts in languages.items():
                _require_string(language, f"{languages_location} key")
                counts_location = f"{languages_location}.{language}"
                _check_counts(
                    _require_object(counts, counts_location),
                    ("selected_files", "parsed_files", "syntax_error_files", "skipped_files", "unresolved_sites"),
                    counts_location,
                )


def _require_object(value: object, location: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"Expected an object for {location}")
    return value


def _check_counts(record: dict, fields: Iterable[str], location: str) -> None:
    for key in fields:
        if key in record and (type(record[key]) is not int or record[key] < 0):
            raise ValueError(f"Expected a non-negative integer for {location}.{key}")


def _check_node(node: object, location: str) -> None:
    if not isinstance(node, dict):
        raise ValueError(f"Expected an object for {location}")
    for key in ("type", "file_path", "language", "repo_prefix"):
        value = node.get(key)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"Expected a string for {location} {key}")
    if "metadata" in node and not isinstance(node["metadata"], dict):
        raise ValueError(f"Expected an object for {location} metadata")
    for key in ("db_reads", "db_writes", "external_apis", "cache_reads", "cache_writes"):
        if key in node and (not isinstance(node[key], list) or any(not isinstance(item, str) for item in node[key])):
            raise ValueError(f"Expected a string list for {location} {key}")
    endpoints = node.get("endpoints", [])
    if not isinstance(endpoints, list) or any(not isinstance(item, dict) for item in endpoints):
        raise ValueError(f"Expected an object list for {location} endpoints")
    for position, endpoint in enumerate(endpoints, 1):
        _check_endpoint(endpoint, f"{location} endpoint #{position}")


def _check_endpoint(endpoint: dict, location: str) -> None:
    for key in ("method", "path"):
        if key in endpoint and not isinstance(endpoint[key], str):
            raise ValueError(f"Expected a string for {location} {key}")
    auth_required = endpoint.get("auth_required")
    if auth_required is not None and not isinstance(auth_required, bool):
        raise ValueError(f"Expected a Boolean or null for {location} auth_required")
    for key in ("line", "handler_line"):
        _check_optional_line(endpoint, key, location)


def _check_optional_line(record: dict, key: str, location: str) -> None:
    line = record.get(key)
    if line is not None and type(line) is not int:
        raise ValueError(f"Expected an integer or null for {location} {key}")


def write_snapshot(path: Path, graph: dict, *, indent: int | None) -> None:
    temporary_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temporary_path = Path(output.name)
            json.dump(graph, output, indent=indent)
            output.write("\n")
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
