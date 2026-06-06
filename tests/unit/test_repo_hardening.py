"""Regression coverage for repository containment and git errors."""

from __future__ import annotations

from pathlib import Path

import pytest

from evidiff.tools.repo import GitDiffInput, ReadFilesInput, git_diff, read_files


@pytest.mark.asyncio
async def test_read_files_rejects_absolute_path_escape(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="escapes repository root"):
        await read_files(ReadFilesInput(repo_root=str(tmp_path), file_paths=["/etc/hosts"]))


@pytest.mark.asyncio
async def test_git_diff_surfaces_non_git_repository(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="Unable to read git diff"):
        await git_diff(GitDiffInput(repo_root=str(tmp_path)))
