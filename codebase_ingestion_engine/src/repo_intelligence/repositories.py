from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional
from urllib.parse import urlsplit

from .analyzer import RepositoryAnalyzer
from .models import IngestionArtifact


def github_url(value: str) -> str:
    """Accept only an HTTPS GitHub repository root, without credentials or refs."""
    value = value.strip()
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.netloc.lower() != "github.com" or parsed.query or parsed.fragment:
        raise ValueError("Enter a GitHub repository URL: https://github.com/owner/repository")
    parts = parsed.path.rstrip("/").split("/")
    if len(parts) != 3:
        raise ValueError("Use the repository URL, without /tree, /blob, or other paths")
    owner, repo = parts[1:]
    repo = repo.removesuffix(".git")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", owner) or not re.fullmatch(r"[A-Za-z0-9_.-]+", repo) or repo in {".", ".."}:
        raise ValueError("Invalid GitHub repository owner or name")
    return f"https://github.com/{owner}/{repo}"


def analyze_repository(source: str, project_id: Optional[str] = None, access_token: Optional[str] = None) -> IngestionArtifact:
    # Local source support remains for CLI jobs created before GitHub import.
    if not source.startswith("https://"):
        return RepositoryAnalyzer().analyze(source, project_id)
    url = github_url(source)
    project_id = project_id or hashlib.sha256(url.lower().encode()).hexdigest()[:16]
    with TemporaryDirectory(prefix="repo-intelligence-") as directory:
        root = Path(directory) / url.rsplit("/", 1)[1]
        # Isolate git from host credentials, config, hooks and interactive prompts.
        env = {key: os.environ[key] for key in ("PATH", "LANG", "SSL_CERT_FILE", "SSL_CERT_DIR") if key in os.environ}
        env.update(HOME=directory, XDG_CONFIG_HOME=directory, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        if access_token:
            askpass = Path(directory) / 'askpass'
            askpass.write_text('#!/bin/sh\ncase "$1" in\n*Username*) printf "%s\\n" "x-access-token" ;;\n*) printf "%s\\n" "$REPO_GITHUB_TOKEN" ;;\nesac\n')
            askpass.chmod(0o700)
            env.update(GIT_ASKPASS=str(askpass), REPO_GITHUB_TOKEN=access_token)
        try:
            subprocess.run(
                ["git", "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null",
                 "-c", "http.followRedirects=false", "clone", "--depth", "1", "--single-branch",
                 "--no-tags", "--", url + ".git", str(root)],
                env=env, capture_output=True, text=True, timeout=120, check=True,
            )
        except subprocess.TimeoutExpired:
            raise ValueError("GitHub clone timed out. Try a smaller repository.") from None
        except subprocess.CalledProcessError:
            raise ValueError("Could not clone this GitHub repository. Check the URL, connection, and repository permissions.") from None
        artifact = RepositoryAnalyzer().analyze(root, project_id)
        artifact.repo_path = url
        return artifact
