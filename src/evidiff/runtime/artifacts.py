"""Artifact store with immutable writes, content hashing, and manifest tracking."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.runtime.paths import is_within


class ArtifactManifest(BaseModel):
    """Entry in the artifact manifest."""

    artifact_id: str
    schema_version: str = "1.0.0"
    content_hash: str
    artifact_type: str
    writer_tool: str = ""
    parent_artifact_ids: list[str] = Field(default_factory=list)
    path: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class ArtifactManifestFile(BaseModel):
    """Full manifest file content."""

    version: str = "1.0.0"
    artifacts: dict[str, ArtifactManifest] = Field(default_factory=dict)


class ArtifactStore:
    """Immutable artifact store with content-addressed writes.

    Rules:
    - Artifacts are immutable after write; corrections create new artifact IDs.
    - Artifact IDs include a content hash prefix.
    - Writes use temp-file + atomic rename.
    - Path validation resolves symlinks and rejects escapes.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self._manifest = ArtifactManifestFile()
        self._manifest_path = self.root / "manifest.json"
        if self._manifest_path.exists():
            self._load_manifest()

    def _load_manifest(self) -> None:
        data = json.loads(self._manifest_path.read_text())
        self._manifest = ArtifactManifestFile(**data)

    def _save_manifest(self) -> None:
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=str(self.root), suffix=".tmp", prefix="manifest_"
        )
        try:
            with os.fdopen(tmp_fd, "w") as f:
                f.write(self._manifest.model_dump_json(indent=2))
            os.replace(tmp_path, str(self._manifest_path))
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    def _compute_hash(self, data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()[:16]

    def _validate_path(self, relative_path: str) -> Path:
        """Validate that a path doesn't escape the artifact root."""
        # Check the raw path first (before resolution) for symlinks
        raw_path = self.root / relative_path
        if raw_path.is_symlink():
            raise ValueError(f"Symlink not allowed: {relative_path}")

        target = raw_path.resolve()
        if not is_within(target, self.root):
            raise ValueError(
                f"Path escape detected: {relative_path} resolves outside artifact root"
            )
        return target

    def write(
        self,
        artifact_id: str,
        data: bytes,
        artifact_type: str = "unknown",
        writer_tool: str = "",
        parent_artifact_ids: list[str] | None = None,
        filename: str | None = None,
    ) -> ArtifactManifest:
        """Write an artifact immutably. Raises ValueError if artifact_id already exists."""
        if artifact_id in self._manifest.artifacts:
            raise ValueError(f"Artifact already exists (immutable): {artifact_id}")

        content_hash = self._compute_hash(data)

        if filename:
            relative_path = f"{artifact_type}/{filename}"
        else:
            relative_path = f"{artifact_type}/{artifact_id}.json"

        target = self._validate_path(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)

        # Atomic write: temp file + rename
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=str(target.parent), suffix=".tmp", prefix="artifact_"
        )
        try:
            with os.fdopen(tmp_fd, "wb") as f:
                f.write(data)
            os.replace(tmp_path, str(target))
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

        entry = ArtifactManifest(
            artifact_id=artifact_id,
            content_hash=content_hash,
            artifact_type=artifact_type,
            writer_tool=writer_tool,
            parent_artifact_ids=parent_artifact_ids or [],
            path=relative_path,
        )
        self._manifest.artifacts[artifact_id] = entry
        self._save_manifest()

        return entry

    def write_json(
        self,
        artifact_id: str,
        data: Any,
        artifact_type: str = "unknown",
        writer_tool: str = "",
        parent_artifact_ids: list[str] | None = None,
        filename: str | None = None,
    ) -> ArtifactManifest:
        """Write JSON-serializable data as an artifact."""
        json_bytes = json.dumps(data, indent=2, default=str).encode()
        return self.write(
            artifact_id, json_bytes, artifact_type, writer_tool,
            parent_artifact_ids, filename,
        )

    def write_model(
        self,
        artifact_id: str,
        model: Any,
        artifact_type: str = "unknown",
        writer_tool: str = "",
        parent_artifact_ids: list[str] | None = None,
        filename: str | None = None,
    ) -> ArtifactManifest:
        """Write a Pydantic model as an artifact."""
        json_bytes = model.model_dump_json(indent=2).encode()
        return self.write(
            artifact_id, json_bytes, artifact_type, writer_tool,
            parent_artifact_ids, filename,
        )

    def read(self, artifact_id: str) -> bytes:
        """Read artifact content by ID."""
        if artifact_id not in self._manifest.artifacts:
            raise KeyError(f"Artifact not found: {artifact_id}")
        entry = self._manifest.artifacts[artifact_id]
        path = self.root / entry.path
        return path.read_bytes()

    def read_json(self, artifact_id: str) -> Any:
        """Read artifact content as parsed JSON."""
        return json.loads(self.read(artifact_id))

    def resolve(self, artifact_id: str) -> Path:
        """Resolve artifact ID to filesystem path. Raises KeyError if missing."""
        if artifact_id not in self._manifest.artifacts:
            raise KeyError(f"Artifact not found: {artifact_id}")
        entry = self._manifest.artifacts[artifact_id]
        path = self.root / entry.path
        if not path.exists():
            raise FileNotFoundError(f"Artifact file missing: {entry.path}")
        return path

    def exists(self, artifact_id: str) -> bool:
        """Check if an artifact exists."""
        return artifact_id in self._manifest.artifacts

    def get_manifest(self) -> ArtifactManifestFile:
        """Return the full manifest."""
        return self._manifest

    def list_artifacts(self, artifact_type: str | None = None) -> list[ArtifactManifest]:
        """List all artifacts, optionally filtered by type."""
        artifacts = list(self._manifest.artifacts.values())
        if artifact_type:
            artifacts = [a for a in artifacts if a.artifact_type == artifact_type]
        return artifacts
