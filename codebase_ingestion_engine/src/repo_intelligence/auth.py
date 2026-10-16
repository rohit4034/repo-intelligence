from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from .storage import Base, session_scope
from .mailer import send_verification_email
from .settings import get_settings

COOKIE = 'repo_intelligence_session'
SESSION_SECONDS = 7 * 24 * 3600
router = APIRouter(prefix='/auth', tags=['accounts'])


class UserRow(Base):
    __tablename__ = 'users'
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)


class SessionRow(Base):
    __tablename__ = 'user_sessions'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False)


class VerifiedEmailRow(Base):
    __tablename__ = 'verified_emails'
    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    verified_at: Mapped[int] = mapped_column(Integer, nullable=False)


class VerificationRow(Base):
    __tablename__ = 'email_verifications'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False)


class AttemptRow(Base):
    __tablename__ = 'auth_attempts'
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    reset_at: Mapped[int] = mapped_column(Integer, nullable=False)


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=12, max_length=128)

    @field_validator('email')
    @classmethod
    def email_address(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value):
            raise ValueError('Enter a valid email address')
        return value


class EmailRequest(BaseModel):
    email: str = Field(max_length=254)
    _email = field_validator('email')(Credentials.email_address.__func__)


class VerifyRequest(BaseModel):
    token: str = Field(min_length=40, max_length=100)


class RoleChange(BaseModel):
    role: Literal['admin', 'member', 'viewer']


def lock_accounts(session):
    if session.bind.dialect.name == 'sqlite':
        session.execute(text('BEGIN IMMEDIATE'))
    else:
        session.execute(text('SELECT pg_advisory_xact_lock(92741365)'))


def public_user(user):
    return {'id': user.id, 'email': user.email, 'role': user.role}


def password_hash(password: str, salt=None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600_000).hex()
    return f'{salt}${digest}'


def check_password(password, stored):
    salt = stored.split('$', 1)[0]
    return hmac.compare_digest(password_hash(password, salt), stored)


def current_user(request: Request):
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    with session_scope() as session:
        row = session.get(SessionRow, hashlib.sha256(token.encode()).hexdigest())
        if row is None or row.expires_at <= int(time.time()):
            return None
        user = session.get(UserRow, row.user_id)
        enabled = get_settings().email_verification_enabled
        return public_user(user) if user and user.role != 'pending' and (not enabled or session.get(VerifiedEmailRow, user.id)) else None


def start_session(session, user, response):
    token = secrets.token_urlsafe(32)
    session.add(SessionRow(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user.id,
                           expires_at=int(time.time()) + SESSION_SECONDS))
    # The frontend proxy forwards Set-Cookie; no Domain attribute means the cookie
    # belongs to the frontend hostname and is never exposed to JavaScript.
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, secure=True,
                        samesite='lax', path='/')


DUMMY_HASH = password_hash('dummy-password', '00' * 16)


def rate_limit(email):
    key = hashlib.sha256(email.encode()).hexdigest()
    with session_scope() as session:
        lock_accounts(session)
        row = session.get(AttemptRow, key)
        now = int(time.time())
        if row is None:
            session.add(AttemptRow(key=key, count=1, reset_at=now + 900))
        elif row.reset_at <= now:
            row.count, row.reset_at = 1, now + 900
        elif row.count >= 10:
            raise HTTPException(429, 'Too many attempts. Try again in 15 minutes.')
        else:
            row.count += 1
        session.commit()


@router.get('/status')
def auth_status():
    with session_scope() as session:
        return {'first_account': session.query(UserRow).filter(UserRow.role == 'admin').first() is None,
                'email_verification_required': get_settings().email_verification_enabled}



def issue_verification(session, user):
    token = secrets.token_urlsafe(32)
    session.query(VerificationRow).filter_by(user_id=user.id).delete()
    session.add(VerificationRow(token_hash=hashlib.sha256(token.encode()).hexdigest(),
                                user_id=user.id, expires_at=int(time.time()) + 1800))
    return token


@router.post('/signup', status_code=201)
def signup(credentials: Credentials, response: Response):
    rate_limit(credentials.email)
    encoded = password_hash(credentials.password)
    verify = get_settings().email_verification_enabled
    with session_scope() as session:
        lock_accounts(session)
        if session.query(UserRow).filter_by(email=credentials.email).first():
            raise HTTPException(409, 'An account with that email already exists. Sign in or resend the verification email.')
        first = session.query(UserRow).filter(UserRow.role == 'admin').first() is None
        role = 'pending' if verify else ('admin' if first else 'member')
        user = UserRow(id=uuid.uuid4().hex, email=credentials.email, password_hash=encoded, role=role)
        session.add(user)
        if verify:
            token = issue_verification(session, user)
        else:
            start_session(session, user, response)
        session.commit()
        result = public_user(user)
    if not verify:
        return {**result, 'verification_required': False}
    send_verification_email(credentials.email, token)
    return {'verification_required': True, 'email': credentials.email}


