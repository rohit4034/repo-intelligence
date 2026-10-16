"""Bounded provider execution, durable caching, transient retries and circuit breaking."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import logging
import math
import random
import threading
from time import monotonic, sleep, time
import uuid
import weakref

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from . import storage
from .providers import ProviderError
from .settings import get_settings

logger = logging.getLogger('repo_intelligence.inference')
PROMPT_VERSION = 'provider-gateway-v1'
_guard = threading.Lock()
_key_locks = weakref.WeakValueDictionary()
_limits = {}
_circuits = {}


class InferenceCacheRow(storage.Base):
    __tablename__ = 'inference_cache'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True, default='')
    expires_at: Mapped[int] = mapped_column(Integer, index=True)
    payload: Mapped[dict] = mapped_column(storage.json_type())


class InferenceEventRow(storage.Base):
    __tablename__ = 'inference_events'
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True, default='')
    created_at: Mapped[int] = mapped_column(Integer, index=True)
    provider: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(250))
    metadata_json: Mapped[dict] = mapped_column(storage.json_type())


def invalidate_cache(key):
    if key:
        with storage.session_scope() as session:
            session.query(InferenceCacheRow).filter_by(id=key).delete()
            session.commit()


def _identity(config):
    return hashlib.sha256(json.dumps([config['provider_id'], config['api_base'], config['model'],
                                     hashlib.sha256(config['api_key'].encode()).hexdigest()]).encode()).hexdigest()


def _record(config, scope, operation, started, status, attempts=0, result=None, error=''):
    result = result or {}
    metadata = dict(operation=operation, status=status, cache_hit=status == 'cache_hit', attempts=attempts,
                    latency_ms=round((monotonic()-started)*1000), usage=result.get('usage', {}),
                    estimated_cost=result.get('estimated_cost'), error=error,
                    provider_model=result.get('model'), prompt_version=PROMPT_VERSION)
    logger.info(json.dumps(dict(event='ai_request', provider=config['provider'], model=config['model'], **metadata)))
    with storage.session_scope() as session:
        session.add(InferenceEventRow(id=uuid.uuid4().hex, project_id=scope or '', created_at=int(time()),
                    provider=config['provider'], model=config['model'],
                    metadata_json=dict(metadata, raw_content=result.get('content', '')[:48000])))
        session.commit()


def _permit(identity):
    now = monotonic()
    with _guard:
        state = _circuits.get(identity)
        if not state:
            return
        if state['until'] > now:
            raise ProviderError(f"The provider circuit is temporarily paused after repeated failures. Retry in {math.ceil(state['until']-now)} seconds.")
        if state['until']:
            if state.get('probe'):
                raise ProviderError('The provider is being checked after repeated failures. Retry shortly.')
            state['probe'] = True


def _outcome(identity, failed, config):
    settings = get_settings()
    with _guard:
        if not failed:
            _circuits.pop(identity, None)
            return
        state = _circuits.setdefault(identity, dict(failures=0, until=0, probe=False,
                                     provider=config['provider'], model=config['model']))
        state['failures'] += 1
        state['probe'] = False
        if state['failures'] >= settings.ai_circuit_failures:
            state['until'] = monotonic()+settings.ai_circuit_seconds


def run_inference(config, messages, send, *, token_limit, timeout, scope='', operation='questions', cache=True, retries=None):
    settings = get_settings()
    started = monotonic()
    identity = _identity(config)
    key = hashlib.sha256(json.dumps([PROMPT_VERSION, identity, scope, messages, token_limit,
                                   config.get('nvidia_thinking', False)], sort_keys=True).encode()).hexdigest()
    with _guard:
        lock = _key_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _key_locks[key] = lock
        limiter = _limits.setdefault(settings.ai_max_concurrent, threading.BoundedSemaphore(settings.ai_max_concurrent))
    # Identical concurrent requests share one upstream result.
    if not lock.acquire(timeout=min(5, timeout)):
        _record(config, scope, operation, started, 'queue_timeout', error='Identical request is still running.')
        raise ProviderError('An identical AI request is still running. Retry shortly.')
    try:
        if cache and settings.ai_cache_seconds:
            with storage.session_scope() as session:
                row = session.get(InferenceCacheRow, key)
                hit = dict(row.payload) if row and row.expires_at > int(time()) else None
            if hit:
                hit.update(inference_cache_key=key, inference_cache_hit=True)
                _record(config, scope, operation, started, 'cache_hit', result=hit)
                return hit
        try:
            _permit(identity)
        except ProviderError as exc:
            _record(config, scope, operation, started, 'circuit_open', error=str(exc))
            raise
        if not limiter.acquire(timeout=min(5, timeout)):
            _record(config, scope, operation, started, 'queue_timeout', error='AI concurrency limit reached.')
            # Release an admitted half-open probe without registering an upstream failure.
            with _guard:
                if identity in _circuits:
                    _circuits[identity]['probe'] = False
            raise ProviderError('AI requests are busy. Retry shortly; source evidence remains available.')
        attempts = 0
        deadline = monotonic()+timeout
        try:
            limit = settings.ai_retry_attempts if retries is None else retries+1
            while attempts < limit:
                attempts += 1
                try:
                    result = send(max(.1, deadline-monotonic()))
                    _outcome(identity, False, config)
                    if cache and settings.ai_cache_seconds and result.get('content', '').strip():
                        with storage.session_scope() as session:
                            row = session.get(InferenceCacheRow, key)
                            if row:
                                row.payload, row.expires_at = result, int(time())+settings.ai_cache_seconds
                            else:
                                session.add(InferenceCacheRow(id=key, project_id=scope or '',
                                    expires_at=int(time())+settings.ai_cache_seconds, payload=result))
                            session.commit()
                    result = dict(result, inference_cache_key=key if cache else None, inference_cache_hit=False)
                    _record(config, scope, operation, started, 'success', attempts, result)
                    return result
                except ProviderError as exc:
                    transient = getattr(exc, 'retryable', False)
                    delay = max(.5*2**(attempts-1)+random.uniform(0, .15), getattr(exc, 'retry_after', 0) or 0)
                    if not transient or attempts >= limit or monotonic()+delay >= deadline:
                        _outcome(identity, transient, config)
                        _record(config, scope, operation, started, 'error', attempts, error=str(exc))
                        raise
                    sleep(delay)
        finally:
            limiter.release()
    finally:
        lock.release()


def complete_batch(provider_factory, prompts, concurrency=None):
    with ThreadPoolExecutor(max_workers=min(concurrency or get_settings().ai_max_concurrent, 16)) as executor:
        return list(executor.map(lambda messages: provider_factory().complete(messages), prompts))


def metrics():
    with storage.session_scope() as session:
        rows = session.query(InferenceEventRow).filter(InferenceEventRow.created_at >= int(time())-86400).order_by(InferenceEventRow.created_at.desc()).limit(2000).all()
        events = [dict(id=row.id, created_at=row.created_at, provider=row.provider, model=row.model,
                       **{key: value for key, value in row.metadata_json.items() if key != 'raw_content'}) for row in rows]
    latencies = sorted(e['latency_ms'] for e in events if e['status'] != 'cache_hit')
    costs = [e['estimated_cost'] for e in events if e['estimated_cost'] is not None and e['status'] != 'cache_hit']
    with _guard:
        circuits = [dict(provider=s['provider'], model=s['model'], failures=s['failures'],
                         retry_in_seconds=max(0, math.ceil(s['until']-monotonic())), half_open=s.get('probe', False))
                    for s in _circuits.values() if s['until']]
    return dict(window_hours=24, sampled_events=len(events), event_limit=2000,
                requests=len(events), cache_hits=sum(e['cache_hit'] for e in events),
                errors=sum(e['status'] in {'error','circuit_open','queue_timeout'} for e in events),
                total_tokens=sum((e.get('usage') or {}).get('total_tokens', 0) or 0 for e in events if not e['cache_hit']),
                p95_latency_ms=latencies[min(len(latencies)-1, int(len(latencies)*.95))] if latencies else 0,
                estimated_cost=sum(costs) if costs else None, costed_requests=len(costs),
                circuits=circuits, recent=events[:20])
