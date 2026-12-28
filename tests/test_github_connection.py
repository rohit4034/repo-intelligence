import hashlib
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest

from repo_intelligence import api, storage, github_connection as github
from repo_intelligence.auth import COOKIE


@pytest.fixture
def client(monkeypatch):
    settings = api.settings
    for key, value in {'backend_api_key':'', 'email_verification_enabled':False,
                       'github_client_id':'app-client', 'github_client_secret':'app-secret',
                       'github_credentials_key':Fernet.generate_key().decode(),
                       'public_app_url':'https://testserver', 'ingestion_mode':'queued'}.items():
        monkeypatch.setattr(settings, key, value)
    with TestClient(api.app, base_url='https://testserver') as client:
        client.post('/auth/signup', json={'email':'owner@example.test', 'password':'a-long-test-password'})
        yield client


def authorize(client, monkeypatch):
    calls = []
    def request(method, path, token='', data=None, oauth=False):
        calls.append((method, path, token, data))
        if oauth:
            return {'access_token':'private-github-token', 'refresh_token':'private-refresh-token',
                    'expires_in':28800, 'refresh_token_expires_in':15811200}
        return {'id':123, 'login':'developer'}
    monkeypatch.setattr(github, 'github_request', request)
    start = client.post('/github/connect')
    assert start.status_code == 200
    params = parse_qs(urlsplit(start.json()['authorization_url']).query)
    assert params['code_challenge_method'] == ['S256'] and 'scope' not in params
    body = {'code':'authorization-code', 'state':params['state'][0]}
    assert client.post('/github/complete', json=body).json() == {'connected':True, 'login':'developer'}
    assert calls[0][3]['code_verifier']
    return body, calls


def test_connection_is_encrypted_session_bound_and_single_use(client, monkeypatch):
    body, calls = authorize(client, monkeypatch)
    assert client.post('/github/complete', json=body).status_code == 400
    status = client.get('/github/status')
    assert status.json()['connected'] and 'token' not in status.text
    with storage.session_scope() as session:
        row = session.query(github.GitHubConnectionRow).one()
        assert row.access_token != 'private-github-token'
        assert github.decrypt(row.access_token) == 'private-github-token'
        assert row.refresh_token != 'private-refresh-token'
    assert client.delete('/github/connection').status_code == 200
    assert not client.get('/github/status').json()['connected']
    assert client.get('/github/repositories').status_code == 409


def test_state_cannot_be_completed_by_another_account_or_session(client, monkeypatch):
    state = parse_qs(urlsplit(client.post('/github/connect').json()['authorization_url']).query)['state'][0]
    client.post('/auth/signup', json={'email':'other@example.test','password':'a-long-test-password'})
    monkeypatch.setattr(github, 'github_request', lambda *a, **kw: pytest.fail('must not contact GitHub'))
    assert client.post('/github/complete', json={'code':'code','state':state}).status_code == 400


def test_expired_state_and_invalid_payload_do_not_echo_secrets(client):
    state = parse_qs(urlsplit(client.post('/github/connect').json()['authorization_url']).query)['state'][0]
    with storage.session_scope() as session:
        session.query(github.GitHubStateRow).update({'expires_at':0})
        session.commit()
    assert client.post('/github/complete', json={'code':'code','state':state}).status_code == 400
    response = client.post('/github/complete', json={'code':'sensitive-code','state':'short-sensitive-state'})
    assert response.status_code == 422
    assert 'sensitive' not in response.text


def test_repository_listing_and_private_import_consent(client, monkeypatch):
    authorize(client, monkeypatch)
    def request(method, path, token='', **kwargs):
        assert token == 'private-github-token'
        repo = {'id':45,'full_name':'developer/private-project','private':True,'permissions':{'pull':True}}
        return [repo] if path.startswith('user/repos?') else repo
    monkeypatch.setattr(github, 'github_request', request)
    assert client.get('/github/repositories').json()['repositories'][0]['private']
    body = {'repo_url':'https://github.com/developer/private-project', 'github_connection':True}
    assert client.post('/jobs', json=body).status_code == 422
    response = client.post('/jobs', json={**body, 'share_with_workspace':True})
    assert response.status_code == 200 and 'private-github-token' not in response.text
    assert github.job_token(response.json()['id']) == 'private-github-token'
    client.delete('/github/connection')
    with pytest.raises(ValueError, match='Connect GitHub'):
        github.job_token(response.json()['id'])


