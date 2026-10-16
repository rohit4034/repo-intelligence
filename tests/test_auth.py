from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from repo_intelligence import api, auth, storage
from repo_intelligence.auth import SessionRow, UserRow, VerificationRow, COOKIE


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(f'sqlite:///{tmp_path / "auth.db"}')
    monkeypatch.setattr(storage, 'engine', engine)
    monkeypatch.setattr(storage, 'SessionLocal', sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(api.settings, 'backend_api_key', 'internal-service-key')
    monkeypatch.setattr(api.settings, 'email_verification_enabled', True)
    storage.init_db()
    mailbox = {}
    monkeypatch.setattr(auth, 'send_verification_email', lambda email, token: mailbox.update({email: token}))
    with TestClient(api.app, base_url='https://testserver', headers={'X-Repo-Intelligence-Key': 'internal-service-key'}) as client:
        client.mailbox = mailbox
        yield client
    engine.dispose()


def register(client, email):
    return client.post('/auth/signup', json={'email': email, 'password': 'a-long-test-password'})


def signup(client, email):
    response = register(client, email)
    if response.status_code != 201:
        return response
    return client.post('/auth/verify-email', json={'token': client.mailbox[email.lower()]})


def test_signup_requires_verification_and_first_verified_account_is_admin(client):
    assert client.get('/auth/status').json()['first_account']
    assert register(client, 'first@example.com').status_code == 201
    assert client.get('/auth/me').status_code == 401
    assert client.post('/auth/signin', json={'email': 'first@example.com', 'password': 'a-long-test-password'}).status_code == 403
    assert client.get('/auth/status').json()['first_account']
    # An unverified registration cannot claim the first-admin role.
    second = signup(client, 'second@example.com')
    assert second.status_code == 200 and second.json()['role'] == 'admin'
    first = client.post('/auth/verify-email', json={'token': client.mailbox['first@example.com']})
    assert first.json()['role'] == 'member'
    assert 'password' not in first.text
    cookie = first.headers['set-cookie']
    assert 'HttpOnly' in cookie and 'Secure' in cookie and 'SameSite=lax' in cookie
    assert not client.get('/auth/status').json()['first_account']
    with storage.session_scope() as session:
        assert 'a-long-test-password' not in session.query(UserRow).first().password_hash
        assert session.query(SessionRow).first().token_hash != client.cookies.get(COOKIE)


def test_login_logout_and_session_revocation(client):
    signup(client, 'admin@example.com')
    token = client.cookies.get(COOKIE)
    assert client.get('/auth/me').status_code == 200
    assert client.post('/auth/signout').status_code == 200
    assert client.get('/projects', headers={'Cookie': f'{COOKIE}={token}'}).status_code == 401
    assert client.post('/auth/signin', json={'email': 'admin@example.com', 'password': 'wrong-but-long-password'}).status_code == 401
    assert client.post('/auth/signin', json={'email': 'admin@example.com', 'password': 'a-long-test-password'}).status_code == 200
    assert client.get('/projects').status_code == 200


def test_admin_role_management_and_viewer_cannot_import(client):
    admin = signup(client, 'admin@example.com').json()
    admin_cookie = client.cookies.get(COOKIE)
    member = signup(client, 'member@example.com').json()
    assert client.get('/auth/users').status_code == 403
    assert client.patch('/auth/users/' + admin['id'], json={'role': 'admin'}).status_code == 403
    client.cookies.set(COOKIE, admin_cookie, domain='testserver.local', path='/')
    assert client.get('/auth/users').status_code == 200
    assert client.patch('/auth/users/' + admin['id'], json={'role': 'member'}).status_code == 409
    assert client.patch('/auth/users/' + member['id'], json={'role': 'viewer'}).status_code == 200
    client.post('/auth/signin', json={'email': member['email'], 'password': 'a-long-test-password'})
    assert client.get('/projects').status_code == 200
    assert client.post('/jobs', json={'repo_url': 'https://github.com/owner/repo'}).status_code == 403


def test_anonymous_expired_sessions_and_service_key_are_rejected(client):
    assert client.get('/projects').status_code == 401
    assert client.get('/auth/status', headers={'X-Repo-Intelligence-Key': 'wrong'}).status_code == 401
    signup(client, 'admin@example.com')
    with storage.session_scope() as session:
        session.query(SessionRow).update({'expires_at': 1})
        session.commit()
    assert client.get('/auth/me').status_code == 401


def test_duplicate_weak_credentials_and_auth_throttle(client):
    assert client.post('/auth/signup', json={'email': 'bad', 'password': 'short'}).status_code == 422
    assert signup(client, 'admin@example.com').status_code == 200
    assert register(client, 'admin@example.com').status_code == 409
    for _ in range(10):
        response = client.post('/auth/signin', json={'email': 'missing@example.com', 'password': 'a-long-test-password'})
        assert response.status_code == 401
    assert client.post('/auth/signin', json={'email': 'missing@example.com', 'password': 'a-long-test-password'}).status_code == 429


def test_simultaneous_verifications_create_exactly_one_admin(client):
    for email in ['one@example.com', 'two@example.com']:
        assert register(client, email).status_code == 201
    def verify(email):
        with TestClient(api.app, base_url='https://testserver', headers={'X-Repo-Intelligence-Key': 'internal-service-key'}) as other:
            response = other.post('/auth/verify-email', json={'token': client.mailbox[email]})
            assert response.status_code == 200
            return response.json()['role']
    with ThreadPoolExecutor(max_workers=2) as pool:
        roles = list(pool.map(verify, ['one@example.com', 'two@example.com']))
    assert sorted(roles) == ['admin', 'member']


def test_verification_is_single_use_hashed_and_expires(client):
    register(client, 'first@example.com')
    token = client.mailbox['first@example.com']
    with storage.session_scope() as session:
        assert session.query(VerificationRow).first().token_hash != token
    assert client.post('/auth/verify-email', json={'token': token}).status_code == 200
    assert client.post('/auth/verify-email', json={'token': token}).status_code == 400
    register(client, 'second@example.com')
    with storage.session_scope() as session:
        session.query(VerificationRow).update({'expires_at': 1})
        session.commit()
    assert client.post('/auth/verify-email', json={'token': client.mailbox['second@example.com']}).status_code == 400


def test_resend_invalidates_old_link_and_does_not_reveal_unknown_email(client):
    register(client, 'first@example.com')
    old = client.mailbox['first@example.com']
    response = client.post('/auth/resend-verification', json={'email': 'first@example.com'})
    assert response.status_code == 200
    assert client.post('/auth/verify-email', json={'token': old}).status_code == 400
    assert client.post('/auth/resend-verification', json={'email': 'unknown@example.com'}).json() == response.json()
    assert client.post('/auth/verify-email', json={'token': client.mailbox['first@example.com']}).status_code == 200


def test_verification_flag_disabled_signs_up_directly_without_email(client, monkeypatch):
    monkeypatch.setattr(api.settings, 'email_verification_enabled', False)
    def unexpected_email(*args):
        pytest.fail('Direct signup must not call the email provider')
    monkeypatch.setattr(auth, 'send_verification_email', unexpected_email)
    assert not client.get('/auth/status').json()['email_verification_required']
    first = register(client, 'admin@example.com')
    assert first.status_code == 201
    assert first.json()['role'] == 'admin'
    assert first.json()['verification_required'] is False
    assert client.get('/auth/me').json()['role'] == 'admin'
    assert client.get('/projects').status_code == 200
    assert register(client, 'member@example.com').json()['role'] == 'member'
    client.post('/auth/signout')
    assert client.post('/auth/signin', json={'email': 'admin@example.com', 'password': 'a-long-test-password'}).status_code == 200


def test_pending_registration_can_sign_in_after_flag_is_disabled(client, monkeypatch):
    register(client, 'pending@example.com')
    monkeypatch.setattr(api.settings, 'email_verification_enabled', False)
    response = client.post('/auth/signin', json={'email': 'pending@example.com', 'password': 'a-long-test-password'})
    assert response.status_code == 200
    assert response.json()['role'] == 'admin'


def test_simultaneous_direct_signups_have_one_admin(client, monkeypatch):
    monkeypatch.setattr(api.settings, 'email_verification_enabled', False)
    def create(email):
        with TestClient(api.app, base_url='https://testserver', headers={'X-Repo-Intelligence-Key': 'internal-service-key'}) as other:
            response = register(other, email)
            assert response.status_code == 201
            return response.json()['role']
    with ThreadPoolExecutor(max_workers=2) as pool:
        roles = list(pool.map(create, ['one@example.com', 'two@example.com']))
    assert sorted(roles) == ['admin', 'member']
