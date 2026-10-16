import json
import socket
import ipaddress
import pytest
import httpx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from repo_intelligence import api, ai_config, storage, providers
from repo_intelligence.analyzer import RepositoryAnalyzer
from repo_intelligence.provider_http import PublicProviderTransport

@pytest.fixture
def admin(monkeypatch):
    monkeypatch.setattr(api.settings,'backend_api_key','internal-test')
    monkeypatch.setattr(api.settings,'email_verification_enabled',False)
    monkeypatch.setattr(api.settings,'ai_credentials_key',Fernet.generate_key().decode())
    monkeypatch.setattr(api.settings,'nvidia_api_key','server-nvidia-test')
    monkeypatch.setattr(api.settings,'groq_api_key','')
    monkeypatch.setattr(api.settings,'groq_model','')
    monkeypatch.setattr(api.settings,'chat_provider','nvidia')
    monkeypatch.setattr(api.settings,'ai_enabled',True)
    def addresses(host,*args,**kwargs):
        try: address=str(ipaddress.ip_address(host))
        except ValueError: address='8.8.8.8'
        return [(socket.AF_INET,socket.SOCK_STREAM,6,'',(address,443))]
    monkeypatch.setattr(socket,'getaddrinfo',addresses)
    with TestClient(api.app,base_url='https://testserver',headers={'x-repo-intelligence-key':'internal-test'}) as client:
        result=client.post('/auth/signup',json={'email':'admin@example.test','password':'long-test-password'})
        assert result.status_code==201
        yield client


def add_provider(client):
    response=client.post('/ai/providers',json={'name':'Custom provider','base_url':'https://models.example/v1','api_key':'new-private-key'})
    assert response.status_code==201,response.text
    return response.json()


def add_model(client,provider,model='test-chat-model'):
    response=client.post('/ai/models',json={'provider_id':provider['id'],'name':model,'model_id':model})
    assert response.status_code==201,response.text
    return response.json()


def test_provider_credentials_encrypted_and_never_returned(admin):
    provider=add_provider(admin)
    assert provider['configured'] and provider['credential_source']=='saved'
    settings=admin.get('/ai/settings').json()
    assert 'new-private-key' not in json.dumps(settings)
    assert 'encrypted_key' not in json.dumps(settings)
    with storage.session_scope() as session:
        row=session.get(ai_config.ProviderRow,provider['id'])
        assert row.encrypted_key!='new-private-key'
        assert 'new-private-key' not in row.encrypted_key
        assert ai_config.provider_key(row)=='new-private-key'
    patch=admin.patch('/ai/providers/'+provider['id'],json={'name':'Renamed provider','base_url':provider['base_url'],'api_key':''})
    assert patch.status_code==200 and patch.json()['configured']
    unsafe=admin.patch('/ai/providers/'+provider['id'],json={'name':'Changed endpoint','base_url':'https://another.example/v1'})
    assert unsafe.status_code==422
    assert admin.post('/ai/providers',json={'name':'','base_url':'bad','api_key':'do-not-echo'}).status_code==422
    assert 'do-not-echo' not in admin.post('/ai/providers',json={'name':'','base_url':'bad','api_key':'do-not-echo'}).text


def test_admin_only_configuration_and_member_options(admin):
    admin.post('/auth/signout')
    member=admin.post('/auth/signup',json={'email':'member@example.test','password':'long-test-password'}).json()
    assert member['role']=='member'
    assert admin.get('/ai/settings').status_code==403
    assert admin.post('/ai/providers',json={'name':'Blocked','base_url':'https://models.example/v1'}).status_code==403
    assert admin.put('/ai/settings',json={'questions':'builtin-nvidia','documentation':'builtin-nvidia'}).status_code==403
    options=admin.get('/ai/options')
    assert options.status_code==200
    assert 'providers' not in options.json()
    assert 'api_key' not in options.text and 'server-nvidia-test' not in options.text


