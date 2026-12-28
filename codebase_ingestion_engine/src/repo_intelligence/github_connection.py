"""GitHub App user authorization, encrypted per-account tokens, and repository discovery."""
from __future__ import annotations

import base64
import hashlib
import secrets
import time
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import Integer, String, Text, inspect, text
from sqlalchemy.orm import Mapped, mapped_column

from . import storage
from .auth import COOKIE, current_user
from .settings import get_settings

router = APIRouter(prefix='/github', tags=['GitHub connection'])


class GitHubConnectionRow(storage.Base):
    __tablename__ = 'github_connections'
    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    github_id: Mapped[str] = mapped_column(String(32))
    login: Mapped[str] = mapped_column(String(100))
    access_token: Mapped[str] = mapped_column(Text)
    refresh_token: Mapped[str] = mapped_column(Text, default='')
    expires_at: Mapped[int] = mapped_column(Integer, default=0)
    refresh_expires_at: Mapped[int] = mapped_column(Integer, default=0)
    method: Mapped[str] = mapped_column(String(16), default='oauth')


class GitHubStateRow(storage.Base):
    __tablename__ = 'github_oauth_states'
    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    session_hash: Mapped[str] = mapped_column(String(64))
    verifier: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[int] = mapped_column(Integer)


class GitHubJobRow(storage.Base):
    __tablename__ = 'github_ingestion_credentials'
    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)


class CompleteRequest(BaseModel):
    code: str = Field(min_length=1, max_length=512, repr=False)
    state: str = Field(min_length=32, max_length=128, repr=False)


class PatRequest(BaseModel):
    token: str = Field(min_length=20, max_length=512, repr=False)


def cipher():
    settings = get_settings()
    try:
        return Fernet((settings.github_credentials_key or settings.ai_credentials_key).encode())
    except (ValueError, TypeError):
        raise HTTPException(503, 'GitHub credential storage is not configured.') from None


def ensure_columns():
    """Add columns introduced after first deploy to existing databases."""
    columns = {c['name'] for c in inspect(storage.engine).get_columns('github_connections')} \
        if inspect(storage.engine).has_table('github_connections') else set()
    if columns and 'method' not in columns:
        with storage.engine.begin() as conn:
            conn.execute(text("ALTER TABLE github_connections ADD COLUMN method VARCHAR(16) DEFAULT 'oauth'"))


def decrypt(value):
    try:
        return cipher().decrypt(value.encode()).decode()
    except InvalidToken:
        raise HTTPException(409, 'Reconnect GitHub: the saved credential is no longer readable.') from None


def callback_url():
    value = get_settings().public_app_url.rstrip('/')
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.query or parsed.fragment:
        raise HTTPException(503, 'GitHub requires a configured HTTPS application URL.')
    return value + '/app/github/callback'


def configured():
    settings = get_settings()
    return bool(settings.github_client_id and settings.github_client_secret)


def require_user(request):
    user = current_user(request)
    if not user:
        raise HTTPException(401, 'Please sign in.')
    return user


def github_request(method, path, token='', data=None, oauth=False):
    # Fixed hosts and no redirects: credentials cannot follow repository-controlled URLs.
    url = ('https://github.com/login/oauth/' if oauth else 'https://api.github.com/') + path
    headers = {'Accept': 'application/json' if oauth else 'application/vnd.github+json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    try:
        with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
            response = client.request(method, url, headers=headers, data=data)
        if response.status_code in {401, 403, 404}:
            raise HTTPException(409, 'GitHub access is unavailable. Reconnect or check the app installation and repository permissions.')
        response.raise_for_status()
        value = response.json()
        if isinstance(value, dict) and value.get('error'):
            raise HTTPException(409, 'GitHub authorization expired or was denied. Connect GitHub again.')
        return value
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, 'GitHub is unavailable. Try again shortly.') from None


def token_values(payload):
    if not isinstance(payload.get('access_token'), str) or not payload['access_token']:
        raise HTTPException(502, 'GitHub did not return an access token. Connect again.')
    now = int(time.time())
    encrypt = lambda value: cipher().encrypt(value.encode()).decode() if value else ''
    return dict(access_token=encrypt(payload['access_token']), refresh_token=encrypt(payload.get('refresh_token', '')),
                expires_at=now + int(payload['expires_in']) if payload.get('expires_in') else 0,
                refresh_expires_at=now + int(payload['refresh_token_expires_in']) if payload.get('refresh_token_expires_in') else 0)


def connection_token(user_id):
    with storage.session_scope() as session:
        # Serialize refreshes: GitHub refresh tokens are single use.
        storage.lock_writes(session)
        row = session.get(GitHubConnectionRow, user_id)
        if not row:
            raise HTTPException(409, 'Connect GitHub before importing a private repository.')
        if row.expires_at and row.expires_at <= int(time.time()) + 60:
            if not row.refresh_token or row.refresh_expires_at and row.refresh_expires_at <= int(time.time()):
                raise HTTPException(409, 'GitHub authorization expired. Connect GitHub again.')
            settings = get_settings()
            payload = github_request('POST', 'access_token', oauth=True, data={
                'client_id': settings.github_client_id, 'client_secret': settings.github_client_secret,
                'grant_type': 'refresh_token', 'refresh_token': decrypt(row.refresh_token)})
            for key, value in token_values(payload).items():
                setattr(row, key, value)
            session.commit()
        return decrypt(row.access_token)


def job_token(job_id):
    with storage.session_scope() as session:
        row = session.get(GitHubJobRow, job_id)
        user_id = row.user_id if row else None
    if user_id:
        try:
            return connection_token(user_id)
        except HTTPException as error:
            raise ValueError(error.detail) from None
    return None


