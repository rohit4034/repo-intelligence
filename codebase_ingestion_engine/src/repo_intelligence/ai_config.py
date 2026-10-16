"""Admin-managed OpenAI-compatible providers, approved models, and task routing."""
from __future__ import annotations
import ipaddress
import socket
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional
from urllib.parse import urlsplit
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy import Boolean, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from . import storage
from .settings import get_settings

Purpose = Literal['questions', 'documentation']
class ConfigurationError(ValueError): pass

class ProviderRow(storage.Base):
    __tablename__='ai_providers'
    id: Mapped[str]=mapped_column(String(64),primary_key=True)
    name: Mapped[str]=mapped_column(String(100))
    base_url: Mapped[str]=mapped_column(Text)
    encrypted_key: Mapped[str]=mapped_column(Text,default='')
    enabled: Mapped[bool]=mapped_column(Boolean,default=True)
    options: Mapped[dict]=mapped_column(storage.json_type(),default=dict)

class ModelRow(storage.Base):
    __tablename__='ai_models'
    id: Mapped[str]=mapped_column(String(64),primary_key=True)
    provider_id: Mapped[str]=mapped_column(String(64),index=True)
    name: Mapped[str]=mapped_column(String(100))
    model_id: Mapped[str]=mapped_column(String(250))
    enabled: Mapped[bool]=mapped_column(Boolean,default=True)

class RoutingRow(storage.Base):
    __tablename__='ai_routing'
    id: Mapped[str]=mapped_column(String(32),primary_key=True)
    payload: Mapped[dict]=mapped_column(storage.json_type())

class ProviderInput(BaseModel):
    name: str=Field(min_length=1,max_length=100)
    base_url: str=Field(min_length=8,max_length=500)
    api_key: Optional[SecretStr]=Field(default=None,repr=False)
    enabled: bool=True
    nvidia_thinking: bool=False
    @field_validator('name','base_url')
    @classmethod
    def clean(cls,value):
        value=value.strip()
        if not value: raise ValueError('Required')
        return value

class ModelInput(BaseModel):
    provider_id: str=Field(min_length=1,max_length=64)
    name: str=Field(min_length=1,max_length=100)
    model_id: str=Field(min_length=1,max_length=250,pattern=r'^[a-zA-Z0-9][a-zA-Z0-9_./:@+\-]*$')
    enabled: bool=True
    @field_validator('name','model_id')
    @classmethod
    def clean(cls,value):
        value=value.strip()
        if not value: raise ValueError('Required')
        return value

class RoutingInput(BaseModel):
    questions: str=Field(min_length=1,max_length=64)
    documentation: str=Field(min_length=1,max_length=64)


def validate_endpoint(value, resolve=True):
    try:
        url=urlsplit(value)
        port=url.port
    except ValueError:
        raise ConfigurationError('The provider API URL is invalid.') from None
    if url.scheme!='https' or not url.hostname or url.username or url.password or url.query or url.fragment or port not in {None,443}:
        raise ConfigurationError('Use a public HTTPS API base URL without credentials, query parameters, or a custom port.')
    if resolve:
        try: addresses={entry[4][0] for entry in socket.getaddrinfo(url.hostname,443,type=socket.SOCK_STREAM)}
        except OSError: raise ConfigurationError('The provider hostname could not be resolved.') from None
        if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
            raise ConfigurationError('Provider endpoints must resolve to public addresses.')
    return value.rstrip('/')


def _cipher():
    key=get_settings().ai_credentials_key
    try: return Fernet(key.encode())
    except (ValueError,TypeError): raise ConfigurationError('Provider credential storage is not configured on the server.') from None


def provider_key(row):
    if row.encrypted_key:
        try: return _cipher().decrypt(row.encrypted_key.encode()).decode()
        except InvalidToken: raise ConfigurationError('This provider credential cannot be decrypted. Ask an administrator to replace it.') from None
    settings=get_settings()
    return settings.nvidia_api_key if row.id=='nvidia' else settings.groq_api_key if row.id=='groq' else ''


def ensure_defaults(session):
    settings=get_settings()
    defaults=[('nvidia','NVIDIA',settings.nvidia_base_url,True),('groq','Groq',settings.groq_base_url,False)]
    for identifier,name,url,thinking in defaults:
        if not session.get(ProviderRow,identifier):
            session.add(ProviderRow(id=identifier,name=name,base_url=url,options={'nvidia_thinking':thinking}))
    session.flush()
    if not session.get(ModelRow,'builtin-nvidia'):
        session.add(ModelRow(id='builtin-nvidia',provider_id='nvidia',name='Nemotron',model_id=settings.chat_model))
    if settings.groq_model and not session.get(ModelRow,'builtin-groq'):
        session.add(ModelRow(id='builtin-groq',provider_id='groq',name='GPT-OSS 120B' if settings.groq_model=='openai/gpt-oss-120b' else 'Groq default',model_id=settings.groq_model))
    session.flush()
    if not session.get(RoutingRow,'defaults'):
        default='builtin-groq' if settings.chat_provider=='groq' and settings.groq_model else 'builtin-nvidia'
        session.add(RoutingRow(id='defaults',payload={'questions':default,'documentation':default}))
    session.commit()


def initialize():
    with storage.session_scope() as session:
        storage.lock_writes(session);ensure_defaults(session)


