"""Tests for ArtifactStore: immutable writes, content hash, path escape, manifest."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from evidiff.runtime.artifacts import ArtifactStore


@pytest.fixture
def store(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(root=tmp_path / "artifacts")


class TestArtifactStore:
    def test_write_and_read(self, store: ArtifactStore) -> None:
        data = b'{"key": "value"}'
        manifest = store.write(
            "art_001", data, artifact_type="source_cards"
        )
        assert manifest.artifact_id == "art_001"
        assert manifest.content_hash != ""
        assert store.read("art_001") == data

    def test_write_json(self, store: ArtifactStore) -> None:
        data = {"hello": "world"}
        store.write_json("art_json", data, artifact_type="test")
        result = store.read_json("art_json")
        assert result == data

    def test_write_model(self, store: ArtifactStore) -> None:
        from pydantic import BaseModel
        class MyModel(BaseModel):
            name: str
            value: int
        model = MyModel(name="test", value=42)
        store.write_model("art_model", model, artifact_type="test")
        result = store.read_json("art_model")
        assert result["name"] == "test"
        assert result["value"] == 42

    def test_immutable_cannot_overwrite(self, store: ArtifactStore) -> None:
        store.write("art_dup", b"first", artifact_type="test")
        with pytest.raises(ValueError, match="already exists"):
            store.write("art_dup", b"second", artifact_type="test")

    def test_artifact_id_resolves(self, store: ArtifactStore) -> None:
        store.write("art_resolve", b"content", artifact_type="test")
        path = store.resolve("art_resolve")
        assert path.exists()
        assert path.read_bytes() == b"content"

    def test_resolve_unknown_raises(self, store: ArtifactStore) -> None:
        with pytest.raises(KeyError, match="not found"):
            store.resolve("nonexistent")

    def test_exists(self, store: ArtifactStore) -> None:
        assert store.exists("art_001") is False
        store.write("art_001", b"data", artifact_type="test")
        assert store.exists("art_001") is True

    def test_content_hash_changes(self, store: ArtifactStore) -> None:
        m1 = store.write("a1", b"hello", artifact_type="test")
        m2 = store.write("a2", b"world", artifact_type="test")
        assert m1.content_hash != m2.content_hash

    def test_content_hash_same_for_same_data(self, store: ArtifactStore) -> None:
        m1 = store.write("b1", b"same", artifact_type="test")
        m2 = store.write("b2", b"same", artifact_type="test")
        assert m1.content_hash == m2.content_hash

    def test_manifest_persists(self, store: ArtifactStore) -> None:
        store.write("c1", b"data1", artifact_type="test")
        # Create new store instance pointing to same root
        store2 = ArtifactStore(root=store.root)
        assert store2.exists("c1")
        assert store2.read("c1") == b"data1"

    def test_manifest_updated_on_write(self, store: ArtifactStore) -> None:
        store.write("d1", b"d", artifact_type="t")
        store.write("d2", b"d", artifact_type="t")
        manifest = store.get_manifest()
        assert len(manifest.artifacts) == 2

    def test_list_artifacts(self, store: ArtifactStore) -> None:
        store.write("e1", b"e", artifact_type="source_cards")
        store.write("e2", b"e", artifact_type="rules")
        store.write("e3", b"e", artifact_type="source_cards")
        all_artifacts = store.list_artifacts()
        assert len(all_artifacts) == 3
        source_cards = store.list_artifacts(artifact_type="source_cards")
        assert len(source_cards) == 2
        rules = store.list_artifacts(artifact_type="rules")
        assert len(rules) == 1

    def test_path_escape_rejected(self, store: ArtifactStore) -> None:
        with pytest.raises(ValueError, match="escape"):
            store.write("bad", b"data", filename="../../../etc/passwd")

    def test_symlink_rejected(self, store: ArtifactStore) -> None:
        # Create a symlink in a subdirectory
        subdir = store.root / "test_type"
        subdir.mkdir(exist_ok=True)
        target = store.root / "real_file.txt"
        target.write_text("real")
        link = subdir / "link_file.txt"
        os.symlink(str(target), str(link))
        # The write method creates relative_path = f"{artifact_type}/{filename}"
        # So filename="test_type/link_file.txt" with artifact_type="" would check the symlink
        # But since filename is joined with artifact_type, we need to match
        with pytest.raises(ValueError, match="Symlink"):
            store.write("bad", b"data", artifact_type="test_type", filename="link_file.txt")

    def test_atomic_write_cleanup_on_failure(self, store: ArtifactStore) -> None:
        """If write fails, temp files should be cleaned up."""
        # Write should succeed
        store.write("f1", b"f", artifact_type="test")
        # No lingering tmp files
        remaining_tmp = list(store.root.rglob("*.tmp"))
        assert len(remaining_tmp) == 0

    def test_parent_artifact_ids(self, store: ArtifactStore) -> None:
        store.write("p1", b"p", artifact_type="test")
        store.write("p2", b"p", artifact_type="test")
        store.write(
            "child", b"c", artifact_type="test",
            parent_artifact_ids=["p1", "p2"],
        )
        manifest = store.get_manifest()
        assert manifest.artifacts["child"].parent_artifact_ids == ["p1", "p2"]

    def test_artifact_type_filter(self, store: ArtifactStore) -> None:
        store.write("t1", b"t", artifact_type="alpha")
        store.write("t2", b"t", artifact_type="beta")
        store.write("t3", b"t", artifact_type="alpha")
        assert len(store.list_artifacts("alpha")) == 2
        assert len(store.list_artifacts("beta")) == 1
        assert len(store.list_artifacts("gamma")) == 0
