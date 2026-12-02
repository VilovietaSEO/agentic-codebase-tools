"""Resolve native feature boundaries from files, workflow declarations, and edges."""

from collections import defaultdict
from dataclasses import dataclass

from ..workflow_registry import WorkflowChain
from typing import Any, Dict, List, Set

from .edge_index import EdgeIndex
from .path_scope import source_path


# =============================================================================
# DATA STRUCTURES
# =============================================================================

@dataclass
class RingFile:
    """A file classified by ring level."""
    file_path: str
    file_type: str
    ring: int
    reason: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_path": self.file_path,
            "file_type": self.file_type,
            "ring": self.ring,
            "reason": self.reason,
        }


@dataclass
class FeatureBoundary:
    """Complete feature boundary with files organized by ring + frontend clients."""
    feature_name: str
    confidence: float
    ring_0: List[RingFile]  # Core files (backend)
    ring_1: List[RingFile]  # Adjacent files (backend)
    ring_2: List[RingFile]  # Infrastructure (backend)
    frontend_clients: List[RingFile]  # Frontend files that call this feature
    summary: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "feature_name": self.feature_name,
            "confidence": self.confidence,
            "ring_0": [f.to_dict() for f in self.ring_0],
            "ring_1": [f.to_dict() for f in self.ring_1],
            "ring_2": [f.to_dict() for f in self.ring_2],
            "frontend_clients": [f.to_dict() for f in self.frontend_clients],
            "summary": self.summary,
        }