def test_expired_access_token_refreshes_once(client, monkeypatch):
    authorize(client, monkeypatch)
    with storage.session_scope() as session:
        row = session.query(github.GitHubConnectionRow).one()
        user_id = row.user_id
        row.expires_at = 1
        session.commit()
    calls = []
    def refresh(method, path, **kwargs):
        calls.append(kwargs)
        assert kwargs['data']['refresh_token'] == 'private-refresh-token'
        return {'access_token':'new-token', 'refresh_token':'new-refresh', 'expires_in':28800}
    monkeypatch.setattr(github, 'github_request', refresh)
    assert github.connection_token(user_id) == 'new-token'
    assert github.connection_token(user_id) == 'new-token'
    assert len(calls) == 1


def test_private_retry_cannot_borrow_another_accounts_connection(client, monkeypatch):
    authorize(client, monkeypatch)
    user_id = client.get('/auth/me').json()['id']
    job = storage.JobStore().create('https://github.com/developer/private', github_user_id=user_id)
    storage.JobStore().claim(job['id'])
    storage.JobStore().mark_failed(job['id'], 'clone failed')
    client.post('/auth/signup', json={'email':'other@example.test','password':'a-long-test-password'})
    assert client.post('/jobs/'+job['id']+'/retry').status_code == 403


def test_private_clone_never_puts_credentials_in_command_or_repository_url(monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    from repo_intelligence import repositories
    def clone(command, **kwargs):
        assert 'secret-private-token' not in ' '.join(command)
        assert 'secret-private-token' == kwargs['env']['REPO_GITHUB_TOKEN']
        script = Path(kwargs['env']['GIT_ASKPASS'])
        assert script.stat().st_mode & 0o777 == 0o700
        assert 'secret-private-token' not in script.read_text()
    monkeypatch.setattr(repositories.subprocess, 'run', clone)
    monkeypatch.setattr(repositories.RepositoryAnalyzer, 'analyze', lambda *a:SimpleNamespace(repo_path=''))
    result = repositories.analyze_repository('https://github.com/developer/private', access_token='secret-private-token')
    assert result.repo_path == 'https://github.com/developer/private'


def test_failed_requests_return_redacted_incident_and_admin_event(client, monkeypatch):
    def broken():
        raise RuntimeError('database-password=never-echo-this')
    monkeypatch.setattr(api.store, 'list_projects', broken)
    response=client.get('/projects')
    assert response.status_code == 500
    assert 'never-echo-this' not in response.text
    incident=response.json()['incident_id']
    assert response.headers['x-request-id'] == incident
    events=client.get('/operations/status').json()['events']
    assert any(row['reference']==incident and row['error_type']=='RuntimeError' for row in events)
    client.post('/auth/signup', json={'email':'member@example.test','password':'a-long-test-password'})
    assert client.get('/operations/status').status_code == 403


def test_pat_connect_encrypts_validates_and_lists_private_repos(client, monkeypatch):
    calls = []
    def request(method, path, token='', data=None, oauth=False):
        calls.append((method, path, token))
        if path == 'user':
            return {'id': 456, 'login': 'pat-owner'}
        return [{'id': 9, 'full_name': 'pat-owner/secret', 'private': True, 'description': 'hidden'}]
    monkeypatch.setattr(github, 'github_request', request)
    result = client.post('/github/connect-pat', json={'token': 'github_pat_testtoken123456'})
    assert result.json() == {'connected': True, 'login': 'pat-owner', 'method': 'pat'}
    assert 'github_pat' not in result.text
    status = client.get('/github/status').json()
    assert status['connected'] and status['method'] == 'pat' and status['pat_available']
    with storage.session_scope() as session:
        row = session.query(github.GitHubConnectionRow).one()
        assert row.access_token != 'github_pat_testtoken123456'
        assert github.decrypt(row.access_token) == 'github_pat_testtoken123456'
        assert row.refresh_token == '' and row.expires_at == 0
    repos = client.get('/github/repositories').json()['repositories']
    assert repos[0]['full_name'] == 'pat-owner/secret' and repos[0]['private']
    assert calls[-1][2] == 'github_pat_testtoken123456'
    assert client.delete('/github/connection').status_code == 200
    assert not client.get('/github/status').json()['connected']


def test_pat_connect_rejects_short_token(client):
    assert client.post('/github/connect-pat', json={'token': 'short'}).status_code == 422
