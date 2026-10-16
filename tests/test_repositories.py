from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import subprocess

import pytest

from repo_intelligence.repositories import analyze_repository, github_url


@pytest.mark.parametrize("url", [
    "http://github.com/owner/repo", "https://example.com/owner/repo",
    "https://github.com@127.0.0.1/owner/repo", "https://user:secret@github.com/owner/repo",
    "https://github.com/owner/repo/tree/main", "https://github.com/owner/repo?x=1",
    "/home/opc/projects", "https://github.com/owner/..", "https://github.com/owner/repo#main",
])
def test_rejects_non_repository_urls(url):
    with pytest.raises(ValueError):
        github_url(url)


def test_normalizes_github_url():
    assert github_url(" https://github.com/owner/repo.git/ ") == "https://github.com/owner/repo"


def test_public_clone_is_isolated_and_checkout_removed():
    artifact = SimpleNamespace(repo_path="")
    with patch("repo_intelligence.repositories.subprocess.run") as clone, patch(
        "repo_intelligence.repositories.RepositoryAnalyzer"
    ) as analyzer:
        analyzer.return_value.analyze.return_value = artifact
        result = analyze_repository("https://github.com/owner/repo")
        args, kwargs = clone.call_args
        assert args[0][-2] == "https://github.com/owner/repo.git"
        assert "--depth" in args[0]
        assert "http.followRedirects=false" in args[0]
        assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
        assert "GITHUB_TOKEN" not in kwargs["env"]
        assert kwargs["timeout"] == 120
        assert not Path(args[0][-1]).parent.exists()
        assert result.repo_path == "https://github.com/owner/repo"


@pytest.mark.parametrize("error", [
    subprocess.CalledProcessError(128, "git", stderr="sensitive internal details"),
    subprocess.TimeoutExpired("git", 120),
])
def test_clone_failures_are_actionable_and_sanitized(error):
    with patch("repo_intelligence.repositories.subprocess.run", side_effect=error):
        with pytest.raises(ValueError) as exc:
            analyze_repository("https://github.com/owner/repo")
        assert "sensitive" not in str(exc.value)
