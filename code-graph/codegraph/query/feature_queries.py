#!/usr/bin/env python3
"""
Sequential Query Modes for Code Graph Exploration

Implements the "radius → drill" pattern:
1. Feature Index: High-level overview with ranked hot spots
2. Trace Path: Follow execution path for an endpoint
3. Entity Card: Detailed view of a service/file
4. Reverse Deps: Who depends on this utility
5. Collection Contract: DB collection usage patterns

Author: AI-Native Code Discovery System
"""

from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Dict, List, Optional


# =============================================================================
# EDGE TYPE HELPERS
# =============================================================================

def get_edge_type(edge: Dict[str, Any]) -> str:
    """
    Get the canonical edge type, handling both EdgeIndex edges and raw edges.

    EdgeIndex adds canonical_type to normalize edge types across schema changes.
    Falls back to physical type if canonical_type not present.
    """
    return edge.get("canonical_type", edge.get("type", "unknown"))


# =============================================================================
# RANKING AND SCORING
# =============================================================================

class NodeRanker:
    """Rank nodes by importance/hotness."""

    @staticmethod
    def score_node(node_id: str, node: Dict, edges_by_source: Dict, edges_by_target: Dict) -> float:
        """
        Score a node by importance.

        Factors:
        - Edge count (fan-in + fan-out)
        - DB writes (higher weight)
        - External API calls (higher weight)
        - Cache operations
        - Background tasks
        """
        score = 0.0

        # Base: edge count
        out_edges = len(edges_by_source.get(node_id, []))
        in_edges = len(edges_by_target.get(node_id, []))
        score += (out_edges + in_edges) * 1.0

        # Weighted by edge type
        for edge in edges_by_source.get(node_id, []):
            edge_type = get_edge_type(edge)
            if edge_type == "db_write":
                score += 5.0  # Writes are critical
            elif edge_type == "api_call":
                score += 3.0  # External calls matter
            elif edge_type in ("cache_write", "cache_invalidate"):
                score += 2.0
            elif edge_type == "spawns_background_task":
                score += 4.0
            elif edge_type == "event_publish":
                score += 2.0

        # Node type bonus
        node_type = node.get("type", "")
        if node_type == "router":
            score += 5.0  # Routers are entrypoints
        elif node_type == "service":
            score += 2.0  # Services are orchestrators

        return score


# =============================================================================
# QUERY MODE: FEATURE INDEX
# =============================================================================

@dataclass
class FeatureIndexResult:
    """Result of a feature-index query."""
    feature_name: str
    summary: Dict[str, Any]
    files: List[Dict[str, Any]]
    hot_spots: List[Dict[str, Any]]
    entrypoints: List[Dict[str, Any]]
    side_effects: Dict[str, Any]
    dependencies: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "feature": self.feature_name,
            "summary": self.summary,
            "files": self.files,
            "hot_spots": self.hot_spots,
            "entrypoints": self.entrypoints,
            "side_effects": self.side_effects,
            "dependencies": self.dependencies,
        }


