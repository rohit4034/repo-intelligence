import json
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from repo_intelligence import api, storage
from repo_intelligence.analyzer import RepositoryAnalyzer
from repo_intelligence.reports import collect_manifests, generate_report, check_dependency
from repo_intelligence import reports
from repo_intelligence.retrieval import index_project, retrieve, answer, SearchRequest, SearchVectorRow, AITraceRow

@pytest.fixture
def artifact(tmp_path,monkeypatch):
    engine=create_engine('sqlite:///'+str(tmp_path/'test.db'))
    monkeypatch.setattr(storage,'engine',engine)
    monkeypatch.setattr(storage,'SessionLocal',sessionmaker(bind=engine,expire_on_commit=False))
    monkeypatch.setattr(api.settings,'nvidia_api_key','')
    monkeypatch.setattr(api.settings,'ai_enabled',True)
    root=tmp_path/'repo';root.mkdir()
    (root/'app.py').write_text('def main():\n    return calculate_total()\n\ndef calculate_total():\n    return 42\n')
    (root/'package.json').write_text(json.dumps({'dependencies':{'old-lib':'^1.0.0'}}))
    (root/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/old-lib':{'version':'1.0.2'}}}))
    value=RepositoryAnalyzer().analyze(root,'one');storage.ArtifactStore().save(value)
    yield value
    engine.dispose()

class Embeddings:
    model='test-embedding'
    def embed(self,values,input_type):
        return [[1.,0.] if 'calculate' in v else [0.,1.] for v in values]

class Text:
    def __init__(self,cite='E1'):self.cite=cite
    def complete(self,prompt):
        self.prompt=prompt
        return dict(content=json.dumps({'answer':'It calculates a total ['+self.cite+'].','citations':[self.cite],'confidence':.8}),model='test-text',usage={})


def test_manifest_and_saved_report(artifact):
    assert artifact.manifests[0]['dependencies'][0]['resolved']=='1.0.2'
    value=generate_report(artifact,'current_state')
    assert 'app.py' in value['markdown']
    checked=generate_report(artifact,'dependencies',lambda dep:dict(dep,status='unknown',latest='',reason='not verified',action='Check publisher',source_url=''))
    assert checked['dependencies'][0]['manifest']=='package.json'


def test_outdated_is_not_deprecated(monkeypatch):
    monkeypatch.setattr(reports,'fetch_json',lambda url:{'version':'2.0.0'} if url.endswith('/latest') else {'version':'1.0.2'})
    dep=dict(ecosystem='npm',name='old-lib',declared='^1',resolved='1.0.2')
    result=check_dependency(dep)
    assert result['status']=='update_available'
    monkeypatch.setattr(reports,'fetch_json',lambda url:{'version':'2.0.0'} if url.endswith('/latest') else {'version':'1.0.2','deprecated':'Use another library'})
    assert check_dependency(dep)['status']=='deprecated'
    dep['resolved']=''
    assert check_dependency(dep)['status']=='unknown'


def test_real_vectors_and_project_isolation(artifact):
    provider=Embeddings();index_project(artifact,provider)
    response=retrieve(artifact,SearchRequest(query='calculate total'),provider)
    assert response['stages'][0]=='graph_lookup' and response['results']
    assert not response['warnings']
    assert response['results'][0]['file_path']=='app.py'
    other=artifact.model_copy(update={'project_id':'two'})
    response=retrieve(other,SearchRequest(query='calculate',mode='vector'),provider)
    assert response['fallback'] and response['effective_mode']=='graph_keyword'
    assert response['semantic']['status']=='not_indexed'
    # No vectors from the first project are used; the second project's own source is the fallback.
    assert response['results']
    assert response['warnings']


def test_citation_gate_and_trace(artifact):
    valid=answer(artifact,'calculate',Text(),Embeddings())
    assert valid['mode']=='graph_first_hybrid_ai' and valid['citations']==['E1']
    invalid=answer(artifact,'calculate',Text('E99'),Embeddings())
    assert invalid['mode']=='graph_first_hybrid_evidence'
    with storage.session_scope() as session:
        assert session.query(AITraceRow).count()==2


def test_project_edit_delete_roles_and_report_cleanup(artifact,monkeypatch):
    monkeypatch.setattr(api.settings,'backend_api_key','test-key')
    monkeypatch.setattr(api.settings,'email_verification_enabled',False)
    generate_report(artifact,'current_state')
    index_project(artifact,Embeddings())
    with TestClient(api.app,base_url='https://testserver',headers={'x-repo-intelligence-key':'test-key'}) as client:
        admin=client.post('/auth/signup',json={'email':'admin@example.com','password':'long-test-password'}).json()
        assert admin['role']=='admin'
        assert client.patch('/projects/one',json={'name':'New name'}).status_code==200
        assert client.get('/projects').json()[0]['name']=='New name'
        client.post('/auth/signout')
        member=client.post('/auth/signup',json={'email':'member@example.com','password':'long-test-password'}).json()
        assert member['role']=='member'
        assert client.delete('/projects/one').status_code==403
        client.post('/auth/signout')
        client.post('/auth/signin',json={'email':'admin@example.com','password':'long-test-password'})
        client.patch('/auth/users/'+member['id'],json={'role':'viewer'})
        client.post('/auth/signout');client.post('/auth/signin',json={'email':'member@example.com','password':'long-test-password'})
        assert client.patch('/projects/one',json={'name':'Blocked'}).status_code==403
        client.post('/auth/signout');client.post('/auth/signin',json={'email':'admin@example.com','password':'long-test-password'})
        assert client.delete('/projects/one').status_code==200
        assert client.get('/projects/one').status_code==404
    with storage.session_scope() as session:
        assert session.query(SearchVectorRow).count()==0
        assert session.query(reports.ReportRow).count()==0


def test_runtime_support_deadline_and_unknown_range(monkeypatch):
    monkeypatch.setattr(reports,'fetch_json',lambda url:{'v18':{'end':'2025-04-30'}})
    value=check_dependency(dict(ecosystem='node_runtime',name='Node.js',declared='18.20.0',resolved='18.20.0'))
    assert value['status']=='end_of_life' and value['end_of_support']=='2025-04-30'
    assert 'deployed runtime has not been verified' in value['reason']
    value=check_dependency(dict(ecosystem='node_runtime',name='Node.js',declared='>=18',resolved=''))
    assert value['status']=='unknown'


def test_groq_provider_configuration_does_not_send_nvidia_fields(artifact,monkeypatch):
    import sys
    from types import SimpleNamespace
    from repo_intelligence.providers import LiteLLMTextProvider
    settings=api.settings
    monkeypatch.setattr(settings,'chat_provider','groq')
    monkeypatch.setattr(settings,'groq_api_key','test-only-key')
    monkeypatch.setattr(settings,'groq_model','configured-model')
    seen={}
    def completion(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='OK'))],model='configured-model',usage=None)
    monkeypatch.setitem(sys.modules,'litellm',SimpleNamespace(completion=completion))
    assert LiteLLMTextProvider().complete([{'role':'user','content':'test'}])['content']=='OK'
    assert seen['api_base']=='https://api.groq.com/openai/v1'
    assert seen['api_key']=='test-only-key' and 'extra_body' not in seen


