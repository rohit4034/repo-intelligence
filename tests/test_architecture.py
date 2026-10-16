import json

import pytest
from fastapi.testclient import TestClient

from repo_intelligence import api, architecture, storage
from repo_intelligence.analyzer import RepositoryAnalyzer
from repo_intelligence.models import GraphEdge
from repo_intelligence.providers import ProviderError
from repo_intelligence.retrieval import AITraceRow


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(api.settings, 'nvidia_api_key', 'test-key')
    monkeypatch.setattr(api.settings, 'chat_provider', 'nvidia')
    monkeypatch.setattr(api.settings, 'ai_enabled', True)
    root = tmp_path / 'repo'
    root.mkdir()
    (root / 'api.py').write_text('from service import process\n\ndef endpoint():\n    return process()\n')
    (root / 'service.py').write_text('from storage import save\n\ndef process():\n    return save()\n')
    (root / 'storage.py').write_text('def save():\n    return 42\n')
    value = RepositoryAnalyzer().analyze(root, 'one')
    storage.ArtifactStore().save(value)
    return value


def response_for(pack):
    return {'summary': 'Requests are processed by a service and saved by the storage layer.',
            'summary_sources': [n['id'] for n in pack['source_nodes'] if n['type'] == 'file'],
            'components': [dict(id=f'C{i+1}', name=n['name'], kind='library' if n['type'] == 'module' else 'service',
                                responsibility='Implements the source responsibilities.', source_ids=[n['id']])
                           for i, n in enumerate(pack['source_nodes'])], 'limitations': ['Runtime deployment is unknown.']}


class Text:
    def __init__(self, edit=None):
        self.calls = 0
        self.edit = edit

    def complete(self, messages):
        self.calls += 1
        self.pack = json.loads(messages[-1]['content'])
        value = response_for(self.pack)
        if self.edit:
            self.edit(value)
        return dict(content=json.dumps(value), model='test-model', usage={'total_tokens': 100})


def test_hybrid_components_and_edges_are_grounded(source):
    value = architecture.generate_architecture(source, text_provider=Text())
    assert value['mode'] == 'hybrid_ai'
    assert len(value['components']) >= 3 and value['relationships']
    actual = {e.id for e in source.edges}
    assert all(set(e['evidence_ids']) <= actual for e in value['relationships'])
    component = {c['id']: c for c in value['components']}
    pack, links = architecture.architecture_context(source)
    for edge in value['relationships']:
        assert any(link['id'] in edge['evidence_ids']
                   and link['source'] in component[edge['source']]['source_ids']
                   and link['target'] in component[edge['target']]['source_ids'] for link in links)
    assert value['diagrams']['system'].startswith('flowchart LR')
    assert 'depends on' not in value['diagrams']['dataflow']
    assert any(e['text'].startswith('endpoint:') for e in value['evidence'])
    saved = architecture.saved_architecture(source)
    assert saved['cache_hit'] and saved['summary'] == value['summary']
    with storage.session_scope() as session:
        trace = session.query(AITraceRow).one().metadata_json
        assert trace['purpose'] == 'architecture' and trace['citation_valid']
        assert trace['prompt_version'] == architecture.PROMPT_VERSION
        assert trace['usage']['total_tokens'] == 100


@pytest.mark.parametrize('edit', [
    lambda v: v['components'][0]['source_ids'].append('invented-database'),
    lambda v: v['summary_sources'].append('fake-evidence'),
    lambda v: v['components'].append(v['components'][0]),
    lambda v: v['components'][1]['source_ids'].extend(v['components'][0]['source_ids']),
    lambda v: v.update(mermaid='flowchart LR; invented --> database'),
])
def test_rejects_unsupported_output_without_overwriting_saved_result(source, edit):
    good = architecture.generate_architecture(source, text_provider=Text())
    with pytest.raises(ProviderError, match='failed source validation'):
        architecture.generate_architecture(source, refresh=True, text_provider=Text(edit))
    assert architecture.saved_architecture(source)['generated_at'] == good['generated_at']


def test_model_and_snapshot_isolation(source, monkeypatch):
    architecture.generate_architecture(source, text_provider=Text())
    assert architecture.saved_architecture(source.model_copy(update={'project_id': 'other'})) is None
    changed = source.model_copy(update={'edges': source.edges + [GraphEdge(id='new', type='USES', source='a', target='b')]})
    assert architecture.saved_architecture(changed) is None
    selection = architecture.ai_config.resolve_model()
    monkeypatch.setattr(architecture.ai_config, 'resolve_model', lambda *a, **k: dict(selection, model='another-model'))
    assert architecture.saved_architecture(source) is None


