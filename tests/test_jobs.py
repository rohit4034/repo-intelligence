from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from pathlib import Path


def test_worker_processes_queued_job(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "jobs.db"
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text(
        """
def main():
    return helper()

def helper():
    return 1
""".strip(),
        encoding="utf-8",
    )

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")

    import repo_intelligence.settings as settings
    import repo_intelligence.storage as storage
    import repo_intelligence.worker as worker

    engine = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(storage, "engine", engine)
    monkeypatch.setattr(storage, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(settings.get_settings(), "nvidia_api_key", "")

    job_store = storage.JobStore()
    job = job_store.create(str(repo), project_id="queued")

    worker.process_job(job["id"])

    finished = job_store.get(job["id"])
    artifact = storage.ArtifactStore().get("queued")
    assert finished["status"] == "succeeded"
    assert finished["progress"] == 100
    assert artifact is not None
    assert len(artifact.functions) == 2
    from repo_intelligence.retrieval import index_status
    # Every future import attempts NVIDIA indexing, even if credentials are missing.
    assert index_status('queued')['status'] == 'error'
    assert 'NVIDIA' in index_status('queued')['error']