def query_feature_index(querier, feature_name: str, paths: list[str]) -> FeatureIndexResult:
    """
    Feature Index Query - High-level overview with ranked hot spots.

    Returns:
    - File count by type (routers, services, tasks, scripts)
    - Top hot spots (by edge count + write operations)
    - Entrypoints (endpoints, tasks, webhooks)
    - Side effects summary (DB collections, APIs, cache keys)
    - Top dependencies (imports)

    Args:
        querier: EdgeIndex instance
        feature_name: Feature name (e.g., "catalog", "competitors")
    """
    # Find all files in feature
    files = []
    routers = []
    services = []
    tasks = []
    scripts = []

    for node_id in paths:
        node = querier.nodes[node_id]
        file_info = {
            "file": node_id,
            "type": node.get("type", "file"),
            "endpoints": len(node.get("endpoints", [])),
            "db_reads": len(node.get("db_reads", [])),
            "db_writes": len(node.get("db_writes", [])),
        }
        files.append(file_info)

        # Categorize by type
        node_type = node.get("type", "file")
        if node_type == "router":
            routers.append(file_info)
        elif node_type == "service":
            services.append(file_info)
        elif node_type == "task":
            tasks.append(file_info)
        elif node_type == "script":
            scripts.append(file_info)

    # Score and rank hot spots
    ranker = NodeRanker()
    file_scores = []
    for file_info in files:
        node_id = file_info["file"]
        node = querier.nodes.get(node_id, {})
        score = ranker.score_node(node_id, node, querier.edges_by_source, querier.edges_by_target)
        file_scores.append((score, file_info))

    # Top 10 hot spots
    file_scores.sort(key=lambda x: x[0], reverse=True)
    hot_spots = [
        {**f, "hotness_score": round(s, 1)}
        for s, f in file_scores[:10]
    ]

    # Collect entrypoints (endpoints)
    entrypoints = []
    for file_info in files:
        node = querier.nodes.get(file_info["file"], {})
        endpoints = node.get("endpoints", [])
        for ep in endpoints:
            entrypoints.append({
                "method": ep.get("method", "GET"),
                "path": ep.get("path", ""),
                "handler": file_info["file"],
                "line": ep.get("line"),
            })

    # Aggregate side effects
    collections_read = set()
    collections_written = set()
    external_apis = set()
    cache_keys = set()
    env_vars = set()

    for file_info in files:
        node = querier.nodes.get(file_info["file"], {})
        collections_read.update(node.get("db_reads", []))
        collections_written.update(node.get("db_writes", []))
        external_apis.update(node.get("external_apis", []))
        cache_keys.update(node.get("cache_reads", []) + node.get("cache_writes", []))
        env_vars.update(node.get("environment_vars", []))

    side_effects = {
        "collections_read": sorted(collections_read),
        "collections_written": sorted(collections_written),
        "external_apis": sorted(external_apis),
        "cache_keys": sorted(cache_keys),
        "environment_vars": sorted(env_vars),
    }

    # Top imports (dependencies)
    import_counts = defaultdict(int)
    for path in paths:
        for edge in querier.edges_by_source.get(path, []):
            if get_edge_type(edge) == "imports":
                import_counts[edge["target"]] += 1

    top_imports = sorted(import_counts.items(), key=lambda x: x[1], reverse=True)[:10]
    dependencies = {
        "top_imports": [{"module": m, "count": c} for m, c in top_imports],
        "total_imports": sum(import_counts.values()),
    }

    # Summary
    summary = {
        "total_files": len(files),
        "routers": len(routers),
        "services": len(services),
        "tasks": len(tasks),
        "scripts": len(scripts),
        "endpoints": len(entrypoints),
        "collections_accessed": len(collections_read | collections_written),
        "external_apis": len(external_apis),
    }

    return FeatureIndexResult(
        feature_name=feature_name,
        summary=summary,
        files=files,
        hot_spots=hot_spots,
        entrypoints=entrypoints,
        side_effects=side_effects,
        dependencies=dependencies,
    )


# =============================================================================
# QUERY MODE: TRACE PATH
# =============================================================================

@dataclass
class TracePathResult:
    """Result of a trace-path query."""
    endpoint: str
    handler: Dict[str, Any]
    call_chains: List[List[Dict[str, Any]]]
    side_effects: Dict[str, Any]
    side_effect_scope: Dict[str, Any]
    handler_side_effects: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "endpoint": self.endpoint,
            "handler": self.handler,
            "call_chains": self.call_chains,
            "side_effects": self.side_effects,
            "side_effect_scope": self.side_effect_scope,
            "handler_side_effects": self.handler_side_effects,
        }