def repository_access(repo_url, user_id):
    from .repositories import github_url
    path = github_url(repo_url).removeprefix('https://github.com/')
    value = github_request('GET', 'repos/' + path, connection_token(user_id))
    if value.get('permissions', {}).get('pull') is False:
        raise HTTPException(403, 'The GitHub connection cannot read this repository.')
    return value


@router.get('/status')
def status(request: Request):
    user = require_user(request)
    ensure_columns()
    ready = configured()
    try:
        cipher()
        callback_url()
    except HTTPException:
        ready = False
    with storage.session_scope() as session:
        row = session.get(GitHubConnectionRow, user['id'])
        return {'configured': ready, 'connected': row is not None,
                'login': row.login if row else None, 'install_url': get_settings().github_install_url,
                'method': (row.method or 'oauth') if row else None, 'pat_available': True,
                'shared_workspace': True}


@router.post('/connect')
def connect(request: Request):
    user = require_user(request)
    if not configured():
        raise HTTPException(503, 'A workspace administrator must configure the GitHub App first.')
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    settings = get_settings()
    redirect = callback_url()
    with storage.session_scope() as session:
        storage.lock_writes(session)
        session.query(GitHubStateRow).filter((GitHubStateRow.expires_at < int(time.time())) |
                                            (GitHubStateRow.user_id == user['id'])).delete()
        session.add(GitHubStateRow(state_hash=hashlib.sha256(state.encode()).hexdigest(), user_id=user['id'],
            session_hash=hashlib.sha256(request.cookies[COOKIE].encode()).hexdigest(),
            verifier=cipher().encrypt(verifier.encode()).decode(), expires_at=int(time.time()) + 600))
        session.commit()
    return {'authorization_url': 'https://github.com/login/oauth/authorize?' + urlencode({
        'client_id': settings.github_client_id, 'redirect_uri': redirect, 'state': state,
        'code_challenge': challenge, 'code_challenge_method': 'S256'})}


@router.post('/complete')
def complete(change: CompleteRequest, request: Request):
    user = require_user(request)
    digest = hashlib.sha256(change.state.encode()).hexdigest()
    with storage.session_scope() as session:
        storage.lock_writes(session)
        row = session.get(GitHubStateRow, digest)
        session_hash = hashlib.sha256(request.cookies[COOKIE].encode()).hexdigest()
        if not row or row.user_id != user['id'] or row.session_hash != session_hash or row.expires_at <= int(time.time()):
            raise HTTPException(400, 'GitHub authorization is invalid or expired. Connect again from Settings.')
        verifier = decrypt(row.verifier)
        session.delete(row)
        session.commit()
    settings = get_settings()
    payload = github_request('POST', 'access_token', oauth=True, data={
        'client_id': settings.github_client_id, 'client_secret': settings.github_client_secret,
        'code': change.code, 'redirect_uri': callback_url(), 'code_verifier': verifier})
    values = token_values(payload)
    profile = github_request('GET', 'user', payload['access_token'])
    with storage.session_scope() as session:
        storage.lock_writes(session)
        row = session.get(GitHubConnectionRow, user['id'])
        if row is None:
            row = GitHubConnectionRow(user_id=user['id'])
            session.add(row)
        row.github_id, row.login, row.method = str(profile['id']), profile['login'], 'oauth'
        for key, value in values.items():
            setattr(row, key, value)
        session.commit()
    return {'connected': True, 'login': profile['login']}


@router.post('/connect-pat')
def connect_pat(change: PatRequest, request: Request):
    """Connect with a fine-grained personal access token (Contents: read-only).

    Works without a registered GitHub App. The token is validated against
    GitHub, encrypted at rest, and never returned to the browser.
    """
    user = require_user(request)
    ensure_columns()
    token = change.token.strip()
    profile = github_request('GET', 'user', token)
    if not isinstance(profile, dict) or not profile.get('login'):
        raise HTTPException(409, 'GitHub did not accept that token. Check it and try again.')
    with storage.session_scope() as session:
        storage.lock_writes(session)
        row = session.get(GitHubConnectionRow, user['id'])
        if row is None:
            row = GitHubConnectionRow(user_id=user['id'])
            session.add(row)
        row.github_id, row.login, row.method = str(profile['id']), profile['login'], 'pat'
        row.access_token = cipher().encrypt(token.encode()).decode()
        row.refresh_token, row.expires_at, row.refresh_expires_at = '', 0, 0
        session.commit()
    return {'connected': True, 'login': profile['login'], 'method': 'pat'}


@router.get('/repositories')
def repositories(request: Request, page: int = 1):
    user = require_user(request)
    if page < 1 or page > 100:
        raise HTTPException(422, 'Invalid repository page.')
    values = github_request('GET', 'user/repos?' + urlencode({
        'sort': 'updated', 'per_page': 30, 'page': page}), connection_token(user['id']))
    return {'repositories': [{'id': str(row['id']), 'full_name': row['full_name'],
                             'url': 'https://github.com/' + row['full_name'], 'private': row['private'],
                             'description': (row.get('description') or '')[:300]} for row in values],
            'next_page': page + 1 if len(values) == 30 else None}


@router.delete('/connection')
def disconnect(request: Request):
    user = require_user(request)
    with storage.session_scope() as session:
        storage.lock_writes(session)
        session.query(GitHubConnectionRow).filter_by(user_id=user['id']).delete()
        session.query(GitHubStateRow).filter_by(user_id=user['id']).delete()
        session.commit()
    return {'connected': False, 'message': 'Connection removed. Revoke the app in GitHub Settings to remove its authorization. Imported workspace projects are retained.'}