def test_separate_valid_citations_are_displayed_without_inventing_ids(artifact):
    class SeparateCitations:
        def complete(self,prompt):
            return dict(content=json.dumps({'answer':'The source calculates a total.','citations':['E1'],'confidence':.8}),model='test',usage={})
    response=answer(artifact,'calculate',SeparateCitations(),Embeddings())
    assert response['mode']=='graph_first_hybrid_ai'
    assert response['answer'].endswith('[E1]')


def test_nvidia_failure_falls_back_and_retry_restores_semantic_search(artifact):
    from repo_intelligence.providers import ProviderError
    index_project(artifact, Embeddings())
    class Unavailable(Embeddings):
        def embed(self, *args):
            raise ProviderError('NVIDIA is temporarily unavailable.')
    for mode in ('hybrid', 'vector'):
        failed = retrieve(artifact, SearchRequest(query='calculate total', mode=mode), Unavailable())
        assert failed['fallback'] and failed['effective_mode'] == 'graph_keyword'
        assert failed['semantic']['provider'] == 'NVIDIA'
        assert failed['semantic']['status'] == 'unavailable'
        assert failed['results']
        assert any('graph and keyword' in warning for warning in failed['warnings'])
        retry = retrieve(artifact, SearchRequest(query='calculate total', mode=mode), Embeddings())
        assert not retry['fallback'] and retry['semantic']['status'] == 'ready'
        assert retry['results']


def test_graph_search_understands_ai_inference_concept(artifact):
    target = artifact.functions[0]
    target.qualified_name = 'LLMClient.generate'
    next(node for node in artifact.nodes if node.id == target.id).name = 'LLMClient.generate'
    result = retrieve(artifact, SearchRequest(query='ai inference', mode='graph'))
    assert any(item['name'] == 'LLMClient.generate' for item in result['results'])
    assert result['semantic']['status'] == 'not_requested'