def query_trace_path(querier, endpoint_path: str, method: str = "GET", max_depth: int = 3) -> Optional[TracePathResult]:
    """
    Trace Path Query - Follow execution path for an endpoint.

    Returns:
    - Handler function
    - Top 3 call chains (handler → service → db/cache/external)
    - Candidate collection, cache, and API effects from reachable files

    Args:
        querier: EdgeIndex instance
        endpoint_path: Endpoint path (e.g., "/projects/{project_id}/dashboard-data")
        method: HTTP method (default: GET)
        max_depth: Maximum call chain depth (default: 3)
    """
    effect_fields = {
        "db_read": ("collections_read", "db_reads", "collection:"),
        "db_write": ("collections_written", "db_writes", "collection:"),
        "cache_read": ("cache_reads", "cache_reads", "cache:"),
        "cache_write": ("cache_writes", "cache_writes", "cache:"),
        "api_call": ("external_calls", "external_apis", "external_api:"),
    }

    handler_file = None
    handler_info = None

    for node_id, node in querier.nodes.items():
        endpoints = node.get("endpoints", [])
        for ep in endpoints:
            if ep.get("path") == endpoint_path and ep.get("method", "GET") == method:
                handler_file = node_id
                auth_required = ep.get("auth_required")
                handler_info = {
                    "file": node_id,
                    "function": ep.get("function", "unknown"),
                    "line": ep.get("line"),
                    "auth_required": auth_required if isinstance(auth_required, bool) else None,
                    **{key: ep[key] for key in ("handler_line", "handler_attribution") if key in ep},
                }
                break
        if handler_file:
            break

    if not handler_file or handler_info is None:
        return None

    parents = {handler_file: None}
    pending = deque([(handler_file, 0)])
    effects = {name: set() for name, _, _ in effect_fields.values()}
    handler_effects = {name: set() for name in effects}
    handler_function = handler_info.get("function")
    handler_line = handler_info.get("handler_line")
    can_attribute = (handler_info.get("handler_attribution") != "file"
                     and handler_function not in (None, "", "unknown"))
    examples = []
    while pending:
        node_id, depth = pending.popleft()
        node = querier.nodes.get(node_id, {})
        for name, field_name, _ in effect_fields.values():
            effects[name].update(node.get(field_name, []))
        if depth >= max_depth:
            continue
        for edge in querier.edges_by_source.get(node_id, []):
            kind = get_edge_type(edge)
            target = edge["target"]
            if kind in ("calls", "invokes_tool") and target.startswith("external_api:"):
                kind = "api_call"
            if kind == "calls":
                callee = querier.nodes.get(target)
                if (depth + 1 < max_depth and target not in parents
                        and callee is not None and callee.get("type") != "missing_endpoint"):
                    parents[target] = edge
                    pending.append((target, depth + 1))
                continue
            if kind not in effect_fields:
                continue
            name, _, prefix = effect_fields[kind]
            if not target.startswith(prefix):
                continue
            value = target.removeprefix(prefix)
            effects[name].add(value)
            attributes = edge.get("attributes") or {}
            if (depth == 0 and can_attribute and attributes.get("function") == handler_function
                    and (handler_line is None or attributes.get("function_line") == handler_line)):
                handler_effects[name].add(value)
            if len(examples) < 3 or depth > examples[-1][0]:
                examples.append((depth, edge))
                examples.sort(key=lambda item: item[0], reverse=True)
                del examples[3:]

    def edge_step(edge):
        return {
            "edge_type": get_edge_type(edge),
            "target": edge["target"],
            **{key: edge[key] for key in ("line", "origin", "confidence", "attributes") if key in edge},
        }

    top_chains = []
    for _, leaf in examples:
        edge = leaf
        path = []
        while edge is not None:
            source = edge["source"]
            path.append(edge_step(edge))
            path.append({"file": source, "type": querier.nodes[source].get("type", "file")})
            edge = parents[source]
        top_chains.append(list(reversed(path)))

    return TracePathResult(
        endpoint=f"{method} {endpoint_path}",
        handler=handler_info,
        call_chains=top_chains,
        side_effects={name: sorted(values) for name, values in effects.items()},
        side_effect_scope={"scope": "reachable_file_candidates", "max_call_hops": max(0, max_depth - 1)},
        handler_side_effects={name: sorted(values) for name, values in handler_effects.items()},
    )


# =============================================================================
# QUERY MODE: ENTITY CARD
# =============================================================================

@dataclass
class EntityCardResult:
    """Result of an entity-card query."""
    file_path: str
    summary: Dict[str, Any]
    public_functions: List[Dict[str, Any]]
    callers: List[str]
    io_profile: Dict[str, Any]
    dependencies: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file": self.file_path,
            "summary": self.summary,
            "public_functions": self.public_functions,
            "callers": self.callers,
            "io_profile": self.io_profile,
            "dependencies": self.dependencies,
        }


