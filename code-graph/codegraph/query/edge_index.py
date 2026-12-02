"""Index native graph edges with the relationship names used by feature queries."""

from collections import defaultdict
from itertools import chain

from ..snapshot import graph_data

CANONICAL_TYPES = {
    "depends_on": "imports",
    "invokes": "calls",
    "consumes": "subscribes",
    "handles": "subscribes",
}


class EdgeIndex:
    def __init__(self, snapshot: dict):
        data = graph_data(snapshot)
        nodes = data["nodes"]
        self.nodes = {node["id"]: node for node in nodes} if isinstance(nodes, list) else nodes
        self.edges_by_source = defaultdict(list)
        self.edges_by_target = defaultdict(list)

        for edge in data["edges"]:
            physical_type = edge["type"]
            target = edge["target"]
            if physical_type in {"reads", "writes"}:
                domain = "db" if target.startswith("collection:") else "cache"
                canonical_type = f"{domain}_{physical_type[:-1]}"
            else:
                canonical_type = CANONICAL_TYPES.get(physical_type, physical_type)
            indexed = {**edge, "canonical_type": canonical_type, "physical_type": physical_type}
            self.edges_by_source[edge["source"]].append(indexed)
            self.edges_by_target[target].append(indexed)

    @property
    def edges(self):
        return chain.from_iterable(self.edges_by_source.values())
