"""Trace declared entrypoints through callable relationships in a saved graph."""

import json
from collections import deque
from collections.abc import Iterator

DEFAULT_TRACE_DEPTH = 6
DEFAULT_TRACE_LIMIT = 200
MAX_TRACE_DEPTH = 24
MAX_TRACE_EDGES = 2_000
MAX_TRACE_BYTES = 1024 * 1024
MAX_FRONTIER_EXAMPLES = 25

ENTRYPOINT_TYPES = frozenset({"http_route", "mcp_tool", "cli_command", "scheduled_job"})
CALLABLE_TYPES = frozenset({"function", "method", "constructor"})
EXECUTION_EDGES = frozenset({"dispatches_to", "uses_middleware", "calls", "spawns"})
EFFECT_EDGES = frozenset({"reads", "writes", "db_read", "db_write", "api_call", "invokes_tool"})
TERMINAL_EDGES = EFFECT_EDGES | {"calls_contract", "declares_schema", "validates_with"}
SOURCE_ANCHOR_KEYS = ("file_path", "line", "column", "end_line", "end_column", "column_unit")


class TraversalFrontier:
    def __init__(self, depth: int, limit: int | None = None, stops: list[dict] | None = None):
        self.max_depth = depth
        self.edge_limit = limit
        self.depth_limit_reached = False
        self.edge_limit_reached = False
        self.unresolved_count = 0
        self.contract_count = 0
        self.frontier = []
        self.stops = stops

    def record(self, reason: str, edge: dict, source: dict, count: int = 1) -> None:
        if reason == "depth_limit":
            self.depth_limit_reached = True
        elif reason == "edge_limit":
            self.edge_limit_reached = True
        elif reason == "contract":
            self.contract_count += count
        else:
            self.unresolved_count += count

        if self.stops is not None or len(self.frontier) < MAX_FRONTIER_EXAMPLES:
            example = {"reason": reason, "source": edge["source"], "target": edge["target"], "edge_type": edge["type"]}
            example.update({key: edge[key] for key in SOURCE_ANCHOR_KEYS if key in edge})
            if "file_path" not in example and source.get("file_path"):
                example["file_path"] = source["file_path"]
        if len(self.frontier) < MAX_FRONTIER_EXAMPLES:
            self.frontier.append(example)
        if self.stops is not None:
            observed = {**example, "occurrences": count}
            if edge.get("origin"):
                observed["origin"] = edge["origin"]
            if not observed.get("line") and type(source.get("start_line")) is int:
                observed["line"] = source["start_line"]
                if source.get("start_column") is not None:
                    observed["column"] = source["start_column"]
                observed["site_basis"] = "source_declaration"
            elif observed.get("line"):
                observed["site_basis"] = "relationship_record"
            self.stops.append(observed)

    def metadata(self) -> dict:
        return {
            "max_depth": self.max_depth,
            "edge_limit": self.edge_limit,
            "depth_limit_reached": self.depth_limit_reached,
            "edge_limit_reached": self.edge_limit_reached,
            "unresolved_count": self.unresolved_count,
            "contract_count": self.contract_count,
            "frontier": self.frontier,
        }


def route_entrypoints(query) -> Iterator[tuple[dict, dict]]:
    """Yield exact declared paths from route nodes without guessing mount paths."""
    for node_id in query._nodes_by_type.get("http_route", ()):
        node = query._nodes_by_id[node_id]
        metadata = node.get("metadata") or {}
        path, method = metadata.get("declared_path"), metadata.get("method")
        if not isinstance(path, str) or not isinstance(method, str) or not method:
            continue
        yield node, {"path": path, "method": method, "entrypoint_id": node_id,
                     "path_scope": metadata.get("path_scope"), "auth_required": metadata.get("auth_required")}


def _outgoing(query, source: dict, run_module_calls: bool) -> Iterator[dict]:
    for edge in query._edges_by_source.get(source["id"], ()):
        edge_type = edge["type"]
        if edge_type == "registers" and source.get("type") == "file":
            if query._nodes_by_id.get(edge["target"], {}).get("type") == "cli_command":
                yield edge
        elif edge_type in TERMINAL_EDGES:
            yield edge
        elif edge_type in EXECUTION_EDGES and (source.get("type") != "file" or run_module_calls):
            yield edge
    if source.get("type") in CALLABLE_TYPES:
        for edge in query._edges_by_source.get(source.get("file_path"), ()):
            attributes = edge.get("attributes") or {}
            evidence = attributes.get("evidence")
            if (edge["type"] in EFFECT_EDGES and attributes.get("evidence_scope") == "file"
                    and (attributes.get("evidence_kind") == "runtime_observed"
                         or isinstance(evidence, list) and "observed" in evidence)):
                yield edge


