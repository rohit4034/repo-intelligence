"""Per-user, per-project chat history with bounded context and serialized turns."""
from datetime import datetime, timezone
import re
import time
import uuid

from fastapi import HTTPException
from sqlalchemy import Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from . import storage
from .retrieval import answer


class ConversationRow(storage.Base):
    __tablename__ = 'chat_conversations'
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    title: Mapped[str] = mapped_column(String(120), default='New conversation')
    created_at: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[int] = mapped_column(Integer)
    turns: Mapped[int] = mapped_column(Integer, default=0)
    lease_id: Mapped[str] = mapped_column(String(32), default='')
    lease_until: Mapped[int] = mapped_column(Integer, default=0)
    snapshot_at: Mapped[str] = mapped_column(String(64), default='')


class ChatMessageRow(storage.Base):
    __tablename__ = 'chat_messages'
    __table_args__ = (UniqueConstraint('conversation_id','sequence'),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True)
    conversation_id: Mapped[str] = mapped_column(String(32), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(Integer)
    request_id: Mapped[str] = mapped_column(String(64), index=True, default='')
    payload: Mapped[dict] = mapped_column(storage.json_type(), default=dict)


def _iso(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


def _public(row):
    return dict(id=row.id, project_id=row.project_id, title=row.title, turns=row.turns,
                created_at=_iso(row.created_at), updated_at=_iso(row.updated_at), snapshot_at=row.snapshot_at)


def _owned(session, project_id, user_id, conversation_id):
    row = session.get(ConversationRow, conversation_id)
    if not row or row.project_id != project_id or row.user_id != user_id:
        raise HTTPException(404, 'Conversation not found.')
    return row


def create_conversation(project_id, user_id):
    with storage.session_scope() as session:
        if not session.get(storage.ProjectRow, project_id):
            raise HTTPException(404, 'Project not found.')
        row = ConversationRow(id=uuid.uuid4().hex, project_id=project_id, user_id=user_id,
                              created_at=int(time.time()), updated_at=int(time.time()), title='New conversation')
        session.add(row)
        session.commit()
        return _public(row)


def list_conversations(project_id, user_id):
    with storage.session_scope() as session:
        return [_public(row) for row in session.query(ConversationRow).filter_by(project_id=project_id, user_id=user_id)
                .order_by(ConversationRow.updated_at.desc(), ConversationRow.id.desc()).limit(100).all()]


def conversation_history(project_id, user_id, conversation_id, before=None):
    with storage.session_scope() as session:
        row = _owned(session, project_id, user_id, conversation_id)
        query = session.query(ChatMessageRow).filter_by(conversation_id=row.id)
        if before is not None:
            query = query.filter(ChatMessageRow.sequence < before)
        messages = query.order_by(ChatMessageRow.sequence.desc()).limit(101).all()
        more = len(messages) > 100
        messages = list(reversed(messages[:100]))
        return dict(conversation=_public(row), messages=[dict(id=m.id, sequence=m.sequence, role=m.role,
                    text=m.text, created_at=_iso(m.created_at), response=m.payload if m.role == 'assistant' else None)
                    for m in messages], has_more=more, next_before=messages[0].sequence if more else None)


def chat_turn(artifact, user_id, message, model_id=None, conversation_id=None, request_id=None):
    if not conversation_id:
        conversation_id = create_conversation(artifact.project_id, user_id)['id']
    request_id = request_id or uuid.uuid4().hex
    lease = uuid.uuid4().hex
    with storage.session_scope() as session:
        storage.lock_writes(session)
        row = _owned(session, artifact.project_id, user_id, conversation_id)
        existing = session.query(ChatMessageRow).filter_by(conversation_id=row.id, request_id=request_id, role='assistant').first()
        if existing:
            original = session.query(ChatMessageRow).filter_by(conversation_id=row.id, request_id=request_id, role='user').first()
            if original and original.text != message:
                raise HTTPException(409, 'This request ID was already used for a different question.')
            return existing.payload
        if row.lease_until > int(time.time()):
            raise HTTPException(409, 'A reply is already being generated in this conversation. Wait for it or start a new conversation.')
        row.lease_id, row.lease_until = lease, int(time.time())+100
        history_rows = session.query(ChatMessageRow).filter_by(conversation_id=row.id).order_by(ChatMessageRow.sequence.desc()).limit(12).all()
        history, remaining = [], 8000
        for item in history_rows:
            text = item.text[:min(1600, remaining)]
            if not text:
                break
            remaining -= len(text)
            history.append(dict(role=item.role, content=text))
        history.reverse()
        old_snapshot = row.snapshot_at
        session.commit()
    try:
        result = answer(artifact, message, model_id=model_id, conversation_history=history)
        result.update(conversation_id=conversation_id, request_id=request_id, context_messages=len(history))
        if old_snapshot and old_snapshot != artifact.created_at.isoformat():
            result.setdefault('warnings', []).append('The repository snapshot changed. This reply uses current source evidence; earlier messages describe their original snapshot.')
        with storage.session_scope() as session:
            storage.lock_writes(session)
            row = _owned(session, artifact.project_id, user_id, conversation_id)
            if row.lease_id != lease or not session.get(storage.ProjectRow, artifact.project_id):
                raise HTTPException(409, 'The conversation or project changed while generating this reply. Reload before continuing.')
            now = int(time.time())
            session.add_all([
                ChatMessageRow(id=uuid.uuid4().hex, project_id=artifact.project_id, conversation_id=row.id,
                    sequence=row.turns*2, role='user', text=message, created_at=now, request_id=request_id, payload={}),
                ChatMessageRow(id=uuid.uuid4().hex, project_id=artifact.project_id, conversation_id=row.id,
                    sequence=row.turns*2+1, role='assistant', text=result['answer'], created_at=now, request_id=request_id, payload=result)])
            row.turns += 1
            row.updated_at, row.snapshot_at = now, artifact.created_at.isoformat()
            row.lease_id, row.lease_until = '', 0
            if row.title == 'New conversation':
                row.title = re.sub(r'\s+', ' ', message).strip()[:120]
            session.commit()
        return result
    finally:
        with storage.session_scope() as session:
            row = session.get(ConversationRow, conversation_id)
            if row and row.lease_id == lease:
                row.lease_id, row.lease_until = '', 0
                session.commit()