def query_entity_card(querier, file_path: str) -> Optional[EntityCardResult]:
    """
    Entity Card Query - Detailed view of a service/module.

    Returns:
    - Responsibilities summary (from metadata or inferred)
    - Public functions + who calls them
    - IO profile (db/cache/external/event)
    - Configs/env it requires
    - Main dependencies

    Args:
        querier: EdgeIndex instance
        file_path: File path (e.g., "services/catalog/content_service.py")
    """
    node = querier.nodes.get(file_path)
    if not node:
        return None

    # Summary
    metadata = node.get("metadata", {})
    summary = {
        "type": node.get("type", "file"),
        "description": metadata.get("description", "No description available"),
        "class": metadata.get("class", "unknown"),
        "service": metadata.get("service", "unknown"),
    }

    # Public functions (from endpoints or metadata)
    public_functions = []
    endpoints = node.get("endpoints", [])
    for ep in endpoints:
        public_functions.append({
            "name": ep.get("function", "unknown"),
            "type": "endpoint",
            "method": ep.get("method", "GET"),
            "path": ep.get("path", ""),
        })

    # Find callers (incoming edges)
    callers = []
    for edge in querier.edges_by_target.get(file_path, []):
        if get_edge_type(edge) == "calls":
            callers.append(edge["source"])

    # Remove duplicates
    callers = sorted(list(set(callers)))[:10]  # Top 10

    # IO profile
    io_profile = {
        "db_reads": node.get("db_reads", []),
        "db_writes": node.get("db_writes", []),
        "cache_reads": node.get("cache_reads", []),
        "cache_writes": node.get("cache_writes", []),
        "external_apis": node.get("external_apis", []),
        "events_published": node.get("events_published", []),
        "events_subscribed": node.get("events_subscribed", []),
        "is_pure": len(node.get("db_writes", [])) == 0 and len(node.get("external_apis", [])) == 0,
    }

    # Dependencies (outgoing import edges)
    dependencies = []
    for edge in querier.edges_by_source.get(file_path, []):
        if get_edge_type(edge) == "imports":
            dependencies.append(edge["target"])

    dependencies = sorted(list(set(dependencies)))[:15]  # Top 15

    return EntityCardResult(
        file_path=file_path,
        summary=summary,
        public_functions=public_functions,
        callers=callers[:10],
        io_profile=io_profile,
        dependencies=dependencies,
    )


# =============================================================================
# QUERY MODE: REVERSE DEPS
# =============================================================================

@dataclass
class CollectionContractResult:
    """Result of a collection-contract query."""
    collection_name: str
    writers: List[Dict[str, Any]]
    readers: List[Dict[str, Any]]
    cross_feature_usage: Dict[str, Dict[str, int]]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "collection": self.collection_name,
            "writers": self.writers,
            "readers": self.readers,
            "cross_feature_usage": self.cross_feature_usage,
        }


def query_collection_contract(querier, collection_name: str) -> CollectionContractResult:
    """
    Collection Contract Query - DB collection usage patterns.

    Returns:
    - Who writes it (top writers)
    - Who reads it (top readers)
    - Cross-feature usage (which features access it)

    Args:
        querier: EdgeIndex instance
        collection_name: Collection name (e.g., "workflow_jobs", "page_analyses")
    """
    collection_id = f"collection:{collection_name}"

    # Find writers
    writers = []
    for edge in querier.edges_by_target.get(collection_id, []):
        if get_edge_type(edge) == "db_write":
            source = edge["source"]
            node = querier.nodes.get(source, {})
            writers.append({
                "file": source,
                "type": node.get("type", "file"),
                "line": edge.get("line"),
            })

    # Find readers
    readers = []
    for edge in querier.edges_by_target.get(collection_id, []):
        if get_edge_type(edge) == "db_read":
            source = edge["source"]
            node = querier.nodes.get(source, {})
            readers.append({
                "file": source,
                "type": node.get("type", "file"),
                "line": edge.get("line"),
            })

    # Deduplicate
    writers = list({w["file"]: w for w in writers}.values())
    readers = list({r["file"]: r for r in readers}.values())

    # Cross-feature usage
    feature_usage = defaultdict(lambda: {"reads": 0, "writes": 0})

    for action, participants in (("writes", writers), ("reads", readers)):
        for item in participants:
            feature_usage[str(PurePosixPath(item["file"]).parent)][action] += 1

    return CollectionContractResult(
        collection_name=collection_name,
        writers=writers,
        readers=readers,
        cross_feature_usage=dict(feature_usage),
    )