@router.post('/resend-verification')
def resend_verification(credentials: EmailRequest):
    if not get_settings().email_verification_enabled:
        raise HTTPException(400, 'Email verification is currently disabled. You can sign in directly.')
    rate_limit(credentials.email)
    with session_scope() as session:
        lock_accounts(session)
        user = session.query(UserRow).filter_by(email=credentials.email).first()
        token = None
        if user and not session.get(VerifiedEmailRow, user.id):
            token = issue_verification(session, user)
        session.commit()
    if token:
        send_verification_email(credentials.email, token)
    return {'message': 'If verification is needed, a new link has been sent. Check your inbox.'}


@router.post('/verify-email')
def verify_email(credentials: VerifyRequest, response: Response):
    with session_scope() as session:
        lock_accounts(session)
        row = session.get(VerificationRow, hashlib.sha256(credentials.token.encode()).hexdigest())
        if not row or row.expires_at <= int(time.time()):
            raise HTTPException(400, 'This link has expired or has already been used. Request a new verification email.')
        user = session.get(UserRow, row.user_id)
        if not user or session.get(VerifiedEmailRow, user.id):
            raise HTTPException(400, 'This verification link is no longer valid.')
        if user.role == 'pending':
            user.role = 'admin' if session.query(UserRow).filter(UserRow.role == 'admin').first() is None else 'member'
        session.add(VerifiedEmailRow(user_id=user.id, verified_at=int(time.time())))
        session.delete(row)
        start_session(session, user, response)
        session.commit()
        return public_user(user)


@router.post('/signin')
def signin(credentials: Credentials, response: Response):
    rate_limit(credentials.email)
    with session_scope() as session:
        lock_accounts(session)
        user = session.query(UserRow).filter_by(email=credentials.email).first()
        # Do the same hash work when the email doesn't exist.
        stored = user.password_hash if user else DUMMY_HASH
        valid = check_password(credentials.password, stored)
        if user is None or not valid:
            raise HTTPException(401, 'Email or password is incorrect.')
        if get_settings().email_verification_enabled and not session.get(VerifiedEmailRow, user.id):
            raise HTTPException(403, 'Please verify your email before signing in. You can resend the verification link below.')
        if user.role == 'pending':
            # A registration made before the flag was disabled can sign in directly.
            user.role = 'admin' if session.query(UserRow).filter(UserRow.role == 'admin').first() is None else 'member'
        start_session(session, user, response)
        session.commit()
        return public_user(user)


@router.get('/me')
def me(request: Request):
    user = current_user(request)
    if not user:
        raise HTTPException(401, 'Please sign in.')
    return user


@router.post('/signout')
def signout(request: Request, response: Response):
    token = request.cookies.get(COOKIE, '')
    with session_scope() as session:
        session.query(SessionRow).filter_by(token_hash=hashlib.sha256(token.encode()).hexdigest()).delete()
        session.commit()
    response.delete_cookie(COOKIE, path='/', secure=True, httponly=True, samesite='lax')
    return {'ok': True}


@router.get('/users')
def users(request: Request):
    require_admin(request)
    with session_scope() as session:
        return [public_user(user) for user in session.query(UserRow).filter(UserRow.role != 'pending').order_by(UserRow.email).all()]


def require_admin(request):
    user = current_user(request)
    if not user or user['role'] != 'admin':
        raise HTTPException(403, 'Administrator access required.')


@router.patch('/users/{user_id}')
def change_role(user_id: str, change: RoleChange, request: Request):
    require_admin(request)
    actor = current_user(request)
    with session_scope() as session:
        lock_accounts(session)
        if session.get(UserRow, actor['id']).role != 'admin':
            raise HTTPException(403, 'Administrator access required.')
        user = session.get(UserRow, user_id)
        if not user or user.role == 'pending':
            raise HTTPException(404, 'Active user not found.')
        if user.role == 'admin' and change.role != 'admin' and session.query(UserRow).filter_by(role='admin').count() <= 1:
            raise HTTPException(409, 'At least one administrator is required.')
        user.role = change.role
        session.commit()
        return public_user(user)
