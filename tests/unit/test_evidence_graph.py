"""Tests for EvidenceGraph: typed nodes, edges, path validation."""

from __future__ import annotations

import pytest

from evidiff.runtime.evidence_graph import (
    EdgeType,
    EvidenceGraph,
    GraphNode,
)


def _make_graph_with_full_path() -> EvidenceGraph:
    """Build a graph with a complete evidence path:
    SourceCard -> MigrationClaim -> MigrationRule -> UsageMatch -> PatchHunkPlan
    """
    g = EvidenceGraph()
    g.add_node(GraphNode(id="src_1", kind="source_card", label="migration_guide.md"))
    g.add_node(GraphNode(id="claim_1", kind="claim", label="charge renamed"))
    g.add_node(GraphNode(id="rule_1", kind="rule", label="charge->create"))
    g.add_node(GraphNode(id="usage_1", kind="usage_match", label="app/payments.py:charge"))
    g.add_node(GraphNode(id="hunk_1", kind="patch_hunk_plan", label="hunk plan 1"))

    g.add_edge("src_1", "claim_1", EdgeType.SUPPORTS)
    g.add_edge("claim_1", "rule_1", EdgeType.SUPPORTS)
    g.add_edge("rule_1", "usage_1", EdgeType.MATCHES)
    g.add_edge("usage_1", "hunk_1", EdgeType.PLANS)

    return g


class TestEvidenceGraphBasics:
    def test_empty_graph(self) -> None:
        g = EvidenceGraph()
        assert g.node_count() == 0
        assert g.edge_count() == 0

    def test_add_node(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="n1", kind="source_card", label="test"))
        assert g.node_count() == 1
        assert g.get_node("n1").label == "test"

    def test_duplicate_node_rejected(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="n1", kind="source_card"))
        with pytest.raises(ValueError, match="Duplicate node"):
            g.add_node(GraphNode(id="n1", kind="source_card"))

    def test_add_edge(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="n1", kind="source_card"))
        g.add_node(GraphNode(id="n2", kind="claim"))
        edge = g.add_edge("n1", "n2", EdgeType.SUPPORTS)
        assert g.edge_count() == 1
        assert edge.source_id == "n1"
        assert edge.target_id == "n2"

    def test_edge_source_not_found(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="n1", kind="source_card"))
        with pytest.raises(ValueError, match="Source node not found"):
            g.add_edge("nonexistent", "n1", EdgeType.SUPPORTS)

    def test_edge_target_not_found(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="n1", kind="source_card"))
        with pytest.raises(ValueError, match="Target node not found"):
            g.add_edge("n1", "nonexistent", EdgeType.SUPPORTS)

    def test_nodes_by_kind(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="s1", kind="source_card"))
        g.add_node(GraphNode(id="s2", kind="source_card"))
        g.add_node(GraphNode(id="r1", kind="rule"))
        assert len(g.nodes_by_kind("source_card")) == 2
        assert len(g.nodes_by_kind("rule")) == 1
        assert len(g.nodes_by_kind("claim")) == 0