def public_provider(row):
    try: configured=bool(provider_key(row));error=''
    except ConfigurationError as exc: configured=False;error=str(exc)
    return dict(id=row.id,name=row.name,base_url=row.base_url,enabled=row.enabled,configured=configured,
                credential_source='saved' if row.encrypted_key else 'server' if configured else 'missing',
                nvidia_thinking=row.options.get('nvidia_thinking',False),error=error)


def configuration(admin=False):
    initialize()
    with storage.session_scope() as session:
        providers={row.id:public_provider(row) for row in session.query(ProviderRow).all()}
        models=[dict(id=row.id,name=row.name,model_id=row.model_id,provider_id=row.provider_id,
                     provider_name=providers[row.provider_id]['name'],enabled=row.enabled,
                     ready=row.enabled and providers[row.provider_id]['enabled'] and providers[row.provider_id]['configured']) for row in session.query(ModelRow).all()]
        defaults=session.get(RoutingRow,'defaults').payload
        result=dict(defaults=defaults,models=models if admin else [row for row in models if row['enabled']],ai_enabled=get_settings().ai_enabled)
        if admin: result.update(providers=list(providers.values()),credential_storage_ready=bool(get_settings().ai_credentials_key))
        return result


def save_provider(change, identifier=None):
    url=validate_endpoint(change.base_url)
    encrypted=None
    if change.api_key and change.api_key.get_secret_value().strip():
        key=change.api_key.get_secret_value().strip()
        if len(key)>10000 or any(char in key for char in '\r\n'):
            raise ConfigurationError('The API key is invalid.')
        encrypted=_cipher().encrypt(key.encode()).decode()
    initialize()
    with storage.session_scope() as session:
        storage.lock_writes(session)
        row=session.get(ProviderRow,identifier) if identifier else None
        if identifier and not row: raise ConfigurationError('Provider not found.')
        if not row:
            row=ProviderRow(id=uuid.uuid4().hex,encrypted_key='');session.add(row)
        if not change.enabled:
            used={v for v in session.get(RoutingRow,'defaults').payload.values()}
            if session.query(ModelRow).filter(ModelRow.provider_id==row.id,ModelRow.id.in_(used)).first():
                raise ConfigurationError('Choose different task defaults before disabling this provider.')
        if row.base_url and row.base_url != url and encrypted is None:
            raise ConfigurationError('Supply a new API key when changing the provider endpoint.')
        row.name,row.base_url,row.enabled=change.name,url,change.enabled
        row.options={'nvidia_thinking':change.nvidia_thinking}
        if encrypted is not None: row.encrypted_key=encrypted
        session.commit()
        return public_provider(row)


def save_model(change, identifier=None):
    initialize()
    with storage.session_scope() as session:
        storage.lock_writes(session)
        if not session.get(ProviderRow,change.provider_id): raise ConfigurationError('Provider not found.')
        row=session.get(ModelRow,identifier) if identifier else None
        if identifier and not row: raise ConfigurationError('Model not found.')
        if not row: row=ModelRow(id=uuid.uuid4().hex)
        if not change.enabled and row.id in session.get(RoutingRow,'defaults').payload.values():
            raise ConfigurationError('Choose different task defaults before disabling this model.')
        duplicate=session.query(ModelRow).filter_by(provider_id=change.provider_id,model_id=change.model_id).first()
        if duplicate and duplicate.id!=row.id: raise ConfigurationError('This model is already registered for that provider.')
        row.provider_id,row.name,row.model_id,row.enabled=change.provider_id,change.name,change.model_id,change.enabled
        session.add(row)
        session.commit()
        return dict(id=row.id,name=row.name,model_id=row.model_id,provider_id=row.provider_id,enabled=row.enabled)


def resolve_model(purpose='questions',identifier=None,require_key=True):
    initialize()
    with storage.session_scope() as session:
        identifier=identifier or session.get(RoutingRow,'defaults').payload[purpose]
        model=session.get(ModelRow,identifier)
        if not model or not model.enabled: raise ConfigurationError('This model is not available. Choose an approved model in Settings.')
        provider=session.get(ProviderRow,model.provider_id)
        if not provider or not provider.enabled: raise ConfigurationError('This model’s provider is disabled.')
        key=provider_key(provider)
        if require_key and not key: raise ConfigurationError('This provider has no API key. Ask an administrator to configure it in Settings.')
        return dict(id=model.id,model=model.model_id,name=model.name,provider_id=provider.id,provider=provider.name,
                    api_base=provider.base_url,api_key=key,nvidia_thinking=provider.options.get('nvidia_thinking',False))


def save_routing(change,user_id):
    for identifier in (change.questions,change.documentation): resolve_model(identifier=identifier)
    with storage.session_scope() as session:
        storage.lock_writes(session)
        # Validate again under the write lock so a concurrent disable cannot win.
        for identifier in (change.questions,change.documentation):
            model=session.get(ModelRow,identifier);provider=session.get(ProviderRow,model.provider_id)
            if not model.enabled or not provider.enabled or not provider_key(provider): raise ConfigurationError('Choose an enabled model with a configured provider.')
        row=session.get(RoutingRow,'defaults')
        row.payload={**change.model_dump(),'updated_by':user_id,'updated_at':datetime.now(timezone.utc).isoformat()}
        session.commit()
    return configuration(admin=True)