def test_disabled_ai_and_provider_failure_do_not_create_fake_architecture(source, monkeypatch):
    monkeypatch.setattr(api.settings, 'ai_enabled', False)
    with pytest.raises(ProviderError, match='disabled'):
        architecture.generate_architecture(source, text_provider=Text())
    assert architecture.saved_architecture(source) is None
    monkeypatch.setattr(api.settings, 'ai_enabled', True)
    class Failed:
        def complete(self, messages):
            raise ProviderError('The provider rate limit was reached.')
    with pytest.raises(ProviderError, match='rate limit'):
        architecture.generate_architecture(source, text_provider=Failed())
    assert architecture.saved_architecture(source) is None


def test_generation_cannot_save_after_project_deleted(source):
    class Deleted(Text):
        def complete(self, messages):
            with storage.session_scope() as session:
                session.query(storage.ProjectRow).delete()
                session.commit()
            return super().complete(messages)
    with pytest.raises(ProviderError, match='snapshot changed'):
        architecture.generate_architecture(source, text_provider=Deleted())
    with storage.session_scope() as session:
        assert session.query(architecture.ArchitectureRow).count() == 0


def test_architecture_api_permissions_cache_and_cleanup(source, monkeypatch):
    monkeypatch.setattr(api.settings, 'backend_api_key', '')
    monkeypatch.setattr(api.settings, 'email_verification_enabled', False)
    text = Text()
    monkeypatch.setattr(architecture, 'LiteLLMTextProvider', lambda *a, **k: text)
    with TestClient(api.app, base_url='https://testserver') as client:
        assert client.get('/projects/one/architecture/hybrid').status_code == 401
        client.post('/auth/signup', json={'email': 'admin@example.test', 'password': 'long-test-password'})
        assert client.get('/projects/one/architecture/hybrid').json() is None
        first = client.post('/projects/one/architecture/hybrid', json={})
        assert first.status_code == 200, first.text
        assert not first.json()['cache_hit']
        second = client.post('/projects/one/architecture/hybrid', json={})
        assert second.json()['cache_hit'] and text.calls == 1
        assert client.post('/projects/one/architecture/hybrid', json={'model_id': 'unapproved'}).status_code == 422
        assert client.post('/projects/one/architecture/hybrid', json={'refresh': True}).status_code == 200
        assert text.calls == 2
        client.post('/auth/signout')
        member = client.post('/auth/signup', json={'email': 'viewer@example.test', 'password': 'long-test-password'}).json()
        client.post('/auth/signout')
        client.post('/auth/signin', json={'email': 'admin@example.test', 'password': 'long-test-password'})
        client.patch('/auth/users/' + member['id'], json={'role': 'viewer'})
        client.post('/auth/signout')
        client.post('/auth/signin', json={'email': 'viewer@example.test', 'password': 'long-test-password'})
        assert client.get('/projects/one/architecture/hybrid').status_code == 200
        assert client.post('/projects/one/architecture/hybrid', json={}).status_code == 403
        client.post('/auth/signout')
        client.post('/auth/signin', json={'email': 'admin@example.test', 'password': 'long-test-password'})
        assert client.delete('/projects/one').status_code == 200
        with storage.session_scope() as session:
            assert session.query(architecture.ArchitectureRow).count() == 0


def test_mermaid_labels_are_escaped():
    diagram = architecture.render_mermaid([{'id': 'C1', 'name': 'x"] --> evil[<script>'}], [])
    assert '<script>' not in diagram
    assert '&quot;' in diagram and '&#93;' in diagram


def test_imported_library_is_not_a_deployed_system(source):
    pack = {'source_nodes': [{'id': 'module:fs', 'type': 'module'}]}
    value = architecture.Interpretation(summary='Uses file utilities.', summary_sources=['module:fs'], components=[
        architecture.Component(id='C1', name='File database', kind='storage',
                               responsibility='Stores files.', source_ids=['module:fs'])])
    with pytest.raises(ValueError, match='imported module'):
        architecture.validate_interpretation(value, pack)


def test_model_context_has_short_handles_without_duplicate_edge_payloads(source):
    pack, _ = architecture.architecture_context(source)
    context, handles = architecture.model_context(pack)
    assert context['source_nodes'][0]['id'] == 'S1'
    assert handles['S1'] == pack['source_nodes'][0]['id']
    assert all(e['source'] in handles and e['target'] in handles for e in context['relationships'])
    assert all(set(e) == {'source', 'target', 'type'} for e in context['relationships'])