def test_separate_persistent_defaults_and_per_run_overrides(admin,tmp_path,monkeypatch):
    provider=add_provider(admin)
    model=add_model(admin,provider)
    saved=admin.put('/ai/settings',json={'questions':'builtin-nvidia','documentation':model['id']})
    assert saved.status_code==200,saved.text
    assert admin.get('/ai/settings').json()['defaults']['documentation']==model['id']
    captured=[]
    def complete(self,messages):
        captured.append(self.selection)
        return dict(content=json.dumps({'answer':'This function returns a value [E1].','citations':['E1'],'confidence':.8}),model='actual-provider-id',usage={})
    monkeypatch.setattr(providers.LiteLLMTextProvider,'complete',complete)
    root=tmp_path/'repo';root.mkdir();(root/'main.py').write_text('def main():\n    return 42\n')
    storage.ArtifactStore().save(RepositoryAnalyzer().analyze(root,'project'))
    default=admin.post('/projects/project/chat',json={'message':'Explain main'})
    assert default.status_code==200 and captured[-1]['id']=='builtin-nvidia'
    override=admin.post('/projects/project/chat',json={'message':'Explain main','model_id':model['id']})
    assert override.status_code==200 and captured[-1]['id']==model['id']
    report=admin.post('/projects/project/reports',json={'kind':'current_state','use_ai':True})
    assert report.status_code==200 and captured[-1]['id']==model['id']
    assert report.json()['ai_summary']['model']=='test-chat-model'
    assert 'test-chat-model' in report.json()['markdown']
    assert admin.post('/projects/project/chat',json={'message':'main','model_id':'not-approved'}).status_code==422
    assert admin.patch('/ai/models/'+model['id'],json={'provider_id':provider['id'],'name':'Model','model_id':model['model_id'],'enabled':False}).status_code==422
    assert admin.patch('/ai/providers/'+provider['id'],json={'name':provider['name'],'base_url':provider['base_url'],'enabled':False}).status_code==422
    from repo_intelligence.retrieval import AITraceRow
    with storage.session_scope() as session:
        traces=session.query(AITraceRow).all()
        assert {t.metadata_json['purpose'] for t in traces}=={'questions','documentation'}


def test_unconfigured_and_disabled_models_cannot_be_defaults(admin):
    groq=add_model(admin,{'id':'groq'},'groq-model')
    assert admin.put('/ai/settings',json={'questions':groq['id'],'documentation':'builtin-nvidia'}).status_code==422
    provider=add_provider(admin);model=add_model(admin,provider)
    change=dict(provider_id=provider['id'],name=model['name'],model_id=model['model_id'],enabled=False)
    assert admin.patch('/ai/models/'+model['id'],json=change).status_code==200
    assert admin.post('/ai/models/'+model['id']+'/test').status_code==422
    assert not any(m['id']==model['id'] for m in admin.get('/ai/options').json()['models'])


@pytest.mark.parametrize('url',['http://public.example/v1','https://127.0.0.1/v1','https://169.254.169.254/v1','https://[::1]/v1','https://user:secret@models.example/v1','https://models.example:8100/v1','https://models.example/v1?token=secret'])
def test_reject_internal_or_unsafe_provider_endpoints(admin,url):
    assert admin.post('/ai/providers',json={'name':'Unsafe','base_url':url}).status_code==422


def test_provider_transport_pins_address_and_preserves_tls_identity(monkeypatch):
    monkeypatch.setattr(socket,'getaddrinfo',lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,'',('8.8.8.8',443))])
    captured={}
    def handle(self,request):
        captured.update(url=str(request.url),host=request.headers['host'],sni=request.extensions['sni_hostname'])
        return httpx.Response(200,content=b'{}')
    monkeypatch.setattr(httpx.HTTPTransport,'handle_request',handle)
    with httpx.Client(transport=PublicProviderTransport(),trust_env=False) as client:
        assert client.post('https://models.example/v1/chat/completions',json={}).status_code==200
    assert captured=={'url':'https://8.8.8.8/v1/chat/completions','host':'models.example','sni':'models.example'}