def _record_missing_callbacks(query, source: dict, frontier: TraversalFrontier) -> None:
    metadata = source.get("metadata") or {}
    expected, resolved = metadata.get("callback_count"), metadata.get("resolved_callback_count")
    if type(expected) is not int or type(resolved) is not int or not 0 <= resolved < expected:
        return
    explicit = sum(
        query._referenced_node(edge["target"]).get("type") == "missing_endpoint"
        for edge in query._edges_by_source.get(source["id"], ())
        if edge["type"] in {"dispatches_to", "uses_middleware"}
    )
    implicit = expected - resolved - explicit
    if implicit <= 0:
        return
    site = {"source": source["id"], "target": None, "type": "dispatches_to"}
    for key in ("line", "column"):
        if f"start_{key}" in source:
            site[key] = source[f"start_{key}"]
    frontier.record("callback_unresolved", site, source, count=implicit)


def _effect_scope(source: dict, attributes: dict) -> str:
    scope = attributes.get("evidence_scope")
    if isinstance(scope, str) and scope:
        return scope
    return "function" if source.get("type") in CALLABLE_TYPES else "file"


def _add_effect(effects: dict, edge: dict, source: dict, attributes: dict) -> None:
    scope = _effect_scope(source, attributes)
    row = {"source": edge["source"], "target": edge["target"], "type": edge["type"], "evidence_scope": scope}
    row.update({key: edge[key] for key in ("id", "origin", *SOURCE_ANCHOR_KEYS) if key in edge})
    if "file_path" not in row and source.get("file_path"):
        row["file_path"] = source["file_path"]
    kind = attributes.get("evidence_kind")
    if isinstance(kind, str):
        row["evidence_kind"] = kind
    evidence = attributes.get("evidence")
    if isinstance(evidence, list):
        row["evidence"] = evidence

    runtime_only = kind == "runtime_observed" or evidence == ["observed"]
    if runtime_only or isinstance(evidence, list) and "observed" in evidence:
        effects["observed"].append(row)
    if not runtime_only:
        field = "possible" if source.get("type") in CALLABLE_TYPES and scope != "file" else "file_context"
        effects[field].append(row)


def _stop_reason(edge: dict, target: dict) -> str | None:
    attributes = edge.get("attributes") or {}
    reason = attributes.get("resolution_reason")
    if target.get("type") == "missing_endpoint":
        if not reason:
            target_metadata = target.get("metadata") or {}
            reason = target_metadata.get("reason")
            if not reason and target_metadata.get("missing_from_export") is True:
                reason = "target_not_exported"
        return reason if isinstance(reason, str) and reason else "missing_endpoint"
    if edge["type"] == "calls_contract" or (
        edge["type"] in EXECUTION_EDGES and target.get("type") in {"interface", "signature"}
    ):
        return "contract"
    if edge["type"] == "calls":
        if attributes.get("evidence_kind") == "static_inferred" or edge.get("origin") in (
            "ast_inferred", "heuristic", "speculative", "text_matched",
        ):
            return "inferred_target"
    if edge["type"] == "spawns" and target.get("type") != "file":
        return "non_local_subprocess"
    return None


def _fits_byte_budget(result: dict) -> bool:
    # Default JSON escaping makes every encoded chunk ASCII, as in the CLI writer.
    remaining = MAX_TRACE_BYTES - 1
    for chunk in json.JSONEncoder(indent=2).iterencode(result):
        remaining -= len(chunk)
        if remaining < 0:
            return False
    return True


def _trace_node(node: dict) -> dict:
    """Present value rows once, under the trace's reached-entrypoint scope."""
    metadata = node.get("metadata") or {}
    if "value_flow" not in metadata:
        return node
    return {**node, "metadata": {key: value for key, value in metadata.items() if key != "value_flow"}}


def _value_within_depth(row: dict, remaining: int) -> bool:
    validation = row.get("validation")
    records = (row, validation) if isinstance(validation, dict) else (row,)
    return all(not isinstance(record.get("via"), list) or len(record["via"]) <= remaining for record in records)


def make_trace_response(query, nodes: list[dict], edges: list[dict], metadata: dict) -> dict:
    result = query._make_response(nodes, edges, "trace", metadata)
    if _fits_byte_budget(result):
        return result
    failure = query._make_response([], [], "trace", {
        "error": "Trace exceeds the 1 MiB output limit. Narrow it with --depth or --limit.",
    })
    if not _fits_byte_budget(failure):
        failure["metadata"].pop("snapshot_coverage", None)
    return failure


