"""Provider boundary: product services depend on these interfaces only."""
from typing import Protocol
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from .settings import get_settings


class ProviderError(RuntimeError):
    def __init__(self, message, retryable=False, retry_after=0):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after


class EmbeddingProvider(Protocol):
    model: str
    def embed(self, texts: list[str], input_type: str) -> list[list[float]]: ...


class TextInferenceProvider(Protocol):
    def complete(self, messages: list[dict]) -> dict: ...


class NvidiaEmbeddingProvider:
    def __init__(self):
        self.settings = get_settings()
        self.model = self.settings.embedding_model

    def embed(self, texts, input_type='passage'):
        if not self.settings.nvidia_api_key:
            raise ProviderError('NVIDIA is not configured.')
        body = {'model': self.model, 'input': texts, 'input_type': input_type,
                'encoding_format': 'float', 'truncate': 'END'}
        request = Request(self.settings.nvidia_base_url.rstrip('/') + '/embeddings',
                          data=json.dumps(body).encode(), headers={'Content-Type': 'application/json',
                          'Authorization': 'Bearer ' + self.settings.nvidia_api_key})
        try:
            with urlopen(request, timeout=self.settings.ai_timeout_seconds) as response:
                result = json.load(response)
            entries = sorted(result['data'], key=lambda item: item['index'])
            vectors = [entry['embedding'] for entry in entries]
            if len(vectors) != len(texts) or not vectors or not all(vectors):
                raise ProviderError('The embedding provider returned incomplete vectors.')
            return vectors
        except (HTTPError, URLError, TimeoutError, KeyError, ValueError):
            raise ProviderError('The embedding provider is unavailable. Graph and keyword search remain available.') from None


def provider_error(error):
    import httpx
    if isinstance(error, ProviderError):
        return error
    status = getattr(error, 'status_code', None)
    timeout = isinstance(error, (TimeoutError, httpx.TimeoutException)) or 'Timeout' in type(error).__name__
    connection = isinstance(error, httpx.TransportError) or 'Connection' in type(error).__name__
    retryable = timeout or connection or status in {408, 429} or isinstance(status, int) and status >= 500
    retry_after = 0
    response = getattr(error, 'response', None)
    if response is not None:
        try: retry_after = max(0, float(response.headers.get('retry-after', 0)))
        except (TypeError, ValueError): pass
    if timeout:
        message = 'The provider timed out. Try again or check its availability.'
    elif status == 401:
        message = 'The provider rejected the API key. Update the key in Settings.'
    elif status == 403:
        message = 'The provider denied access. Check that the key can use this model.'
    elif status == 404:
        message = 'The provider could not find the model. Check the model ID and API base URL.'
    elif status == 429:
        message = 'The provider rate limit or quota was reached. Check your quota and try again.'
    elif status in {400, 422}:
        message = 'The provider rejected the request. Check the model ID and compatibility settings.'
    elif isinstance(status, int) and status >= 500:
        message = 'The provider is temporarily unavailable. Try again later.'
    elif connection:
        message = 'Could not connect to the provider. Check its endpoint and network availability.'
    else:
        message = 'The selected model is unavailable. Try again or check the provider configuration.'
    return ProviderError(message, retryable=retryable, retry_after=retry_after)


class LiteLLMTextProvider:
    def __init__(self, purpose='questions', model_id=None, selection=None, token_limit=None, timeout_seconds=None,
                 cache=True, retries=None, scope='', operation=None):
        self.purpose, self.model_id, self.selection = purpose, model_id, selection
        self.token_limit, self.timeout_seconds = token_limit, timeout_seconds
        self.cache, self.retries, self.scope = cache, retries, scope
        self.operation = operation or purpose

    def complete(self, messages):
        import os
        os.environ.setdefault('LITELLM_LOCAL_MODEL_COST_MAP', 'true')
        try:
            import litellm
            import httpx
            from openai import OpenAI
        except ImportError:
            raise ProviderError('AI client dependencies are not installed on the server.') from None
        from .provider_http import PublicProviderTransport
        from .ai_config import resolve_model, validate_endpoint, ConfigurationError
        from .inference import run_inference
        settings = get_settings()
        config = self.selection or resolve_model(self.purpose, self.model_id)
        try:
            validate_endpoint(config['api_base'])
            if not config['api_key']:
                raise ConfigurationError('The provider has no API key.')
        except ConfigurationError as error:
            raise ProviderError(str(error)) from None
        extra = {'extra_body': {'chat_template_kwargs': {'enable_thinking': False}}} if config['nvidia_thinking'] else {}
        def send(attempt_timeout):
            try:
                with httpx.Client(transport=PublicProviderTransport(), follow_redirects=False, trust_env=False, timeout=attempt_timeout) as transport:
                    client = OpenAI(api_key=config['api_key'], base_url=config['api_base'], http_client=transport, max_retries=0)
                    result = litellm.completion(model='openai/' + config['model'],
                        api_base=config['api_base'], api_key=config['api_key'], client=client,
                        messages=messages, temperature=0.2, max_tokens=self.token_limit or settings.ai_max_tokens,
                        timeout=attempt_timeout, num_retries=0, **extra)
                hidden = getattr(result, '_hidden_params', {}) or {}
                return {'content': result.choices[0].message.content or '', 'model': result.model,
                        'usage': result.usage.model_dump() if result.usage else {},
                        'estimated_cost': hidden.get('response_cost') if isinstance(hidden, dict) else None}
            except Exception as error:
                raise provider_error(error) from None
        return run_inference(config, messages, send, token_limit=self.token_limit or settings.ai_max_tokens,
                             timeout=self.timeout_seconds or settings.ai_timeout_seconds, scope=self.scope,
                             operation=self.operation, cache=self.cache, retries=self.retries)

    def complete_batch(self, prompts, concurrency=None):
        from .inference import complete_batch
        return complete_batch(lambda: self, prompts, concurrency)