def test_answer_cache_is_scoped_to_model_and_task(admin,tmp_path,monkeypatch):
    from repo_intelligence.retrieval import answer
    provider=add_provider(admin);model=add_model(admin,provider)
    root=tmp_path/'cached';root.mkdir();(root/'app.py').write_text('def main():\n    return 1\n')
    artifact=RepositoryAnalyzer().analyze(root,'cached');storage.ArtifactStore().save(artifact)
    calls=[]
    def complete(self,messages):
        calls.append(self.selection['id'])
        return dict(content=json.dumps({'answer':'The function returns a value.','citations':['E1'],'confidence':.8}),model='actual',usage={})
    monkeypatch.setattr(providers.LiteLLMTextProvider,'complete',complete)
    first=answer(artifact,'Explain main')
    second=answer(artifact,'Explain main')
    assert not first['cache_hit'] and second['cache_hit'] and len(calls)==1
    different=answer(artifact,'Explain main',model_id=model['id'])
    assert not different['cache_hit'] and len(calls)==2
    document=answer(artifact,'Explain main',purpose='documentation')
    assert not document['cache_hit'] and len(calls)==3


def test_model_connection_success_and_empty_response(admin, monkeypatch):
    provider = add_provider(admin)
    model = add_model(admin, provider, 'openai/gpt-oss-120b')
    captured = {}
    def complete(self, messages):
        captured['limit'] = self.token_limit
        return {'content': 'OK', 'model': 'openai/gpt-oss-120b'}
    monkeypatch.setattr(providers.LiteLLMTextProvider, 'complete', complete)
    result = admin.post('/ai/models/' + model['id'] + '/test')
    assert result.status_code == 200
    assert result.json()['ok'] is True
    assert result.json()['model'] == 'openai/gpt-oss-120b'
    assert captured['limit'] >= 256
    monkeypatch.setattr(providers.LiteLLMTextProvider, 'complete', lambda *args: {'content': ' ', 'model': 'test'})
    result = admin.post('/ai/models/' + model['id'] + '/test')
    assert result.status_code == 422
    assert 'returned no text' in result.json()['detail']


def test_model_connection_deadline(admin, monkeypatch):
    import threading
    provider = add_provider(admin)
    model = add_model(admin, provider)
    release = threading.Event()
    def complete(*args):
        release.wait(2)
        return {'content': 'OK', 'model': 'test'}
    monkeypatch.setattr(providers.LiteLLMTextProvider, 'complete', complete)
    monkeypatch.setattr(api, 'MODEL_TEST_TIMEOUT_SECONDS', .02)
    try:
        response = admin.post('/ai/models/' + model['id'] + '/test')
        assert response.status_code == 504
        assert 'timed out' in response.json()['detail']
    finally:
        release.set()


@pytest.mark.parametrize('status,expected', [
    (401, 'rejected the API key'), (403, 'denied access'),
    (404, 'could not find the model'), (429, 'quota'),
    (400, 'rejected the request'), (503, 'temporarily unavailable'),
    (None, 'timed out'),
])
def test_model_connection_failure_is_actionable_and_sanitized(admin, monkeypatch, status, expected):
    import sys
    from types import SimpleNamespace
    provider = add_provider(admin)
    model = add_model(admin, provider)
    class UpstreamError(Exception):
        status_code = status
    def completion(**kwargs):
        if status is None:
            raise httpx.ReadTimeout('secret upstream body new-private-key')
        raise UpstreamError('secret upstream body new-private-key')
    monkeypatch.setitem(sys.modules, 'litellm', SimpleNamespace(completion=completion))
    result = admin.post('/ai/models/' + model['id'] + '/test')
    assert result.status_code == 422
    assert expected in result.json()['detail']
    assert 'new-private-key' not in result.text
    assert 'secret upstream body' not in result.text
