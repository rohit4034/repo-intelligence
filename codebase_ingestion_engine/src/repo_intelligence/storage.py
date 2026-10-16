from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Any, Optional

import uuid

from sqlalchemy import DateTime, Float, Integer, String, Text, create_engine, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.types import JSON

from .models import IngestionArtifact
from .settings import get_settings


settings = get_settings()
engine = create_engine(settings.database_url, future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)


def json_type() -> Any:
    return JSONB() if settings.database_url.startswith("postgres") else JSON()


class Base(DeclarativeBase):
    pass


class ProjectRow(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    repo_path: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="ready")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    artifact: Mapped[dict[str, Any]] = mapped_column(json_type(), nullable=False)


class JobRow(Base):
    __tablename__ = "ingestion_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    repo_path: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(40), index=True, default="queued")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(Text, default="Queued")
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    result: Mapped[dict[str, Any]] = mapped_column(json_type(), nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class FileRow(Base):
    __tablename__ = "project_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(40), nullable=False)
    lines: Mapped[int] = mapped_column(Integer, default=0)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(json_type(), nullable=False, default=dict)


class SymbolRow(Base):
    __tablename__ = "project_symbols"

    id: Mapped[str] = mapped_column(String(512), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    line_start: Mapped[int] = mapped_column(Integer, default=1)
    line_end: Mapped[int] = mapped_column(Integer, default=1)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(json_type(), nullable=False, default=dict)


class GraphNodeRow(Base):
    __tablename__ = "graph_nodes"

    id: Mapped[str] = mapped_column(String(512), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    type: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(json_type(), nullable=False, default=dict)


class GraphEdgeRow(Base):
    __tablename__ = "graph_edges"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    type: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    source: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
    target: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(json_type(), nullable=False, default=dict)


class FindingRow(Base):
    __tablename__ = "quality_findings"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    type: Mapped[str] = mapped_column(String(60), nullable=False)
    severity: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    line: Mapped[int] = mapped_column(Integer, default=1)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(json_type(), nullable=False, default=dict)


class ChunkRow(Base):
    """Code chunks table prepared for pgvector-backed retrieval.

    The embedding column is added by migrations/sql/init_pgvector.sql for Postgres.
    SQLite keeps this table usable for local smoke tests without vector search.
    """

    __tablename__ = "code_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    symbol_id: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(json_type(), nullable=False, default=dict)


def init_db() -> None:
    Base.metadata.create_all(bind=engine)


def session_scope() -> Session:
    init_db()
    return SessionLocal()


def lock_writes(session):
    """Serialize project lifecycle changes across SQLite and Postgres workers."""
    if session.bind.dialect.name == 'sqlite':
        session.execute(text('BEGIN IMMEDIATE'))
    else:
        session.execute(text('SELECT pg_advisory_xact_lock(92741365)'))


class ArtifactStore:
    def save(self, artifact: IngestionArtifact, job_id: Optional[str] = None) -> bool:
        with session_scope() as session:
            lock_writes(session)
            if job_id:
                job = session.get(JobRow, job_id)
                if not job or job.status != 'running':
                    return False
            row = session.get(ProjectRow, artifact.project_id)
            payload = artifact.model_dump(mode="json")
            if row:
                row.repo_path = artifact.repo_path
                row.status = "ready"
                row.artifact = payload
            else:
                session.add(
                    ProjectRow(
                        id=artifact.project_id,
                        name=artifact.repo_name,
                        repo_path=artifact.repo_path,
                        status="ready",
                        artifact=payload,
                    )
                )
            session.query(ChunkRow).filter(ChunkRow.project_id == artifact.project_id).delete()
            session.query(FileRow).filter(FileRow.project_id == artifact.project_id).delete()
            session.query(SymbolRow).filter(SymbolRow.project_id == artifact.project_id).delete()
            session.query(GraphNodeRow).filter(GraphNodeRow.project_id == artifact.project_id).delete()
            session.query(GraphEdgeRow).filter(GraphEdgeRow.project_id == artifact.project_id).delete()
            session.query(FindingRow).filter(FindingRow.project_id == artifact.project_id).delete()
            for file in artifact.files:
                session.add(
                    FileRow(
                        project_id=artifact.project_id,
                        path=file.path,
                        language=file.language,
                        lines=file.lines,
                        metadata_json=file.model_dump(mode="json"),
                    )
                )
            for fn in artifact.functions:
                session.add(
                    SymbolRow(
                        id=f"{artifact.project_id}:{fn.id}",
                        project_id=artifact.project_id,
                        name=fn.qualified_name,
                        kind=fn.kind,
                        file_path=fn.file_path,
                        line_start=fn.line_start,
                        line_end=fn.line_end,
                        metadata_json=fn.model_dump(mode="json"),
                    )
                )
                session.add(
                    ChunkRow(
                        project_id=artifact.project_id,
                        symbol_id=fn.id,
                        file_path=fn.file_path,
                        content=fn.code,
                        metadata_json={
                            "name": fn.qualified_name,
                            "line_start": fn.line_start,
                            "line_end": fn.line_end,
                            "kind": fn.kind,
                        },
                    )
                )
            for node in artifact.nodes:
                session.add(
                    GraphNodeRow(
                        id=f"{artifact.project_id}:{node.id}",
                        project_id=artifact.project_id,
                        type=node.type,
                        name=node.name,
                        metadata_json=node.model_dump(mode="json"),
                    )
                )
            for edge in artifact.edges:
                session.add(
                    GraphEdgeRow(
                        id=f"{artifact.project_id}:{edge.id}",
                        project_id=artifact.project_id,
                        type=edge.type,
                        source=edge.source,
                        target=edge.target,
                        confidence=edge.confidence,
                        metadata_json=edge.model_dump(mode="json"),
                    )
                )
            for finding in artifact.quality_findings:
                session.add(
                    FindingRow(
                        id=f"{artifact.project_id}:{finding.id}",
                        project_id=artifact.project_id,
                        type=finding.type,
                        severity=finding.severity,
                        title=finding.title,
                        file_path=finding.file_path,
                        line=finding.line,
                        metadata_json=finding.model_dump(mode="json"),
                    )
                )
            session.commit()
            return True

    def list_projects(self) -> list[dict[str, Any]]:
        from .tech_stack import detect_tech_stack
        with session_scope() as session:
            rows = session.query(ProjectRow).order_by(ProjectRow.updated_at.desc()).all()
            return [
                {
                    "id": row.id,
                    "name": row.name,
                    "repo_path": row.repo_path,
                    "status": row.status,
                    "created_at": row.created_at.isoformat(),
                    "updated_at": row.updated_at.isoformat(),
                    "stats": self._stats(row.artifact),
                    "languages": sorted({file.get("language", "unknown") for file in row.artifact.get("files", [])}),
                    "tech_stack": detect_tech_stack(row.artifact),
                    "analysis_warnings": row.artifact.get('analysis_warnings', []),
                }
                for row in rows
            ]

    def get(self, project_id: str) -> Optional[IngestionArtifact]:
        with session_scope() as session:
            row = session.get(ProjectRow, project_id)
            if not row:
                return None
            artifact = dict(row.artifact)
            if "diagrams" not in artifact:
                mermaid = artifact.get("architecture_mermaid", "flowchart LR")
                artifact["diagrams"] = {
                    "flowchart": mermaid,
                    "architecture": mermaid,
                    "c4": "C4Container\n  title Repository containers",
                }
            return IngestionArtifact.model_validate(artifact)

    def _stats(self, artifact: dict[str, Any]) -> dict[str, int]:
        return {
            "files": len(artifact.get("files", [])),
            "functions": len(artifact.get("functions", [])),
            "nodes": len(artifact.get("nodes", [])),
            "edges": len(artifact.get("edges", [])),
            "quality_findings": len(artifact.get("quality_findings", [])),
        }


class JobStore:
    def create(self, repo_path: str, project_id: Optional[str] = None, github_user_id: Optional[str] = None) -> dict[str, Any]:
        project_id = project_id or uuid.uuid4().hex[:16]
        job_id = uuid.uuid4().hex
        with session_scope() as session:
            lock_writes(session)
            row = JobRow(
                id=job_id,
                project_id=project_id,
                repo_path=repo_path,
                status="queued",
                progress=0,
                message="Queued for ingestion",
                result={},
            )
            session.add(row)
            if github_user_id:
                from .github_connection import GitHubJobRow
                session.add(GitHubJobRow(job_id=job_id, user_id=github_user_id))
            session.commit()
            return self._job_payload(row)

    def get(self, job_id: str) -> Optional[dict[str, Any]]:
        with session_scope() as session:
            row = session.get(JobRow, job_id)
            return self._job_payload(row) if row else None

    def list(self, limit: int = 25) -> list[dict[str, Any]]:
        with session_scope() as session:
            rows = session.query(JobRow).order_by(JobRow.created_at.desc()).limit(limit).all()
            return [self._job_payload(row) for row in rows]

    def claim_next(self) -> Optional[dict[str, Any]]:
        return self.claim()

    def claim(self, job_id: Optional[str] = None) -> Optional[dict[str, Any]]:
        with session_scope() as session:
            lock_writes(session)
            query = session.query(JobRow).filter(JobRow.status == "queued")
            if job_id:
                query = query.filter(JobRow.id == job_id)
            row = query.order_by(JobRow.created_at.asc()).first()
            if not row:
                return None
            row.status = "running"
            row.progress = 10
            row.message = "Analyzing repository"
            row.updated_at = datetime.now(timezone.utc)
            session.commit()
            return self._job_payload(row)

    def recover_interrupted(self) -> int:
        """Fail expired leases; retries are explicit so stale workers cannot race new attempts."""
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=get_settings().ingestion_stale_seconds)
        with session_scope() as session:
            lock_writes(session)
            rows = session.query(JobRow).filter(JobRow.status == 'running', JobRow.updated_at < cutoff).all()
            for row in rows:
                row.status, row.progress = 'failed', 100
                row.message = 'Import interrupted'
                row.error = 'This import stopped reporting progress. Retry the import.'
                row.updated_at = datetime.now(timezone.utc)
            session.commit()
            return len(rows)

    def retry(self, job_id: str) -> dict[str, Any]:
        # A new ID fences old workers from updating the new attempt.
        from .github_connection import GitHubJobRow
        with session_scope() as session:
            lock_writes(session)
            old = session.get(JobRow, job_id)
            if old is None:
                raise KeyError(job_id)
            if old.status != 'failed':
                raise ValueError('Only failed imports can be retried.')
            newer = session.query(JobRow).filter(JobRow.project_id == old.project_id,
                JobRow.id != old.id, JobRow.created_at > old.created_at).first()
            if newer:
                raise ValueError('A newer import exists for this project. Open that import instead.')
            row = JobRow(id=uuid.uuid4().hex, project_id=old.project_id, repo_path=old.repo_path,
                         status='queued', message='Queued for retry', progress=0, result={})
            session.add(row)
            connection = session.get(GitHubJobRow, job_id)
            if connection:
                session.add(GitHubJobRow(job_id=row.id, user_id=connection.user_id))
            session.commit()
            return self._job_payload(row)

    def mark_running(self, job_id: str, message: str = "Running", progress: int = 25) -> None:
        self._update(job_id, status="running", message=message, progress=progress)

    def mark_succeeded(self, job_id: str, result: dict[str, Any]) -> None:
        self._update(job_id, status="succeeded", message="Ingestion complete", progress=100, result=result)

    def mark_failed(self, job_id: str, error: str) -> None:
        self._update(job_id, status="failed", message="Ingestion failed", progress=100, error=error)

    def _update(self, job_id: str, **values: Any) -> None:
        with session_scope() as session:
            row = session.get(JobRow, job_id)
            if not row:
                return
            if row.status != 'running':
                return
            for key, value in values.items():
                setattr(row, key, value)
            row.updated_at = datetime.now(timezone.utc)
            session.commit()

    def _job_payload(self, row: JobRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "project_id": row.project_id,
            "repo_path": row.repo_path,
            "status": row.status,
            "progress": row.progress,
            "message": row.message,
            "error": row.error,
            "result": row.result,
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
        }