class FeatureBoundaries:
    """Select feature and workflow files using the indexed relationships."""

    def __init__(self, index: EdgeIndex):
        self.nodes = index.nodes
        self.edges_by_source = index.edges_by_source
        self.edges_by_target = index.edges_by_target

    def feature_files(self, path: str) -> list[str]:
        return sorted(node_id for node_id, node in self.nodes.items()
                      if node_id == source_path(node) and node_id.startswith(path + "/"))

    def expand_boundary(self, feature_name: str, feature_path: str) -> FeatureBoundary:
        core = self.feature_files(feature_path)
        seen = set(core)
        rings = [[RingFile(path, self.nodes[path].get("type", "file"), 0, "Inside the selected directory")
                  for path in core]]
        for tier in (1, 2):
            adjacent = []
            for item in rings[-1]:
                for edge in self.edges_by_source.get(item.file_path, []):
                    kind = edge.get("canonical_type", edge.get("type"))
                    target = self.nodes.get(edge["target"])
                    if not target or kind not in {"imports", "calls", "depends_on", "triggers", "spawns"}:
                        continue
                    path = source_path(target)
                    if path not in self.nodes or path in seen or target.get("type") == "missing_endpoint":
                        continue
                    adjacent.append(RingFile(path, self.nodes[path].get("type", "file"), tier,
                                             f"{item.file_path} → {kind}"))
                    seen.add(path)
            rings.append(adjacent)

        callers = []
        for path in core:
            for edge in self.edges_by_target.get(path, []):
                source = self.nodes.get(edge["source"])
                if source and edge.get("canonical_type", edge.get("type")) == "calls":
                    caller = source_path(source)
                    if caller in self.nodes and caller not in seen:
                        callers.append(RingFile(caller, self.nodes[caller].get("type", "file"), -1,
                                                f"Calls {path}"))
                        seen.add(caller)
        ring_0, ring_1, ring_2 = rings
        return FeatureBoundary(
            feature_name, self._calculate_boundary_confidence(ring_0, ring_1, ring_2),
            ring_0, ring_1, ring_2, callers, {
                "total_files": len(seen),
                "ring_0_count": len(ring_0),
                "ring_1_count": len(ring_1),
                "ring_2_count": len(ring_2),
                "frontend_clients_count": len(callers),
                "type_breakdown": self._get_type_breakdown(ring_0 + ring_1 + ring_2),
            },
        )

    def workflow_chain(self, workflow_type: str) -> WorkflowChain | None:
        node = self.nodes.get(f"workflow:{workflow_type}", {})
        metadata = node.get("metadata")
        if metadata is None:
            return None
        if not isinstance(metadata, dict):
            raise ValueError(f"Saved workflow {workflow_type!r}: metadata must be an object")
        record = metadata.get("workflow_chain")
        if record is None:
            return None
        return WorkflowChain.parse(workflow_type, record, source="Saved workflow_chain")

    def expand_workflow_boundary(self, workflow_type: str) -> FeatureBoundary:
        """
        Expand workflow boundary using the snapshot declaration.

        Ring 0: Entry points (command, backend handler, frontend trigger)
        Ring 1: Orchestration layer (agents, scripts, hooks)
        Ring 2: Infrastructure (imports from Ring 1 files)

        Args:
            workflow_type: Name of a workflow declared in the snapshot

        Returns:
            FeatureBoundary with files organized by ring
        """
        chain = self.workflow_chain(workflow_type)
        if chain is None:
            raise ValueError(f"No workflow chain for {workflow_type!r}.")

        # Ring 0: Entry points
        ring_0: List[RingFile] = []
        ring_0_paths: Set[str] = set()

        # Add command file
        if chain.command_file and chain.command_file in self.nodes:
            ring_0.append(RingFile(
                file_path=chain.command_file,
                file_type="command",
                ring=0,
                reason="Workflow command definition",
            ))
            ring_0_paths.add(chain.command_file)

        # Add backend handler
        if chain.backend_file and chain.backend_file in self.nodes:
            ring_0.append(RingFile(
                file_path=chain.backend_file,
                file_type="router",
                ring=0,
                reason="Workflow backend handler",
            ))
            ring_0_paths.add(chain.backend_file)

        # Add frontend trigger
        if chain.frontend_file and chain.frontend_file in self.nodes:
            ring_0.append(RingFile(
                file_path=chain.frontend_file,
                file_type="component",
                ring=0,
                reason="Frontend workflow trigger",
            ))
            ring_0_paths.add(chain.frontend_file)

        # Ring 1: Orchestration layer
        ring_1: List[RingFile] = []
        ring_1_paths: Set[str] = set()

        # Add spawned agents
        for agent_file in chain.agents_spawned:
            if agent_file in self.nodes:
                ring_1.append(RingFile(
                    file_path=agent_file,
                    file_type="agent",
                    ring=1,
                    reason="Agent spawned by workflow",
                ))
                ring_1_paths.add(agent_file)

        # Add referenced scripts
        for script_file in chain.scripts_referenced:
            if script_file in self.nodes and script_file not in ring_1_paths:
                ring_1.append(RingFile(
                    file_path=script_file,
                    file_type="script",
                    ring=1,
                    reason="Script referenced by workflow",
                ))
                ring_1_paths.add(script_file)

        # Add hook scripts
        for hook_file in chain.hook_scripts:
            if hook_file in self.nodes and hook_file not in ring_1_paths:
                ring_1.append(RingFile(
                    file_path=hook_file,
                    file_type="hook",
                    ring=1,
                    reason="Hook used by workflow",
                ))
                ring_1_paths.add(hook_file)

        # Add skills used
        for skill in chain.skills_used:
            # Skills might be references like "content-research-lite"
            # Try to find the skill file
            skill_file = skill if skill in self.nodes else next(
                (node_id for node_id, node in self.nodes.items()
                 if node.get("type") == "skill" and node_id.endswith(f"/{skill}/SKILL.md")), None
            )
            if skill_file in self.nodes and skill_file not in ring_1_paths:
                ring_1.append(RingFile(
                    file_path=skill_file,
                    file_type="skill",
                    ring=1,
                    reason="Skill used by workflow",
                ))
                ring_1_paths.add(skill_file)

        # Ring 2: Infrastructure (imports from Ring 1 files)
        ring_2: List[RingFile] = []
        ring_2_paths: Set[str] = set()

        # Expand from Ring 1 files to their imports
        for ring_1_file in sorted(ring_1_paths):
            for edge in self.edges_by_source.get(ring_1_file, []):
                edge_type = edge.get("canonical_type", edge.get("type"))
                if edge_type == "imports":
                    target = edge["target"]
                    # Only include if not in Ring 0 or Ring 1 and is a backend Python file
                    if (target not in ring_0_paths and
                        target not in ring_1_paths and
                        target not in ring_2_paths and
                        target in self.nodes and
                        self.nodes[target].get("type") != "missing_endpoint"):

                        node = self.nodes.get(target, {})
                        ring_2.append(RingFile(
                            file_path=target,
                            file_type=node.get("type", "file"),
                            ring=2,
                            reason=f"Imported by {ring_1_file.split('/')[-1]}",
                        ))
                        ring_2_paths.add(target)

        # Build summary
        collections_accessed = set(chain.collections_read + chain.collections_written)

        summary = {
            "total_files": len(ring_0) + len(ring_1) + len(ring_2),
            "ring_0_count": len(ring_0),
            "ring_1_count": len(ring_1),
            "ring_2_count": len(ring_2),
            "collections_accessed": len(collections_accessed),
            "collections_read": chain.collections_read,
            "collections_written": chain.collections_written,
            "workflow_type": workflow_type,
            "description": chain.description,
            "expected_duration_mins": chain.expected_duration_mins,
            "type_breakdown": self._get_type_breakdown(ring_0 + ring_1 + ring_2),
        }

        # FRONTEND CLIENTS: Find frontend files that trigger this workflow
        frontend_clients: List[RingFile] = []
        frontend_paths: Set[str] = set()

        workflow_id = f"workflow:{workflow_type}"
        for edge in self.edges_by_target.get(workflow_id, []):
            edge_type = edge.get("canonical_type", edge.get("type"))
            source = edge.get("source", "")

            # Frontend files that call this workflow
            if (edge_type == "calls" and
                source in self.nodes and
                source not in frontend_paths):

                node = self.nodes.get(source, {})
                frontend_clients.append(RingFile(
                    file_path=source,
                    file_type=node.get("type", "component"),
                    ring=-1,
                    reason=f"Triggers workflow {workflow_type}",
                ))
                frontend_paths.add(source)

        # Calculate confidence
        confidence = self._calculate_workflow_confidence(ring_0, ring_1, ring_2)

        return FeatureBoundary(
            feature_name=workflow_type,
            confidence=confidence,
            ring_0=ring_0,
            ring_1=ring_1,
            ring_2=ring_2,
            frontend_clients=frontend_clients,
            summary=summary,
        )

    def _calculate_workflow_confidence(
        self,
        ring_0: List[RingFile],
        ring_1: List[RingFile],
        ring_2: List[RingFile]
    ) -> float:
        """
        Calculate confidence score for workflow boundary.

        High confidence if:
        - Has command file (orchestration entry point)
        - Has backend handler (API integration)
        - Has agents (execution layer)
        - Has frontend trigger (user interface)
        """
        _ = ring_2  # Reserved for future use

        score = 0.0

        # Check for command file
        if any(f.file_type == "command" for f in ring_0):
            score += 0.3

        # Check for backend handler
        if any(f.file_type == "router" for f in ring_0):
            score += 0.3

        # Check for agents
        if any(f.file_type == "agent" for f in ring_1):
            score += 0.2

        # Check for frontend trigger
        if any(f.file_type == "component" for f in ring_0):
            score += 0.2

        return min(1.0, score)

    def _get_type_breakdown(self, files: List[RingFile]) -> Dict[str, int]:
        """Count files by type."""
        counts: Dict[str, int] = defaultdict(int)
        for f in files:
            counts[f.file_type] += 1
        return dict(counts)

    def _calculate_boundary_confidence(
        self,
        ring_0: List[RingFile],
        ring_1: List[RingFile],
        ring_2: List[RingFile]
    ) -> float:
        """
        Calculate confidence score for the boundary.

        High confidence if:
        - Has routers (user-facing entry points)
        - Has services (business logic)
        - Has tasks (background processing)
        - Clear ring structure (more Ring 0 than Ring 1)
        """
        # Suppress unused argument warning - ring_2 reserved for future use
        _ = ring_2

        score = 0.5  # Base score

        # Check for routers
        has_router = any(f.file_type == "router" for f in ring_0)
        if has_router:
            score += 0.15

        # Check for services
        has_service = any(f.file_type == "service" for f in ring_0)
        if has_service:
            score += 0.15

        # Check for tasks
        has_task = any(f.file_type == "task" for f in ring_0)
        if has_task:
            score += 0.1

        # Ring structure quality (Ring 0 should have most files)
        if ring_0 and len(ring_0) >= len(ring_1):
            score += 0.1

        return min(score, 1.0)
