"""Redacted operational events and database backup/restore verification."""
from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import uuid

from sqlalchemy import Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column
from . import storage


class OperationalEventRow(storage.Base):
    __tablename__ = 'operational_events'
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(40))
    reference: Mapped[str] = mapped_column(String(64))
    route: Mapped[str] = mapped_column(String(160))
    error_type: Mapped[str] = mapped_column(String(80))


def record_event(kind, reference, route='', error_type=''):
    try:
        with storage.session_scope() as session:
            session.add(OperationalEventRow(id=uuid.uuid4().hex, created_at=int(time.time()),
                kind=kind, reference=reference, route=route[:160], error_type=error_type[:80]))
            session.query(OperationalEventRow).filter(OperationalEventRow.created_at < int(time.time()) - 30*86400).delete()
            session.commit()
    except Exception:
        logging.getLogger(__name__).error('operational_event_persist_failed kind=%s reference=%s', kind, reference)


def status():
    from .github_connection import configured
    from .settings import get_settings
    storage.JobStore().recover_interrupted()
    with storage.session_scope() as session:
        session.execute(text('SELECT 1'))
        recent = session.query(OperationalEventRow).order_by(OperationalEventRow.created_at.desc()).limit(30).all()
        counts = {state: session.query(storage.JobRow).filter_by(status=state).count()
                  for state in ('queued', 'running', 'succeeded', 'failed')}
    return {'database': 'ok', 'ingestion_mode': get_settings().ingestion_mode,
            'jobs': counts, 'github_configured': configured(),
            'events': [{key: getattr(row, key) for key in ('id', 'created_at', 'kind', 'reference', 'route', 'error_type')} for row in recent],
            'note': 'Events are retained for 30 days. External uptime alerts and off-host backups must be configured separately.'}


def _sqlite_path(database_url):
    from sqlalchemy.engine import make_url
    url = make_url(database_url)
    if url.get_backend_name() != 'sqlite' or not url.database or url.database == ':memory:':
        raise ValueError('This backup command supports file-backed SQLite. Use pg_dump/pg_restore for PostgreSQL.')
    return Path(url.database).resolve()


def _connect_readonly(path):
    return sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)


def _fingerprint(connection):
    checks = connection.execute('PRAGMA integrity_check').fetchall()
    if checks != [('ok',)]:
        raise ValueError('Database integrity check failed.')
    counts = {}
    digest = hashlib.sha256()
    # Iterdump covers schema, rows, indexes and triggers. Values are hashed, never logged.
    for statement in connection.iterdump():
        digest.update(statement.encode())
        digest.update(b'\n')
    for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        quoted = '"' + name.replace('"', '""') + '"'
        counts[name] = connection.execute('SELECT count(*) FROM ' + quoted).fetchone()[0]
    return {'sha256_logical': digest.hexdigest(), 'table_counts': counts}


def verify_backup(path):
    """Restore into an isolated temporary database, compare every table and logical dump."""
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError('Backup does not exist.')
    with tempfile.TemporaryDirectory(prefix='repo-restore-drill-') as directory:
        restored = Path(directory) / 'restored.sqlite'
        descriptor = os.open(restored, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        with _connect_readonly(path) as source, sqlite3.connect(restored) as target:
            expected = _fingerprint(source)
            source.backup(target)
            actual = _fingerprint(target)
        if expected != actual:
            raise ValueError('Restored database does not match the backup.')
    return {'integrity': 'ok', 'restore_verified': True, **expected}


def backup_database(database_url, destination):
    source_path, destination = _sqlite_path(database_url), Path(destination).resolve()
    if not source_path.is_file():
        raise ValueError('Source database does not exist.')
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(descriptor)
    try:
        with _connect_readonly(source_path) as source, sqlite3.connect(destination) as target:
            source.backup(target)
        result = verify_backup(destination)
        # A durable backup is only reported after data is flushed to disk.
        with destination.open('rb') as handle:
            os.fsync(handle.fileno())
        return {'backup': str(destination), **result}
    except Exception:
        destination.unlink(missing_ok=True)
        raise
