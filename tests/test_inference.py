import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from repo_intelligence import inference, storage
from repo_intelligence.providers import ProviderError
from repo_intelligence.settings import get_settings


@pytest.fixture
def config(monkeypatch):
    monkeypatch.setattr(get_settings(), 'ai_cache_seconds', 86400)
    monkeypatch.setattr(get_settings(), 'ai_retry_attempts', 3)
    storage.init_db()
    return dict(provider_id=uuid.uuid4().hex,provider='Test provider',model='model-v1',
                api_base='https://models.example/v1',api_key='private-test-key',nvidia_thinking=False)


def invoke(config, send, **kwargs):
    return inference.run_inference(config,[{'role':'user','content':'Explain the source.'}],send,
                                   token_limit=100,timeout=5,**kwargs)


def test_persistent_cache_and_scope(config):
    calls=[]
    def send(timeout):
        calls.append(timeout)
        return dict(content='OK',model='actual',usage={'total_tokens':12},estimated_cost=None)
    first=invoke(config,send,scope='one')
    second=invoke(config,send,scope='one')
    assert len(calls)==1 and second['inference_cache_hit']
    invoke(config,send,scope='two')
    invoke(dict(config,model='different-model'),send,scope='one')
    assert len(calls)==3
    inference.invalidate_cache(first['inference_cache_key'])
    invoke(config,send,scope='one')
    assert len(calls)==4
    metrics=inference.metrics()
    assert metrics['cache_hits']==1 and metrics['total_tokens']==48
    assert metrics['estimated_cost'] is None
    assert 'raw_content' not in str(metrics) and 'private-test-key' not in str(metrics)


def test_singleflight_and_concurrency_bound(config, monkeypatch):
    monkeypatch.setattr(get_settings(),'ai_max_concurrent',2)
    guard=threading.Lock();counts={'calls':0,'active':0,'max':0}
    def send(timeout):
        with guard:
            counts['calls']+=1;counts['active']+=1;counts['max']=max(counts['max'],counts['active'])
        time.sleep(.06)
        with guard: counts['active']-=1
        return dict(content='OK',usage={})
    with ThreadPoolExecutor(max_workers=6) as pool:
        results=list(pool.map(lambda _:invoke(config,send),range(6)))
    assert counts['calls']==1 and sum(r['inference_cache_hit'] for r in results)==5
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda i:invoke(config,send,scope=str(i)),range(6)))
    assert counts['max']==2


def test_transient_retry_and_circuit_recovery(config, monkeypatch):
    monkeypatch.setattr(inference,'sleep',lambda duration:None)
    monkeypatch.setattr(get_settings(),'ai_circuit_failures',1)
    calls=[]
    def succeeds(timeout):
        calls.append(1)
        if len(calls)==1:raise ProviderError('Temporary outage',retryable=True)
        return dict(content='Recovered',usage={})
    assert invoke(config,succeeds,cache=False)['content']=='Recovered' and len(calls)==2
    failed=[]
    def fails(timeout):
        failed.append(1);raise ProviderError('Temporary outage',retryable=True)
    with pytest.raises(ProviderError,match='Temporary outage'):invoke(config,fails,cache=False)
    assert len(failed)==3
    with pytest.raises(ProviderError,match='circuit'):invoke(config,fails,cache=False)
    assert len(failed)==3
    clock=inference.monotonic
    monkeypatch.setattr(inference,'monotonic',lambda:clock()+31)
    assert invoke(config,lambda _:dict(content='OK',usage={}),cache=False)['content']=='OK'
    assert not inference.metrics()['circuits']


def test_permanent_errors_are_not_retried_and_cache_bypass_is_real(config):
    calls=[]
    def fails(timeout):
        calls.append(1);raise ProviderError('Rejected API key')
    with pytest.raises(ProviderError,match='API key'):invoke(config,fails)
    assert len(calls)==1
    def success(timeout):
        calls.append(1);return dict(content='OK',usage={})
    invoke(config,success,cache=False,retries=0)
    invoke(config,success,cache=False,retries=0)
    assert len(calls)==3
    with storage.session_scope() as session:
        assert session.query(inference.InferenceCacheRow).count()==0
