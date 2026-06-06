"""Evidence graph with typed nodes, edges, and path validation.

Invariant:
  For every automatic PatchHunk:
    exists path SourceCard -> MigrationClaim -> MigrationRule -> UsageMatch
    -> PatchHunkPlan -> PatchHunk -> VerificationResult

This module enforces that invariant.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel



class EdgeType(str, Enum):
    """Edge types in the evidence graph."""

    SUPPORTS = "supports"       # source/claim supports a rule
    MATCHES = "matches"         # rule matches repo usage
    PLANS = "plans"             # usage/rule produces patch hunk plan
    CHANGES = "changes"         # patch hunk modifies usage
    VERIFIES = "verifies"       # test/check verifies hunk or rule
    REVIEWS = "reviews"         # reviewer accepts or challenges verification
    CHALLENGES = "challenges"   # review finding challenges evidence


class GraphNode(BaseModel):
    """A node in the evidence graph."""

    id: str
    kind: str  # "source_card", "claim", "rule", "usage_match", "patch_hunk_plan", "hunk", "verification"
    label: str = ""
    data: Any = None


class GraphEdge(BaseModel):
    """An edge in the evidence graph."""

    id: str
    source_id: str
    target_id: str
    edge_type: EdgeType


class EvidenceGraph:
    """Typed evidence graph with path validation.

    Tracks the evidence chain:
      SourceCard -> MigrationClaim -> MigrationRule -> UsageMatch
      -> PatchHunkPlan -> PatchHunk -> VerificationResult
    """

    def __init__(self) -> None:
        self._nodes: dict[str, GraphNode] = {}
        self._edges: dict[str, GraphEdge] = {}
        self._by_kind: dict[str, list[str]] = {}
        self._edge_counter = 0

    def _new_edge_id(self) -> str:
        self._edge_counter += 1
        return f"edge_{self._edge_counter:04d}"

    def add_node(self, node: GraphNode) -> None:
        """Add a node. Raises ValueError on duplicate ID."""
        if node.id in self._nodes:
            raise ValueError(f"Duplicate node ID: {node.id}")
        self._nodes[node.id] = node
        self._by_kind.setdefault(node.kind, []).append(node.id)

    def add_edge(
        self, source_id: str, target_id: str, edge_type: EdgeType
    ) -> GraphEdge:
        """Add an edge. Raises ValueError if source/target not found."""
        if source_id not in self._nodes:
            raise ValueError(f"Source node not found: {source_id}")
        if target_id not in self._nodes:
            raise ValueError(f"Target node not found: {target_id}")
        edge = GraphEdge(
            id=self._new_edge_id(),
            source_id=source_id,
            target_id=target_id,
            edge_type=edge_type,
        )
        self._edges[edge.id] = edge
        return edge

    def get_node(self, node_id: str) -> GraphNode | None:
        return self._nodes.get(node_id)

    def get_edges_from(self, node_id: str, edge_type: EdgeType | None = None) -> list[GraphEdge]:
        """Get all edges originating from a node."""
        result = []
        for edge in self._edges.values():
            if edge.source_id == node_id:
                if edge_type is None or edge.edge_type == edge_type:
                    result.append(edge)
        return result

    def get_edges_to(self, node_id: str, edge_type: EdgeType | None = None) -> list[GraphEdge]:
        """Get all edges targeting a node."""
        result = []
        for edge in self._edges.values():
            if edge.target_id == node_id:
                if edge_type is None or edge.edge_type == edge_type:
                    result.append(edge)
        return result

    def nodes_by_kind(self, kind: str) -> list[GraphNode]:
        """Get all nodes of a given kind."""
        ids = self._by_kind.get(kind, [])
        return [self._nodes[nid] for nid in ids if nid in self._nodes]

    def all_nodes(self) -> list[GraphNode]:
        return list(self._nodes.values())

    def all_edges(self) -> list[GraphEdge]:
        return list(self._edges.values())

    def node_count(self) -> int:
        return len(self._nodes)

    def edge_count(self) -> int:
        return len(self._edges)

    def _find_paths(
        self,
        start_id: str,
        end_kind: str,
        allowed_edge_types: list[EdgeType],
        visited: set[str] | None = None,
        max_depth: int = 10,
    ) -> list[list[str]]:
        """Find all paths from start_id to any node of end_kind."""
        if visited is None:
            visited = set()
        if start_id in visited:
            return []
        if max_depth <= 0:
            return []

        visited.add(start_id)
        paths = []

        node = self._nodes.get(start_id)
        if node and node.kind == end_kind:
            paths.append([start_id])

        for edge in self.get_edges_from(start_id):
            if edge.edge_type in allowed_edge_types:
                sub_paths = self._find_paths(
                    edge.target_id, end_kind, allowed_edge_types,
                    visited.copy(), max_depth - 1,
                )
                for sp in sub_paths:
                    paths.append([start_id] + sp)

        return paths

    def validate_patch_evidence_path(self, patch_hunk_plan_id: str) -> tuple[bool, list[str]]:
        """Validate the source-to-plan portion of an evidence path."""
        return self._validate_path_to_target(
            patch_hunk_plan_id,
            "patch_hunk_plan",
            ["source_card", "claim", "rule", "usage_match", "patch_hunk_plan"],
        )

    def validate_applied_patch_evidence_path(
        self, patch_hunk_id: str
    ) -> tuple[bool, list[str]]:
        """Validate a complete source-to-verification path through an applied hunk."""
        node = self._nodes.get(patch_hunk_id)
        if not node or node.kind != "patch_hunk":
            return False, [f"Node {patch_hunk_id} is not a patch_hunk"]

        required = [
            "source_card",
            "claim",
            "rule",
            "usage_match",
            "patch_hunk_plan",
            "patch_hunk",
        ]
        required_edges = [
            EdgeType.SUPPORTS,
            EdgeType.SUPPORTS,
            EdgeType.MATCHES,
            EdgeType.PLANS,
            EdgeType.CHANGES,
        ]
        for source in self.nodes_by_kind("source_card"):
            path = self._find_exact_kind_path(
                source.id, patch_hunk_id, required, required_edges
            )
            if not path:
                continue
            for edge in self.get_edges_from(patch_hunk_id, EdgeType.VERIFIES):
                verification = self.get_node(edge.target_id)
                data = verification.data if verification else {}
                if (
                    verification
                    and verification.kind == "verification"
                    and isinstance(data, dict)
                    and data.get("passed") is True
                    and patch_hunk_id in data.get("affected_hunk_ids", [])
                ):
                    return True, [self._describe_path(path + [verification.id])]
        return False, [
            f"No complete evidence path from source_card through patch_hunk "
            f"{patch_hunk_id} to verification"
        ]

    def _validate_path_to_target(
        self,
        target_id: str,
        target_kind: str,
        required_kinds: list[str],
    ) -> tuple[bool, list[str]]:
        node = self._nodes.get(target_id)
        if not node or node.kind != target_kind:
            return False, [f"Node {target_id} is not a {target_kind}"]
        sources = self.nodes_by_kind("source_card")
        if not sources:
            return False, ["No source cards in graph"]
        for source in sources:
            path = self._find_exact_kind_path(source.id, target_id, required_kinds)
            if path:
                return True, [self._describe_path(path)]
        return False, [f"No complete evidence path from source_card to {target_kind} {target_id}"]

    def _describe_path(self, path: list[str]) -> str:
        return " -> ".join(
            f"{self._nodes[node_id].kind}:{self._nodes[node_id].label or node_id}"
            for node_id in path
        )

    def _find_exact_kind_path(
        self,
        start_id: str,
        end_id: str,
        required_kinds: list[str],
        required_edges: list[EdgeType] | None = None,
    ) -> list[str] | None:
        """Find a path whose node kinds match the required sequence exactly."""
        from collections import deque

        queue: deque[tuple[str, int, list[str]]] = deque([(start_id, 0, [start_id])])
        visited: set[tuple[str, int]] = set()
        while queue:
            node_id, index, path = queue.popleft()
            node = self._nodes.get(node_id)
            if node is None or index >= len(required_kinds) or node.kind != required_kinds[index]:
                continue
            if node_id == end_id and index == len(required_kinds) - 1:
                return path
            state = (node_id, index)
            if state in visited:
                continue
            visited.add(state)
            for edge in self.get_edges_from(node_id):
                if (
                    edge.target_id not in path
                    and (
                        required_edges is None
                        or index >= len(required_edges)
                        or edge.edge_type == required_edges[index]
                    )
                ):
                    queue.append((edge.target_id, index + 1, path + [edge.target_id]))
        return None

    def _find_path_with_kinds(
        self,
        start_id: str,
        end_id: str,
        required_kinds: list[str],
    ) -> list[str] | None:
        """Find a path from start to end that visits all required node kinds in order.

        Uses BFS with state tracking: (current_node_id, kinds_visited_index).
        """
        from collections import deque

        # State: (node_id, index into required_kinds)
        # Start: we haven't visited any required kinds yet (index=0)
        queue: deque[tuple[str, int, list[str]]] = deque()
        queue.append((start_id, 0, [start_id]))
        visited: set[tuple[str, int]] = set()

        while queue:
            current_id, kind_idx, path = queue.popleft()

            if current_id == end_id:
                # Check if we visited all required kinds
                if kind_idx >= len(required_kinds):
                    return path

            state = (current_id, kind_idx)
            if state in visited:
                continue
            visited.add(state)

            # Check if current node advances the kind index
            current_node = self._nodes.get(current_id)
            new_kind_idx = kind_idx
            if current_node and kind_idx < len(required_kinds):
                if current_node.kind == required_kinds[kind_idx]:
                    new_kind_idx = kind_idx + 1

            # Explore neighbors
            for edge in self.get_edges_from(current_id):
                if edge.target_id not in [p for p in path]:
                    queue.append(
                        (edge.target_id, new_kind_idx, path + [edge.target_id])
                    )

        return None

    def compute_evidence_coverage(self, patch_hunk_plan_ids: list[str]) -> float:
        """Compute fraction of patch hunk plans with complete evidence paths."""
        if not patch_hunk_plan_ids:
            return 1.0
        complete = 0
        for pid in patch_hunk_plan_ids:
            valid, _ = self.validate_patch_evidence_path(pid)
            if valid:
                complete += 1
        return complete / len(patch_hunk_plan_ids)

    def compute_applied_evidence_coverage(self, patch_hunk_ids: list[str]) -> float:
        """Compute fraction of applied hunks with a full path to verification."""
        if not patch_hunk_ids:
            return 0.0
        complete = sum(
            1 for hunk_id in patch_hunk_ids
            if self.validate_applied_patch_evidence_path(hunk_id)[0]
        )
        return complete / len(patch_hunk_ids)

    def to_dict(self) -> dict[str, Any]:
        """Serialize graph to a dictionary."""
        return {
            "nodes": [n.model_dump() for n in self._nodes.values()],
            "edges": [e.model_dump() for e in self._edges.values()],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EvidenceGraph:
        """Rehydrate a graph and validate all referenced node IDs."""
        graph = cls()
        for raw_node in data.get("nodes", []):
            graph.add_node(GraphNode(**raw_node))
        for raw_edge in data.get("edges", []):
            graph.add_edge(
                raw_edge["source_id"],
                raw_edge["target_id"],
                EdgeType(raw_edge["edge_type"]),
            )
        return graph
