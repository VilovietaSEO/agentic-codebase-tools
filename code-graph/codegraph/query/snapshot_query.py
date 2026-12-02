"""Query symbols, endpoints, and relationships in a saved snapshot."""

import json
import logging
import sys
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
from functools import cached_property
from itertools import chain
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .path_scope import graph_directories, resolve_directory, source_path
from ..snapshot import graph_data
from .entrypoint_trace import (
    DEFAULT_TRACE_DEPTH, DEFAULT_TRACE_LIMIT, TraversalFrontier, _stop_reason, make_trace_response, route_entrypoints,
    trace_entrypoint,
)

logger = logging.getLogger(__name__)


# =============================================================================
# GRAPH API CLASS
# =============================================================================

class SnapshotQuery:
    """Read a snapshot and build only the indexes needed by the selected query."""

    def __init__(self, graph_path: str | None = None):
        path = Path(graph_path or "code_graph_universal.json")
        with path.open(encoding="utf-8") as source:
            data = json.load(source)
        graph = graph_data(data)
        self.graph = data if data is graph else {**data, **graph}
        nodes = self.graph["nodes"]
        self.nodes = list(nodes.values()) if isinstance(nodes, dict) else nodes
        self.edges = self.graph["edges"]
        metadata = self.graph.get("metadata")
        self.metadata = metadata if isinstance(metadata, dict) else {}

    @cached_property
    def _nodes_by_id(self):
        return {node["id"]: node for node in self.nodes if node.get("id")}

    @cached_property
    def _nodes_by_type(self):
        grouped = defaultdict(list)
        for node_id, node in self._nodes_by_id.items():
            grouped[node.get("type") or "file"].append(node_id)
        return grouped

    @cached_property
    def _adjacency(self):
        outgoing, incoming = defaultdict(list), defaultdict(list)
        for edge in self.edges:
            if edge.get("source"):
                outgoing[edge["source"]].append(edge)
            if edge.get("target"):
                incoming[edge["target"]].append(edge)
        return outgoing, incoming

    @property
    def _edges_by_source(self):
        return self._adjacency[0]

    @property
    def _edges_by_target(self):
        return self._adjacency[1]

    @cached_property
    def snapshot_coverage(self) -> dict:
        fields = ("runtime_trace", "source_index_coverage")
        if self.metadata.get("producer") == "gortex":
            fields += ("producer", "view", "truncated", "exported_node_count", "missing_endpoint_count",
                       "total_nodes", "total_edges", "source_python_launch_count", "source_zod_relationship_count",
                       "source_node_entrypoint_count", "source_enrichment_coverage")
        return {key: self.metadata[key] for key in fields if key in self.metadata}

    def _make_response(
        self,
        nodes: List[Dict[str, Any]],
        edges: List[Dict[str, Any]],
        query_type: str,
        extra_metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Create a standardized response format.

        Args:
            nodes: List of node dictionaries
            edges: List of edge dictionaries
            query_type: Type of query (overview, neighborhood, feature, trace, view)
            extra_metadata: Additional metadata to include

        Returns:
            Standardized response dict with nodes, edges, and metadata
        """
        metadata = {
            "query_type": query_type,
            "node_count": len(nodes),
            "edge_count": len(edges),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        if extra_metadata:
            metadata.update(extra_metadata)
        if self.snapshot_coverage:
            metadata["snapshot_coverage"] = self.snapshot_coverage

        return {
            "nodes": nodes,
            "edges": edges,
            "metadata": metadata,
        }

    # =========================================================================
    # QUERY 1: OVERVIEW SLICE
    # =========================================================================

    def get_overview_slice(self, limit: int = 200) -> Dict[str, Any]:
        """
        Get initial view for visualization - modules + top-level entities only.

        Selects:
        - All module nodes (type=module)
        - High-connectivity nodes (edges > threshold)
        - Entry points (endpoints, pages, commands)

        Args:
            limit: Maximum number of nodes to return (default: 200)

        Returns:
            Dict with nodes, edges, and metadata suitable for visualization
        """
        try:
            selected_node_ids: Set[str] = set()

            # 1. Select all module nodes
            module_nodes = self._nodes_by_type.get("module", [])
            selected_node_ids.update(module_nodes[:limit])

            # 2. Calculate connectivity scores and select high-connectivity nodes
            connectivity_scores: List[Tuple[str, int]] = []
            for node_id in self._nodes_by_id:
                out_edges = len(self._edges_by_source.get(node_id, []))
                in_edges = len(self._edges_by_target.get(node_id, []))
                total = out_edges + in_edges
                if total > 0:
                    connectivity_scores.append((node_id, total))

            # Sort by connectivity and take top nodes
            connectivity_scores.sort(key=lambda x: x[1], reverse=True)

            # Calculate threshold (top 20% by connectivity or min 5 edges)
            if connectivity_scores:
                threshold_idx = max(1, len(connectivity_scores) // 5)
                threshold = connectivity_scores[min(threshold_idx, len(connectivity_scores) - 1)][1]
                threshold = max(threshold, 5)
            else:
                threshold = 5

            # Add high-connectivity nodes
            for node_id, score in connectivity_scores:
                if len(selected_node_ids) >= limit:
                    break
                if score >= threshold:
                    selected_node_ids.add(node_id)

            # 3. Add entry points (routers, pages, commands)
            entry_types = ["router", "page", "command", "endpoint"]
            for entry_type in entry_types:
                for node_id in self._nodes_by_type.get(entry_type, []):
                    if len(selected_node_ids) >= limit:
                        break
                    selected_node_ids.add(node_id)

            # 4. Build result nodes and edges
            result_nodes = [
                self._nodes_by_id[node_id]
                for node_id in selected_node_ids
                if node_id in self._nodes_by_id
            ]

            # Only include edges between selected nodes
            result_edges = []
            for edge in self.edges:
                if edge.get("source") in selected_node_ids and edge.get("target") in selected_node_ids:
                    result_edges.append(edge)

            return self._make_response(
                result_nodes,
                result_edges,
                "overview",
                {
                    "total_graph_nodes": len(self._nodes_by_id),
                    "total_graph_edges": len(self.edges),
                    "module_count": len(module_nodes),
                    "connectivity_threshold": threshold,
                }
            )

        except Exception as e:
            logger.error(f"Error in get_overview_slice: {e}")
            return self._make_response([], [], "overview", {"error": str(e)})

    # =========================================================================
    # QUERY 2: NEIGHBORHOOD
    # =========================================================================

    def find_symbols(self, name: str, language: str | None = None, limit: int = 200) -> Dict[str, Any]:
        """Return exact names, qualified names, and IDs so ambiguous symbols remain visible."""
        matches = [
            node for node in self.nodes
            if node.get("type") != "missing_endpoint"
            and name in (node.get("name"), node.get("qual_name"), node.get("id"))
            and (language is None or (node.get("language") or "").casefold() == language.casefold())
        ]
        matches.sort(key=lambda node: (node.get("file_path") or "", node["id"]))
        return self._make_response(matches[:limit], [], "symbol", {
            "name": name, "language": language, "total_matches": len(matches),
            "truncated": len(matches) > limit,
        })

    def get_neighborhood(
        self, node_id: str, depth: int = 1, *,
        direction: str = "both", edge_types: frozenset[str] = frozenset(),
    ) -> Dict[str, Any]:
        """
        Get subgraph expansion around a node.

        Traverse up to `depth` hops, retaining unresolved edges as evidence.
        A missing endpoint is not expanded unless it is the starting node.

        Args:
            node_id: The center node ID to expand from
            depth: Maximum traversal depth (default: 1, max: 5)

        Returns:
            Dict with nodes, edges, and metadata for the neighborhood
        """
        try:
            # Validate node exists
            if node_id not in self._nodes_by_id:
                return self._make_response(
                    [], [], "neighborhood",
                    {"error": f"Node not found: {node_id}", "requested_node": node_id}
                )

            # Limit depth to prevent huge results
            depth = min(max(1, depth), 5)

            directions = (
                (self._edges_by_source, "target"),
                (self._edges_by_target, "source"),
            )
            if direction == "outgoing":
                directions = directions[:1]
            elif direction == "incoming":
                directions = directions[1:]

            nodes = {node_id: self._nodes_by_id[node_id]}
            edges = {}
            frontier = [node_id]
            levels_traversed = 0
            for level in range(1, depth + 1):
                next_frontier = []
                for current_node in frontier:
                    for index, other_end in directions:
                        for edge in index.get(current_node, []):
                            if edge_types and edge.get("type") not in edge_types:
                                continue
                            neighbor = edge.get(other_end)
                            if not neighbor:
                                continue
                            # Both adjacency indexes refer to the same edge record.
                            edges[id(edge)] = edge
                            if neighbor in nodes:
                                continue
                            node = self._referenced_node(neighbor)
                            nodes[neighbor] = node
                            levels_traversed = level
                            # Missing endpoints can share a label across unrelated call sites.
                            if node.get("type") != "missing_endpoint":
                                next_frontier.append(neighbor)
                if not next_frontier:
                    break
                frontier = next_frontier

            return self._make_response(
                list(nodes.values()),
                list(edges.values()),
                "neighborhood",
                {
                    "center_node": node_id,
                    "depth": depth,
                    "levels_traversed": levels_traversed,
                    "missing_endpoint_count": sum(node.get("type") == "missing_endpoint"
                                                  for node in nodes.values()),
                }
            )

        except Exception as e:
            logger.error(f"Error in get_neighborhood: {e}")
            return self._make_response(
                [], [], "neighborhood",
                {"error": str(e), "requested_node": node_id}
            )

    def find_path(self, source: str, target: str, *, depth: int, edge_types: frozenset[str],
                  stops: list[dict] | None = None, scan_limit: int | None = None) -> dict:
        """Find a shortest directed path and return every matching edge record on its hops."""
        scope = {"source": source, "target": target, "max_depth": depth, "found": False}
        for endpoint in (source, target):
            node = self._nodes_by_id.get(endpoint)
            if node is None or node.get("type") == "missing_endpoint":
                return self._make_response([], [], "path", {
                    **scope, "error": f"Endpoint unresolved: {endpoint}",
                    "stop_reason": "path_endpoint_not_indexed", "unresolved_endpoint": endpoint,
                })

        outgoing = self._edges_by_source
        parent = {source: None}
        frontier = TraversalFrontier(depth, scan_limit, stops)
        queue = deque([(source, 0)])
        last_reached, last_hops = source, 0
        examined = 0
        while queue and target not in parent and not frontier.edge_limit_reached:
            current, hops = queue.popleft()
            if hops > last_hops:
                last_reached, last_hops = current, hops
            for edge in outgoing.get(current, ()):
                if edge_types and edge["type"] not in edge_types:
                    continue
                if scan_limit is not None:
                    if examined == scan_limit:
                        frontier.record("edge_limit", edge, self._nodes_by_id[current])
                        break
                    examined += 1
                neighbor = edge["target"]
                if neighbor in parent:
                    continue
                if hops >= depth:
                    frontier.record("depth_limit", edge, self._nodes_by_id[current])
                    break
                node = self._nodes_by_id.get(neighbor)
                if stops is not None:
                    reason = _stop_reason(edge, self._referenced_node(neighbor))
                    if reason:
                        frontier.record(reason, edge, self._nodes_by_id[current])
                        continue
                if node is None or node.get("type") == "missing_endpoint":
                    reason = (edge.get("attributes") or {}).get("resolution_reason")
                    frontier.record(reason if isinstance(reason, str) and reason else "missing_endpoint",
                                    edge, self._nodes_by_id[current])
                    continue
                parent[neighbor] = current
                queue.append((neighbor, hops + 1))

        if target not in parent:
            return self._make_response([], [], "path", {
                **scope, "search_status": "bounded_miss", "traversal": frontier.metadata(),
                **({"last_reached": last_reached} if stops is not None else {}),
            })

        route = [target]
        while route[-1] != source:
            route.append(parent[route[-1]])
        route.reverse()
        edges = [
            edge for start, end in zip(route, route[1:]) for edge in outgoing.get(start, [])
            if edge.get("target") == end and (not edge_types or edge.get("type") in edge_types)
            and (stops is None or not _stop_reason(edge, self._nodes_by_id[end]))
        ]
        nodes = [self._nodes_by_id[node_id] for node_id in route]
        return self._make_response(nodes, edges, "path", {**scope, "found": True, "hops": len(route) - 1})

    def get_feature_slice(self, feature_name: str) -> Dict[str, Any]:
        """
        Get feature boundary using smart_query logic.

        Return every node beneath the feature directory and its direct relationships.

        Args:
            feature_name: Feature name (e.g., "services/catalog", "competitors")

        Returns:
            Dict with nodes, edges, and metadata for the feature boundary
        """
        try:
            feature_path = resolve_directory(self._nodes_by_id.values(), feature_name)

            # Find all nodes in feature
            feature_nodes = [
                node for node in self._nodes_by_id.values()
                if source_path(node).startswith(feature_path + "/")
            ]

            if not feature_nodes:
                return self._make_response(
                    [], [], "feature",
                    {"error": f"Feature not found: {feature_name}", "feature_name": feature_name}
                )

            result_nodes = {node["id"]: node for node in feature_nodes}
            feature_edges = {}
            for node in feature_nodes:
                node_id = node["id"]
                for edge in chain(self._edges_by_source.get(node_id, ()), self._edges_by_target.get(node_id, ())):
                    # Both indexes refer to the same occurrence, even when call sites share endpoints.
                    feature_edges[id(edge)] = edge
                    for other in (edge["source"], edge["target"]):
                        if other not in result_nodes:
                            result_nodes[other] = self._referenced_node(other)

            # Collect collections accessed
            collections_read: Set[str] = set()
            collections_written: Set[str] = set()
            external_apis: Set[str] = set()

            for node in feature_nodes:
                collections_read.update(node.get("db_reads", []))
                collections_written.update(node.get("db_writes", []))
                external_apis.update(node.get("external_apis", []))

            return self._make_response(
                list(result_nodes.values()),
                list(feature_edges.values()),
                "feature",
                {
                    "feature_name": feature_name,
                    "feature_path": feature_path,
                    "file_count": len({source_path(node) for node in feature_nodes}),
                    "routers": sum(node.get("type") == "router" for node in feature_nodes),
                    "services": sum(node.get("type") == "service" for node in feature_nodes),
                    "tasks": sum(node.get("type") == "task" for node in feature_nodes),
                    "endpoints": sum(len(node.get("endpoints", [])) for node in feature_nodes),
                    "missing_endpoint_count": sum(node.get("type") == "missing_endpoint"
                                                  for node in result_nodes.values()),
                    "collections_read": sorted(collections_read),
                    "collections_written": sorted(collections_written),
                    "external_apis": sorted(external_apis),
                }
            )

        except Exception as e:
            logger.error(f"Error in get_feature_slice: {e}")
            return self._make_response(
                [], [], "feature",
                {"error": str(e), "feature_name": feature_name}
            )

    def _referenced_node(self, node_id: str) -> dict:
        return self._nodes_by_id.get(node_id) or {
            "id": node_id, "type": "missing_endpoint", "metadata": {"missing_from_snapshot": True},
        }

    # =========================================================================
    # QUERY 4: TRACE SLICE
    # =========================================================================

    def get_trace_slice(
        self, endpoint: str, method: str = "GET", *,
        depth: int = DEFAULT_TRACE_DEPTH, limit: int = DEFAULT_TRACE_LIMIT,
        stops: list[dict] | None = None,
    ) -> Dict[str, Any]:
        """Trace a declared route and retain legacy handler attribution."""
        matches = sorted(
            node["id"] for node, route in route_entrypoints(self)
            if route["path"] == endpoint and route["method"] == method
        )
        if len(matches) == 1:
            return trace_entrypoint(self, matches[0], depth, limit, stops=stops)
        if matches:
            return make_trace_response(self, [], [], {
                "error": f"Ambiguous endpoint {method} {endpoint}. Select an ID with --entrypoint.",
                "endpoint": endpoint,
                "method": method,
                "candidate_ids": matches,
                "stop_reason": "ambiguous_entrypoint",
            })
        try:
            # Find handler file for the endpoint
            handler_file = None
            handler_info = None

            for node_id, node in self._nodes_by_id.items():
                endpoints = node.get("endpoints", [])
                for ep in endpoints:
                    if ep.get("path") == endpoint and ep.get("method", "GET") == method:
                        handler_file = node_id
                        handler_info = {
                            "file": node_id,
                            "function": ep.get("function", "unknown"),
                            "line": ep.get("line"),
                            "auth_required": ep.get("auth_required"),
                        }
                        for key in ("handler_line", "handler_attribution"):
                            if key in ep:
                                handler_info[key] = ep[key]
                        break
                if handler_file:
                    break

            if not handler_file:
                return self._make_response(
                    [], [], "trace",
                    {
                        "error": f"Endpoint not found: {method} {endpoint}",
                        "endpoint": endpoint,
                        "method": method,
                        "stop_reason": "route_not_indexed",
                    }
                )

            trace_types = {"calls", "imports", "reads", "writes", "invokes_tool", "db_read", "db_write", "api_call"}
            max_depth = 6 if stops is None else depth
            frontier = TraversalFrontier(max_depth, limit, stops) if stops is not None else None
            trace_nodes = {handler_file}
            trace_edges = []
            queue = deque([(handler_file, 0)])
            while queue and not (frontier and frontier.edge_limit_reached):
                node_id, depth = queue.popleft()
                if depth == max_depth and frontier is None:
                    continue
                for edge in self._edges_by_source.get(node_id, ()):
                    if edge["type"] not in trace_types:
                        continue
                    if frontier:
                        if depth == max_depth:
                            frontier.record("depth_limit", edge, self._nodes_by_id[node_id])
                            break
                        if len(trace_edges) == limit:
                            frontier.record("edge_limit", edge, self._nodes_by_id[node_id])
                            break
                    trace_edges.append(edge)
                    target = edge["target"]
                    if target in trace_nodes:
                        continue
                    trace_nodes.add(target)
                    target_node = self._nodes_by_id.get(target)
                    if (frontier and not target.startswith(("collection:", "external_api:", "cache:"))
                            and (reason := _stop_reason(edge, self._referenced_node(target)))):
                        frontier.record(reason, edge, self._nodes_by_id[node_id])
                        continue
                    if (target_node is not None and target_node.get("type") != "missing_endpoint"
                            and not target.startswith(("collection:", "external_api:", "cache:"))):
                        queue.append((target, depth + 1))

            # Build result nodes
            candidates = {"collections_read": set(), "collections_written": set(), "external_calls": set()}
            for node_id in trace_nodes:
                node = self._nodes_by_id.get(node_id, {})
                candidates["collections_read"].update(node.get("db_reads", []))
                candidates["collections_written"].update(node.get("db_writes", []))
                candidates["external_calls"].update(node.get("external_apis", []))

            effects = {key: set() for key in candidates}
            function = handler_info["function"]
            for edge in trace_edges:
                target = edge["target"]
                prefix, _, name = target.partition(":")
                edge_type = edge["type"]
                if prefix == "collection" and edge_type in ("reads", "db_read"):
                    kind = "collections_read"
                elif prefix == "collection" and edge_type in ("writes", "db_write"):
                    kind = "collections_written"
                elif prefix == "external_api" and edge_type in ("invokes_tool", "calls", "api_call"):
                    kind = "external_calls"
                else:
                    continue
                candidates[kind].add(name)
                if edge["source"] == handler_file and self._matches_handler(handler_info, edge.get("attributes") or {}):
                    effects[kind].add(name)

            result_nodes = [self._referenced_node(node_id) for node_id in sorted(trace_nodes)]
            return self._make_response(
                result_nodes,
                trace_edges,
                "trace",
                {
                    "endpoint": f"{method} {endpoint}",
                    "handler": handler_info,
                    "call_chain_count": len(trace_nodes - {edge["source"] for edge in trace_edges}),
                    "max_depth": max_depth,
                    **{key: sorted(values) for key, values in effects.items()},
                    "relationship_scope": "file_context",
                    "side_effect_scope": "handler_attributed" if any(effects.values()) else "unresolved",
                    "file_context_candidates": {key: sorted(values) for key, values in candidates.items()},
                    "missing_endpoint_count": sum(node.get("type") == "missing_endpoint" for node in result_nodes),
                    **({"traversal": frontier.metadata()} if frontier else {}),
                }
            )

        except Exception as e:
            logger.error(f"Error in get_trace_slice: {e}")
            return self._make_response(
                [], [], "trace",
                {"error": str(e), "endpoint": endpoint, "method": method}
            )

    @staticmethod
    def _matches_handler(handler: dict, attributes: dict) -> bool:
        function = handler["function"]
        if not isinstance(function, str) or not function or function == "unknown" or function != attributes.get("function"):
            return False
        if "handler_attribution" not in handler and "handler_line" not in handler:
            return True
        if handler.get("handler_attribution", "function") != "function":
            return False
        line = handler.get("handler_line")
        edge_line = attributes.get("function_line")
        return type(line) is int and type(edge_line) is int and line > 0 and line == edge_line

    def get_all_features(self) -> List[str]:
        """List directory scopes available in the snapshot."""
        return sorted(graph_directories(self._nodes_by_id.values()))

    def get_all_endpoints(self) -> List[Dict[str, Any]]:
        """Get list of all endpoints in the graph."""
        endpoints = []
        for node_id, node in self._nodes_by_id.items():
            for ep in node.get("endpoints", []):
                endpoints.append({
                    "path": ep.get("path", ""),
                    "method": ep.get("method", "GET"),
                    "handler": node_id,
                    "function": ep.get("function", ""),
                    "auth_required": ep.get("auth_required"),
                })
        for node, route in route_entrypoints(self):
            handler_ids = {
                edge["target"] for edge in self._edges_by_source.get(node["id"], ())
                if edge["type"] == "dispatches_to"
            }
            handler = next(iter(handler_ids)) if len(handler_ids) == 1 else None
            endpoints.append({
                **route, "handler": handler, "function": self._nodes_by_id.get(handler, {}).get("name", ""),
            })
        return endpoints

    def get_statistics(self) -> Dict[str, Any]:
        """Get graph statistics."""
        statistics = {
            "schema_version": self.graph.get("schema_version", "unknown"),
            "generated_at": self.graph.get("generated_at", "unknown"),
            "node_count": len(self._nodes_by_id),
            "edge_count": len(self.edges),
            "nodes_by_layer": dict(self.metadata.get("nodes_by_layer", {})),
            "nodes_by_type": {t: len(ids) for t, ids in self._nodes_by_type.items()},
            "edges_by_type": dict(Counter(edge["type"] for edge in self.edges if edge.get("type"))),
        }
        if self.snapshot_coverage:
            statistics["snapshot_coverage"] = self.snapshot_coverage
        return statistics


def main(argv=None):
    """Query a saved graph and print the result."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="python3 code-graph query",
        description="Query the universal code graph",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    # Get overview
    python3 code-graph query --overview --limit 100

    # Get neighborhood of a node
    python3 code-graph query --neighborhood services/catalog/routes.py --depth 2

    # Get feature slice
    python3 code-graph query --feature services/catalog

    # Get endpoint trace
    python3 code-graph query --trace "/projects/{project_id}/dashboard-data" --method GET

    # List indexed directory scopes
    python3 code-graph query --list-features

    # Get statistics
    python3 code-graph query --stats
        """
    )

    parser.add_argument("--graph", help="Path to graph JSON file")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--overview", action="store_true", help="Get overview slice")
    modes.add_argument("--symbol", help="Find an exact symbol name, qualified name, or ID")
    modes.add_argument("--neighborhood", help="Get neighborhood of node ID")
    modes.add_argument("--path", nargs=2, metavar=("FROM", "TO"), help="Find a shortest directed relationship path")
    modes.add_argument("--feature", help="Get graph slice for a repository-relative directory")
    modes.add_argument("--trace", help="Get trace for a declared HTTP path")
    modes.add_argument("--entrypoint", metavar="ID", help="Trace an exact route, tool, command, or job ID")
    modes.add_argument("--list-features", action="store_true", help="List indexed directory scopes")
    modes.add_argument("--list-endpoints", action="store_true", help="List all endpoints")
    modes.add_argument("--stats", action="store_true", help="Show graph statistics")
    parser.add_argument("--limit", type=int, default=DEFAULT_TRACE_LIMIT,
                        help="Maximum rows for overview/symbol or edges for entrypoint trace (default: 200)")
    parser.add_argument("--language", help="Restrict symbol matches to an exported language")
    parser.add_argument("--direction", choices=("both", "incoming", "outgoing"), default="both",
                        help="Direction to follow from the neighborhood center")
    parser.add_argument("--edge-type", action="append", default=[], help="Relationship type to follow, repeatable")
    parser.add_argument("--depth", type=int,
                        help="Maximum hops (neighborhood: 1, path: 12, entrypoint trace: 6 by default)")
    parser.add_argument("--method", default="GET", help="HTTP method for trace (default: GET)")
    parser.add_argument("--json", action="store_true", help="Output as JSON")

    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit must be positive")
    if args.depth is not None and args.depth < 0 and (args.path or args.trace or args.entrypoint):
        mode = "--path" if args.path else "--trace" if args.trace else "--entrypoint"
        parser.error(f"--depth must be non-negative for {mode}")

    try:
        api = SnapshotQuery(args.graph)
    except (OSError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    if api.snapshot_coverage.get("truncated") is True:
        print("Warning: this snapshot came from a truncated Gortex export.", file=sys.stderr)

    result = None

    if args.overview:
        result = api.get_overview_slice(args.limit)
    elif args.symbol:
        result = api.find_symbols(args.symbol, args.language, args.limit)
        if not args.json:
            for node in result["nodes"]:
                print(node["id"])
            if result["metadata"]["truncated"]:
                print(f"Showing {len(result['nodes'])} of {result['metadata']['total_matches']} matches")
            return 0 if result["nodes"] else 1
    elif args.neighborhood:
        result = api.get_neighborhood(
            args.neighborhood, 1 if args.depth is None else args.depth,
            direction=args.direction, edge_types=frozenset(args.edge_type),
        )
    elif args.path:
        result = api.find_path(*args.path, depth=12 if args.depth is None else args.depth,
                               edge_types=frozenset(args.edge_type))
        if not args.json and "error" not in result["metadata"]:
            if result["metadata"]["found"]:
                print(" -> ".join(node["id"] for node in result["nodes"]))
            else:
                print(f"No path in this snapshot within {result['metadata']['max_depth']} hops.")
            return 0
    elif args.feature:
        result = api.get_feature_slice(args.feature)
    elif args.trace or args.entrypoint:
        depth = DEFAULT_TRACE_DEPTH if args.depth is None else args.depth
        if args.entrypoint:
            result = trace_entrypoint(api, args.entrypoint, depth, args.limit)
        else:
            result = api.get_trace_slice(args.trace, args.method, depth=depth, limit=args.limit)
    elif args.list_features:
        features = api.get_all_features()
        if args.json:
            print(json.dumps(features, indent=2))
        else:
            print("Indexed directories:")
            for f in features:
                print(f"  - {f}")
        return 0
    elif args.list_endpoints:
        endpoints = api.get_all_endpoints()
        if args.json:
            print(json.dumps(endpoints, indent=2))
        else:
            print(f"Endpoints ({len(endpoints)}):")
            for ep in endpoints[:50]:
                print(f"  {ep['method']:6s} {ep['path']}")
            if len(endpoints) > 50:
                print(f"  ... and {len(endpoints) - 50} more")
        return 0
    elif args.stats:
        result = api.get_statistics()
    else:
        parser.print_help()
        return 1

    if result:
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            # Pretty print
            if "nodes" in result:
                print(f"Nodes: {result['metadata']['node_count']}")
                print(f"Edges: {result['metadata']['edge_count']}")
                print(f"Query type: {result['metadata']['query_type']}")
                if count := result["metadata"].get("missing_endpoint_count"):
                    print(f"Missing endpoints: {count}")
                if "error" in result["metadata"]:
                    print(f"Error: {result['metadata']['error']}")
                for candidate in result["metadata"].get("candidate_ids", ()):
                    print(candidate)
            else:
                for key, value in result.items():
                    print(f"{key}: {value}")

    metadata = result.get("metadata", {}) if result else {}
    return 1 if "error" in metadata or args.symbol and not result["nodes"] else 0


if __name__ == "__main__":
    sys.exit(main())