def test_reports_use_observed_imports_without_inventing_versions(artifact, monkeypatch):
    from repo_intelligence import retrieval
    from repo_intelligence.reports import import_inventory
    artifact.manifests = []
    artifact.files[0].imports = ['os', 'pathlib.Path', 'dotenv.load_dotenv', 'google.genai.types', 'tenacity.retry', 'app.main']
    inventory = import_inventory(artifact)
    assert {d['name'] for d in inventory} == {'python-dotenv', 'google-genai', 'tenacity'}
    assert all(d['resolved'] == '' and d['evidence_source'] == 'source_import' for d in inventory)
    calls = []
    def explain(value, question, **kwargs):
        evidence = kwargs['evidence_override']
        calls.append(evidence)
        assert len(evidence) == 3
        return {'answer': 'Observed imports need pinned versions [E1].', 'mode': 'graph_first_hybrid_ai',
                'evidence': evidence, 'warnings': []}
    monkeypatch.setattr(retrieval, 'answer', explain)
    def check(dep):
        return dict(dep, status='no_notice', latest='2.0.0', reason='registry response', action='', source_url='https://pypi.org/')
    for kind in ('dependencies', 'deprecations'):
        result = generate_report(artifact, kind, checker=check, use_ai=True)
        assert len(result['dependencies']) == 3
        assert all(d['status'] == 'unknown' and d['resolved'] == '' for d in result['dependencies'])
        assert all(d['used_by'] == ['app.py'] for d in result['dependencies'])
        assert 'observed third-party imports' in result['sections'][1]['body']
        assert result['ai_summary']['mode'] == 'graph_first_hybrid_ai'
    assert len(calls) == 2


def test_search_explanation_uses_the_exact_retrieved_evidence_and_import_builds_index(artifact, monkeypatch):
    monkeypatch.setattr(api.settings, 'backend_api_key', '')
    monkeypatch.setattr(api.settings, 'email_verification_enabled', False)
    captured = []
    def explain(value, question, **kwargs):
        captured.append(kwargs['retrieval_override'])
        assert kwargs['retrieval_override']['results']
        return {'answer': 'It calculates a total [E1].', 'evidence': kwargs['retrieval_override']['results'], 'warnings': []}
    monkeypatch.setattr(api, 'answer', explain)
    indexed = []
    monkeypatch.setattr(api, 'index_project', lambda value: indexed.append(value.project_id))
    monkeypatch.setattr(api, 'analyze_repository', lambda *args: artifact)
    with TestClient(api.app, base_url='https://testserver') as client:
        client.post('/auth/signup', json={'email': 'search@example.test', 'password': 'long-test-password'})
        response = client.post('/projects/one/search', json={'query': 'calculate', 'mode': 'graph', 'use_ai': True})
        assert response.status_code == 200
        value = response.json()
        assert value['explanation']['evidence'] == value['results']
        assert captured[0]['mode'] == 'graph'
        assert client.post('/projects', json={'repo_url': 'https://github.com/example/repo'}).status_code == 200
        assert indexed == ['one']


def test_embedding_requests_always_use_nvidia_regardless_of_text_model(monkeypatch):
    import io
    from repo_intelligence import providers
    monkeypatch.setattr(api.settings, 'chat_provider', 'groq')
    monkeypatch.setattr(api.settings, 'groq_api_key', 'groq-text-key')
    monkeypatch.setattr(api.settings, 'nvidia_api_key', 'nvidia-embedding-key')
    captured = []
    def open_request(request, **kwargs):
        captured.append((request.full_url, dict(request.header_items()), json.loads(request.data)))
        return io.BytesIO(json.dumps({'data': [{'index': 0, 'embedding': [1., 0.]}]}).encode())
    monkeypatch.setattr(providers, 'urlopen', open_request)
    provider = providers.NvidiaEmbeddingProvider()
    provider.embed(['source'], 'passage')
    provider.embed(['ai inference'], 'query')
    assert len(captured) == 2
    for url, headers, body in captured:
        assert url == api.settings.nvidia_base_url.rstrip('/') + '/embeddings'
        assert headers['Authorization'] == 'Bearer nvidia-embedding-key'
        assert body['model'] == api.settings.embedding_model
    assert [item[2]['input_type'] for item in captured] == ['passage', 'query']


def test_ai_outage_preserves_evidence_and_reports_the_actual_reason(artifact):
    from repo_intelligence.providers import ProviderError
    class Unavailable:
        def complete(self, messages):
            raise ProviderError('The provider rate limit or quota was reached.')
    result = answer(artifact, 'calculate total', Unavailable(), Embeddings())
    assert result['mode'] == 'graph_first_hybrid_evidence'
    assert result['evidence']
    assert any('rate limit or quota' in warning for warning in result['warnings'])
