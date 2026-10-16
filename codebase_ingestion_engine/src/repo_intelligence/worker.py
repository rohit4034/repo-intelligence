from __future__ import annotations

import time
from typing import Optional

from .repositories import analyze_repository
from .settings import get_settings
from .storage import ArtifactStore, JobStore
from .retrieval import index_project


def process_job(job_id: str) -> dict:
    jobs = JobStore()
    job = jobs.get(job_id)
    if not job:
        raise KeyError(f"Job not found: {job_id}")
    jobs.mark_running(job_id, "Cloning and analyzing repository", 20)
    try:
        artifact = analyze_repository(job["repo_path"], job["project_id"])
        jobs.mark_running(job_id, "Persisting graph artifacts", 80)
        ArtifactStore().save(artifact)
        jobs.mark_running(job_id, "Building NVIDIA semantic search index", 90)
        index_project(artifact)
        result = {
            "project_id": artifact.project_id,
            "name": artifact.repo_name,
            "stats": {
                "files": len(artifact.files),
                "functions": len(artifact.functions),
                "nodes": len(artifact.nodes),
                "edges": len(artifact.edges),
                "quality_findings": len(artifact.quality_findings),
            },
        }
        jobs.mark_succeeded(job_id, result)
        return result
    except Exception as exc:
        jobs.mark_failed(job_id, str(exc))
        raise


def run_worker(once: bool = False, poll_seconds: Optional[float] = None) -> None:
    settings = get_settings()
    poll_seconds = settings.worker_poll_seconds if poll_seconds is None else poll_seconds
    jobs = JobStore()
    while True:
        job = jobs.claim_next()
        if job:
            process_job(job["id"])
        elif once:
            return
        else:
            time.sleep(poll_seconds)
