from __future__ import annotations

from pathlib import Path

import pytest

from deployone.builds.git import GitError, clone


@pytest.mark.parametrize(
    ("url", "branch", "sha"),
    [
        ("file:///etc", "main", None),
        ("https://x/r.git", "--upload-pack=evil", None),
        ("https://x/r.git", "main", "not-a-sha"),
        ("ssh://x/r", "main", None),
    ],
)
async def test_refused_before_git_runs(
    tmp_path: Path, url: str, branch: str, sha: str | None
) -> None:
    with pytest.raises(GitError):
        await clone(url, branch, tmp_path / "src", sha=sha, token=None, timeout_s=5)
