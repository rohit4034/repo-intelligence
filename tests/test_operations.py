from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3

import pytest

from repo_intelligence import storage, worker
from repo_intelligence.operations import backup_database, verify_backup, record_event, status


def test_backup_restores_every_row_and_refuses_overwrite(tmp_path):
    source = tmp_path/'live.db'
    with sqlite3.connect(source) as connection:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('CREATE TABLE accounts (id INTEGER PRIMARY KEY, secret TEXT)')
        connection.execute('INSERT INTO accounts(secret) VALUES (?)', ('private-test-value',))
        connection.commit()
        target = tmp_path/'backup'/'snapshot.sqlite'
        result = backup_database('sqlite:///'+str(source), target)
        assert result['restore_verified'] and result['table_counts'] == {'accounts':1}
        assert target.stat().st_mode & 0o777 == 0o600
        assert 'private-test-value' not in str(result)
        assert verify_backup(target)['sha256_logical'] == result['sha256_logical']
        connection.execute('INSERT INTO accounts(secret) VALUES (?)', ('after-backup',))
        connection.commit()
        assert verify_backup(target)['table_counts']['accounts'] == 1
        assert connection.execute('SELECT count(*) FROM accounts').fetchone()[0] == 2
    with pytest.raises(FileExistsError):
        backup_database('sqlite:///'+str(source), target)
    with pytest.raises(ValueError, match='PostgreSQL'):
        backup_database('postgresql://localhost/example', tmp_path/'nope')


def test_failed_worker_does_not_stop_queue_and_once_processes_one_job(tmp_path, monkeypatch):
    bad = storage.JobStore().create('/missing')
    repo = tmp_path/'repo'
    repo.mkdir()
    (repo/'main.py').write_text('def main():\n    return 1\n')
    good = storage.JobStore().create(str(repo))
    monkeypatch.setattr(worker, 'index_project', lambda artifact:None)
    worker.run_worker(once=True)
    assert storage.JobStore().get(bad['id'])['status'] == 'failed'
    assert storage.JobStore().get(good['id'])['status'] == 'queued'
    worker.run_worker(once=True)
    assert storage.JobStore().get(good['id'])['status'] == 'succeeded'


def test_only_one_worker_can_claim_and_recovery_fences_old_attempts():
    jobs = storage.JobStore()
    job = jobs.create('/repo')
    with ThreadPoolExecutor(max_workers=4) as pool:
        claims = list(pool.map(lambda _: jobs.claim(job['id']), range(4)))
    assert len([claim for claim in claims if claim]) == 1
    with storage.session_scope() as session:
        session.get(storage.JobRow, job['id']).updated_at = datetime.now(timezone.utc)-timedelta(hours=2)
        session.commit()
    assert jobs.recover_interrupted() == 1
    retry = jobs.retry(job['id'])
    assert retry['id'] != job['id'] and retry['project_id'] == job['project_id']
    jobs.mark_succeeded(job['id'], {'invalid':True})
    assert jobs.get(job['id'])['status'] == 'failed'
    assert jobs.get(retry['id'])['status'] == 'queued'
    with pytest.raises(ValueError, match='newer import'):
        jobs.retry(job['id'])


def test_unknown_failure_is_redacted_and_reported(monkeypatch):
    jobs = storage.JobStore()
    job = jobs.create('/repo')
    def broken(*args, **kwargs):
        raise RuntimeError('password=secret-value')
    monkeypatch.setattr(worker, 'analyze_repository', broken)
    worker.process_job(job['id'])
    assert 'secret-value' not in str(jobs.get(job['id']))
    report = status()
    assert report['jobs']['failed'] == 1
    assert report['events'][0]['error_type'] == 'RuntimeError'
    assert 'secret-value' not in str(report)


def test_repository_is_available_before_slow_or_failed_semantic_indexing(tmp_path, monkeypatch):
    repo=tmp_path/'repo'
    repo.mkdir()
    (repo/'app.py').write_text('def main():\n    return 1\n')
    job=storage.JobStore().create(str(repo))
    def index(artifact):
        assert storage.JobStore().get(job['id'])['status']=='succeeded'
        assert storage.ArtifactStore().get(artifact.project_id) is not None
        raise RuntimeError('simulated embedding failure')
    monkeypatch.setattr(worker,'index_project',index)
    result=worker.process_job(job['id'])
    assert result['project_id']==job['project_id']
    assert storage.JobStore().get(job['id'])['status']=='succeeded'
    assert status()['events'][0]['kind']=='semantic_index_failed'