class TestEvidenceGraphPathValidation:
    def test_valid_complete_path(self) -> None:
        g = _make_graph_with_full_path()
        valid, path = g.validate_patch_evidence_path("hunk_1")
        assert valid is True
        assert len(path) == 1
        assert "source_card" in path[0]
        assert "patch_hunk_plan" in path[0]

    def test_missing_source_card(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="hunk_1", kind="patch_hunk_plan"))
        valid, path = g.validate_patch_evidence_path("hunk_1")
        assert valid is False
        assert "No source cards" in path[0]

    def test_incomplete_path_no_rule(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="src_1", kind="source_card"))
        g.add_node(GraphNode(id="claim_1", kind="claim"))
        g.add_node(GraphNode(id="hunk_1", kind="patch_hunk_plan"))
        g.add_edge("src_1", "claim_1", EdgeType.SUPPORTS)
        g.add_edge("claim_1", "hunk_1", EdgeType.PLANS)  # Missing rule and usage
        valid, path = g.validate_patch_evidence_path("hunk_1")
        assert valid is False

    def test_not_a_patch_hunk_plan(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="src_1", kind="source_card"))
        valid, path = g.validate_patch_evidence_path("src_1")
        assert valid is False
        assert "not a patch_hunk_plan" in path[0]

    def test_nonexistent_node(self) -> None:
        g = EvidenceGraph()
        valid, path = g.validate_patch_evidence_path("nonexistent")
        assert valid is False

    def test_partial_path_no_usage_match(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="src_1", kind="source_card"))
        g.add_node(GraphNode(id="claim_1", kind="claim"))
        g.add_node(GraphNode(id="rule_1", kind="rule"))
        g.add_node(GraphNode(id="hunk_1", kind="patch_hunk_plan"))
        g.add_edge("src_1", "claim_1", EdgeType.SUPPORTS)
        g.add_edge("claim_1", "rule_1", EdgeType.SUPPORTS)
        g.add_edge("rule_1", "hunk_1", EdgeType.PLANS)  # Missing usage_match
        valid, _ = g.validate_patch_evidence_path("hunk_1")
        assert valid is False


class TestEvidenceGraphCoverage:
    def test_empty_coverage(self) -> None:
        g = EvidenceGraph()
        assert g.compute_evidence_coverage([]) == 1.0

    def test_full_coverage(self) -> None:
        g = _make_graph_with_full_path()
        assert g.compute_evidence_coverage(["hunk_1"]) == 1.0

    def test_partial_coverage(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="src_1", kind="source_card"))
        g.add_node(GraphNode(id="claim_1", kind="claim"))
        g.add_node(GraphNode(id="rule_1", kind="rule"))
        g.add_node(GraphNode(id="usage_1", kind="usage_match"))
        g.add_node(GraphNode(id="hunk_valid", kind="patch_hunk_plan"))
        g.add_node(GraphNode(id="hunk_invalid", kind="patch_hunk_plan"))
        g.add_edge("src_1", "claim_1", EdgeType.SUPPORTS)
        g.add_edge("claim_1", "rule_1", EdgeType.SUPPORTS)
        g.add_edge("rule_1", "usage_1", EdgeType.MATCHES)
        g.add_edge("usage_1", "hunk_valid", EdgeType.PLANS)
        # hunk_invalid has no incoming edges from usage
        assert g.compute_evidence_coverage(["hunk_valid", "hunk_invalid"]) == 0.5


class TestEvidenceGraphFindEdges:
    def test_get_edges_from(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="n1", kind="source_card"))
        g.add_node(GraphNode(id="n2", kind="claim"))
        g.add_node(GraphNode(id="n3", kind="claim"))
        g.add_edge("n1", "n2", EdgeType.SUPPORTS)
        g.add_edge("n1", "n3", EdgeType.SUPPORTS)
        edges = g.get_edges_from("n1")
        assert len(edges) == 2

    def test_get_edges_from_filtered(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="n1", kind="rule"))
        g.add_node(GraphNode(id="n2", kind="usage_match"))
        g.add_node(GraphNode(id="n3", kind="patch_hunk_plan"))
        g.add_edge("n1", "n2", EdgeType.MATCHES)
        g.add_edge("n2", "n3", EdgeType.PLANS)
        matches = g.get_edges_from("n1", EdgeType.MATCHES)
        assert len(matches) == 1
        plans = g.get_edges_from("n1", EdgeType.PLANS)
        assert len(plans) == 0

    def test_get_edges_to(self) -> None:
        g = EvidenceGraph()
        g.add_node(GraphNode(id="n1", kind="source_card"))
        g.add_node(GraphNode(id="n2", kind="claim"))
        g.add_edge("n1", "n2", EdgeType.SUPPORTS)
        edges = g.get_edges_to("n2")
        assert len(edges) == 1
        assert edges[0].source_id == "n1"


class TestEvidenceGraphSerialization:
    def test_to_dict(self) -> None:
        g = _make_graph_with_full_path()
        d = g.to_dict()
        assert "nodes" in d
        assert "edges" in d
        assert len(d["nodes"]) == 5
        assert len(d["edges"]) == 4
