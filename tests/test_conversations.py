import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from repo_intelligence import api, conversations, storage
from repo_intelligence.analyzer import RepositoryAnalyzer
from repo_intelligence.providers import ProviderError


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api.settings,'backend_api_key','')
    monkeypatch.setattr(api.settings,'email_verification_enabled',False)
    root=tmp_path/'source';root.mkdir();(root/'main.py').write_text('def main():\n    return 42\n')
    value=RepositoryAnalyzer().analyze(root,'one');storage.ArtifactStore().save(value)
    with TestClient(api.app,base_url='https://testserver') as client:
        client.post('/auth/signup',json={'email':'first@example.test','password':'long-test-password'})
        yield client


def test_saved_history_context_idempotency_and_user_isolation(client,monkeypatch):
    captured=[]
    def answer(artifact,question,**kwargs):
        captured.append(kwargs['conversation_history'])
        return dict(answer='A source-grounded reply [E1].',evidence=[],warnings=[],mode='graph_first_hybrid_ai')
    monkeypatch.setattr(conversations,'answer',answer)
    session=client.post('/projects/one/conversations').json()['id']
    for i in range(3):
        response=client.post('/projects/one/chat',json={'message':f'Question {i}','conversation_id':session,'request_id':str(i)})
        assert response.status_code==200,response.text
        assert response.json()['context_messages']==i*2
    repeat=client.post('/projects/one/chat',json={'message':'Question 2','conversation_id':session,'request_id':'2'})
    assert repeat.status_code==200 and len(captured)==3
    assert client.post('/projects/one/chat',json={'message':'Different question','conversation_id':session,'request_id':'2'}).status_code==409
    history=client.get('/projects/one/conversations/'+session).json()
    assert len(history['messages'])==6 and history['conversation']['turns']==3
    assert captured[-1][0]['content']=='Question 0'
    assert client.get('/projects/one/conversations').json()[0]['id']==session
    client.post('/auth/signout')
    client.post('/auth/signup',json={'email':'other@example.test','password':'long-test-password'})
    assert client.get('/projects/one/conversations').json()==[]
    assert client.get('/projects/one/conversations/'+session).status_code==404
    assert client.post('/projects/one/chat',json={'message':'Read it','conversation_id':session}).status_code==404
    assert client.get('/ai/metrics').status_code==403


def test_context_is_bounded_and_turn_lock_prevents_overlap(client,monkeypatch):
    lengths=[]
    def answer(artifact,question,**kwargs):
        history=kwargs['conversation_history'];lengths.append((len(history),sum(len(m['content']) for m in history)))
        return dict(answer='x'*2000,evidence=[],warnings=[])
    monkeypatch.setattr(conversations,'answer',answer)
    session=client.post('/projects/one/conversations').json()['id']
    for i in range(9):
        assert client.post('/projects/one/chat',json={'message':'Question '+str(i)+'x'*1800,'conversation_id':session}).status_code==200
    assert all(count<=12 and size<=8000 for count,size in lengths)
    with storage.session_scope() as db:
        row=db.get(conversations.ConversationRow,session);row.lease_id='busy';row.lease_until=int(time.time())+30;db.commit()
    assert client.post('/projects/one/chat',json={'message':'Overlap','conversation_id':session}).status_code==409


def test_batch_is_concurrent_and_creates_separate_sessions(client,monkeypatch):
    monkeypatch.setattr(api.settings,'ai_max_concurrent',2)
    counts={'active':0,'max':0};lock=threading.Lock()
    def answer(artifact,question,**kwargs):
        with lock:
            counts['active']+=1;counts['max']=max(counts['max'],counts['active'])
        time.sleep(.08)
        with lock:counts['active']-=1
        return dict(answer='Answer '+question,evidence=[],warnings=[])
    monkeypatch.setattr(conversations,'answer',answer)
    response=client.post('/projects/one/chat/batch',json={'questions':[{'message':f'Question {i}'} for i in range(4)]})
    assert response.status_code==200,response.text
    rows=response.json()['results'];assert all(r['ok'] for r in rows)
    assert len({r['response']['conversation_id'] for r in rows})==4 and counts['max']==2
    assert len(client.get('/projects/one/conversations').json())==4
    assert client.delete('/projects/one').status_code==200
    with storage.session_scope() as db:
        assert db.query(conversations.ConversationRow).count()==db.query(conversations.ChatMessageRow).count()==0


def test_failed_turn_releases_conversation(client,monkeypatch):
    def fail(*a,**k):raise ProviderError('Provider unavailable')
    monkeypatch.setattr(conversations,'answer',fail)
    session=client.post('/projects/one/conversations').json()['id']
    assert client.post('/projects/one/chat',json={'message':'Question','conversation_id':session}).status_code==422
    with storage.session_scope() as db:
        assert db.get(conversations.ConversationRow,session).lease_until==0