def trace_entrypoint(query, entrypoint_id: str, depth: int, limit: int, *, stops: list[dict] | None = None) -> dict:
    scope = {"entrypoint_id": entrypoint_id}
    entrypoint = query._nodes_by_id.get(entrypoint_id)
    if not entrypoint or entrypoint.get("type") not in ENTRYPOINT_TYPES:
        return make_trace_response(query, [], [], {
            **scope, "error": f"Entrypoint not found: {entrypoint_id}", "stop_reason": "entrypoint_not_indexed",
        })

    metadata = entrypoint.get("metadata") or {}
    if entrypoint.get("type") == "http_route":
        path, method = metadata.get("declared_path"), metadata.get("method")
        scope["path_scope"] = metadata.get("path_scope")
        if isinstance(path, str) and isinstance(method, str):
            scope["endpoint"] = f"{method} {path}"

    frontier = TraversalFrontier(min(max(depth, 0), MAX_TRACE_DEPTH), min(max(limit, 1), MAX_TRACE_EDGES), stops)
    if stops is not None:
        outgoing = query._edges_by_source.get(entrypoint_id, ())
        if not any(edge["type"] == "dispatches_to" for edge in outgoing):
            info = entrypoint.get("metadata") or {}
            expected, resolved = info.get("callback_count"), info.get("resolved_callback_count")
            if not (type(expected) is int and type(resolved) is int and 0 <= resolved < expected):
                site = {"source": entrypoint_id, "target": None, "type": "dispatches_to"}
                site.update({key: entrypoint[f"start_{key}"] for key in ("line", "column")
                             if f"start_{key}" in entrypoint})
                frontier.record("dispatch_not_indexed", site, entrypoint)
    nodes = {entrypoint_id: entrypoint}
    found_edges = []
    seen_edges = set()
    effects = {"possible": [], "observed": [], "file_context": []}
    callable_nodes = []

    for edge in query._edges_by_target.get(entrypoint_id, ()):
        if edge["type"] != "registers":
            continue
        registrar = query._referenced_node(edge["source"])
        if len(found_edges) == frontier.edge_limit:
            frontier.record("edge_limit", edge, registrar)
            break
        nodes[edge["source"]] = registrar
        found_edges.append(edge)
        seen_edges.add(id(edge))
        if registrar.get("type") == "missing_endpoint":
            frontier.record("missing_registrar", edge, registrar)

    queue = deque([(entrypoint, 0, False)])
    enqueued = {(entrypoint_id, False)}
    while queue and not frontier.edge_limit_reached:
        source, hops, run_module_calls = queue.popleft()
        if source.get("type") in CALLABLE_TYPES:
            callable_nodes.append((source, hops))
        if source.get("type") in ENTRYPOINT_TYPES:
            _record_missing_callbacks(query, source, frontier)

        for edge in _outgoing(query, source, run_module_calls):
            record_id = id(edge)
            if record_id in seen_edges:
                continue
            if hops == frontier.max_depth:
                frontier.record("depth_limit", edge, source)
                break
            if len(found_edges) == frontier.edge_limit:
                frontier.record("edge_limit", edge, source)
                break

            target = query._referenced_node(edge["target"])
            owner = query._referenced_node(edge["source"])
            nodes.setdefault(owner["id"], owner)
            found_edges.append(edge)
            seen_edges.add(record_id)
            nodes.setdefault(edge["target"], target)

            edge_type = edge["type"]
            attributes = edge.get("attributes") or {}
            reason = _stop_reason(edge, target)
            if reason:
                frontier.record(reason, edge, source)
                continue
            if edge_type in EFFECT_EDGES:
                _add_effect(effects, edge, owner, attributes)
            if edge_type in TERMINAL_EDGES:
                continue

            runs_file = (source.get("type") == "cli_command" and edge_type == "dispatches_to"
                         and target.get("type") == "file")
            key = (target["id"], runs_file)
            if key not in enqueued:
                enqueued.add(key)
                queue.append((target, hops + 1, runs_file))

    reached_entrypoints = {node_id for node_id, _ in enqueued if nodes[node_id].get("type") in ENTRYPOINT_TYPES}
    value_flow = []
    for source, hops in callable_nodes:
        rows = (source.get("metadata") or {}).get("value_flow")
        if isinstance(rows, list):
            value_flow.extend(
                {**row, "callable": source["id"]} for row in rows
                if isinstance(row, dict) and isinstance(row.get("entrypoint"), str)
                and row["entrypoint"] in reached_entrypoints
                and _value_within_depth(row, frontier.max_depth - hops)
            )
    result_nodes = [_trace_node(node) for node in nodes.values()]
    result_metadata = {
        **scope,
        "effects": effects,
        "value_flow": value_flow,
        "traversal": frontier.metadata(),
        "missing_endpoint_count": sum(node.get("type") == "missing_endpoint" for node in nodes.values()),
    }
    if stops is not None:
        return query._make_response(result_nodes, found_edges, "trace", result_metadata)
    return make_trace_response(query, result_nodes, found_edges, result_metadata)
