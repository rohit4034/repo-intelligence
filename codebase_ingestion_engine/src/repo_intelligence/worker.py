from __future__ import annotations

import time
import logging
from typing import Optional

from .repositories import analyze_repository
from .settings import get_settings
from .storage import ArtifactStore, JobStore
from .retrieval import index_project


logger = logging.getLogger(__name__)


def process_job(job_id: str, claimed: bool = False) -> dict:
    jobs = JobStore()
    job = jobs.get(job_id) if claimed else jobs.claim(job_id)
    if not job:
        return {}
    jobs.mark_running(job_id, "Cloning and analyzing repository", 20)
    try:
        from .github_connection import job_token
        token = job_token(job_id)
        artifact = analyze_repository(job["repo_path"], job["project_id"], **({'access_token': token} if token else {}))
        if jobs.get(job_id)['status'] != 'running':
            return {}
        jobs.mark_running(job_id, "Persisting graph artifacts", 80)
        if not ArtifactStore().save(artifact, job_id=job_id):
            return {}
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
        # Source ingestion is complete. Indexing can take minutes on larger repos;
        # expose the usable project now while semantic search prepares separately.
        jobs.mark_succeeded(job_id, result)
        try:
            index_project(artifact)
        except Exception as error:
            logger.error('semantic_index_failed job_id=%s error_type=%s', job_id, type(error).__name__)
            from .operations import record_event
            record_event('semantic_index_failed', job_id, error_type=type(error).__name__)
        return result
    except Exception as exc:
        message = str(exc) if isinstance(exc, ValueError) else 'The import failed unexpectedly. Retry or contact a workspace administrator.'
        jobs.mark_failed(job_id, message)
        logger.error('ingestion_failed job_id=%s error_type=%s', job_id, type(exc).__name__)
        from .operations import record_event
        record_event('ingestion_failed', job_id, error_type=type(exc).__name__)
        return {}


def run_worker(once: bool = False, poll_seconds: Optional[float] = None) -> None:
    settings = get_settings()
    poll_seconds = settings.worker_poll_seconds if poll_seconds is None else poll_seconds
    jobs = JobStore()
    while True:
        jobs.recover_interrupted()
        job = jobs.claim_next()
        if job:
            process_job(job["id"], claimed=True)
            if once:
                return
        elif once:
            return
        else:
            time.sleep(poll_seconds)
