from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from pydantic import BaseModel, field_validator, Field

from .capabilities import (
    answer_question,
    diagram_payload,
    flow_explanation,
    function_documentation,
    graph_payload,
    impact_analysis,
    review_diff,
)
from .settings import get_settings
from .storage import ArtifactStore, JobStore, init_db
from .worker import process_job
from .repositories import analyze_repository, github_url
from .auth import router as auth_router, current_user
from .github_connection import router as github_router, repository_access, GitHubJobRow
from .retrieval import SearchRequest, retrieve, answer, index_project, index_status, SearchVectorRow, SearchIndexRow, AITraceRow
from . import storage as db
from .reports import ReportRequest, ReportRow, generate_report
from . import ai_config
from .providers import LiteLLMTextProvider, ProviderError
from .architecture import ArchitectureRequest, ArchitectureRow, generate_architecture, saved_architecture
from .inference import InferenceCacheRow, InferenceEventRow
from .conversations import (ConversationRow, ChatMessageRow, create_conversation, list_conversations,
                            conversation_history, chat_turn)


class IngestRequest(BaseModel):
    repo_url: str
    project_id: Optional[str] = None
    github_connection: bool = False
    share_with_workspace: bool = False

    @field_validator("repo_url")
    @classmethod
    def validate_repo_url(cls, value: str) -> str:
        return github_url(value)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    model_id: Optional[str] = Field(default=None, max_length=64)
    conversation_id: Optional[str] = Field(default=None, min_length=32, max_length=32, pattern=r'^[a-f0-9]+$')
    request_id: Optional[str] = Field(default=None, min_length=1, max_length=64)


class BatchChatRequest(BaseModel):
    questions: list[ChatRequest] = Field(min_length=1, max_length=8)


class ProjectEdit(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Project name is required')
        return value


class ReviewRequest(BaseModel):
    diff: str


settings = get_settings()
store = ArtifactStore()
jobs = JobStore()
app = FastAPI(title=settings.app_name)


class ApiKeyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path == "/health":
            return await call_next(request)
        supplied_key = request.headers.get("x-repo-intelligence-key")
        if settings.backend_api_key and supplied_key != settings.backend_api_key:
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        public = {"/auth/status", "/auth/signup", "/auth/signin", "/auth/signout", "/auth/verify-email", "/auth/resend-verification"}
        if request.url.path not in public:
            user = current_user(request)
            if not user:
                return JSONResponse({"detail": "Please sign in."}, status_code=401)
            if user['role'] == 'viewer' and request.method not in {'GET', 'HEAD', 'OPTIONS'}:
                return JSONResponse({"detail": "Your role allows viewing only."}, status_code=403)
        return await call_next(request)


app.add_middleware(ApiKeyMiddleware)
app.include_router(auth_router)
app.include_router(github_router)


@app.middleware('http')
async def monitor_requests(request: Request, call_next):
    from .operations import record_event
    import logging
    import uuid
    incident = uuid.uuid4().hex
    try:
        response = await call_next(request)
    except Exception as error:
        logging.getLogger(__name__).error('request_failed incident=%s error_type=%s', incident, type(error).__name__)
        route = request.scope.get('route')
        record_event('request_failed', incident, getattr(route, 'path', 'unmatched'), type(error).__name__)
        response = JSONResponse({'detail': 'The request failed. Try again or contact an administrator.', 'incident_id': incident}, status_code=500)
    else:
        if response.status_code >= 500:
            route = request.scope.get('route')
            record_event('request_failed', incident, getattr(route, 'path', 'unmatched'), 'HTTP' + str(response.status_code))
    response.headers['x-request-id'] = incident
    return response

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup() -> None:
    init_db()
    ai_config.initialize()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/projects")
def ingest_project(request: IngestRequest, background_tasks: BackgroundTasks, http_request: Request) -> dict:
    token = _import_connection(request, http_request)
    try:
        artifact = analyze_repository(request.repo_url, request.project_id, **({'access_token': token} if token else {}))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    store.save(artifact)
    background_tasks.add_task(index_project, artifact)
    return {
        "project_id": artifact.project_id,
        "name": artifact.repo_name,
        "stats": {
            "files": len(artifact.files),
            "functions": len(artifact.functions),
            "nodes": len(artifact.nodes),
            "edges": len(artifact.edges),
            "quality_findings": len(artifact.quality_findings),
        },
    }


@app.post("/jobs")
def create_job(request: IngestRequest, background_tasks: BackgroundTasks, http_request: Request) -> dict:
    _import_connection(request, http_request)
    user_id = current_user(http_request)['id'] if request.github_connection else None
    job = jobs.create(request.repo_url, request.project_id, github_user_id=user_id)
    if settings.ingestion_mode == "inline":
        background_tasks.add_task(process_job, job["id"])
    return job


@app.get("/jobs")
def list_jobs() -> list[dict]:
    jobs.recover_interrupted()
    return jobs.list()


@app.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    jobs.recover_interrupted()
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


def _import_connection(change: IngestRequest, request: Request):
    if not change.github_connection:
        return None
    if not change.share_with_workspace:
        raise HTTPException(422, 'Confirm that this repository may be shared with all workspace members.')
    from .github_connection import connection_token
    user_id = current_user(request)['id']
    repository_access(change.repo_url, user_id)
    return connection_token(user_id)


@app.post('/jobs/{job_id}/retry')
def retry_job(job_id: str, request: Request, background_tasks: BackgroundTasks):
    user = current_user(request)
    with db.session_scope() as session:
        credential = session.get(GitHubJobRow, job_id)
        if credential and credential.user_id != user['id']:
            raise HTTPException(403, 'Only the account that connected GitHub can retry this import.')
    jobs.recover_interrupted()
    try:
        job = jobs.retry(job_id)
    except KeyError:
        raise HTTPException(404, 'Job not found') from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    if settings.ingestion_mode == 'inline':
        background_tasks.add_task(process_job, job['id'])
    return job


@app.get('/operations/status')
def operations_status(request: Request):
    if current_user(request)['role'] != 'admin':
        raise HTTPException(403, 'Administrator access required.')
    from .operations import status
    return status()


@app.get("/projects")
def list_projects() -> list[dict]:
    return store.list_projects()


@app.get("/projects/{project_id}")
def get_project(project_id: str) -> dict:
    artifact = _artifact(project_id)
    return artifact.model_dump(mode="json")


@app.get("/projects/{project_id}/graph")
def get_graph(project_id: str) -> dict:
    return graph_payload(_artifact(project_id))


@app.get('/projects/{project_id}/tech-stack')
def get_tech_stack(project_id: str):
    from .tech_stack import detect_tech_stack
    return detect_tech_stack(_artifact(project_id))


@app.get("/projects/{project_id}/architecture")
def get_architecture(project_id: str, kind: str = "flowchart") -> dict[str, str]:
    return diagram_payload(_artifact(project_id), kind)


@app.get('/projects/{project_id}/architecture/hybrid')
def get_hybrid_architecture(project_id: str, model_id: Optional[str] = None):
    return saved_architecture(_artifact(project_id), model_id)


@app.post('/projects/{project_id}/architecture/hybrid')
async def create_hybrid_architecture(project_id: str, change: ArchitectureRequest):
    artifact = _artifact(project_id)
    try:
        return await asyncio.wait_for(asyncio.to_thread(
            generate_architecture, artifact, change.model_id, change.refresh), timeout=65)
    except asyncio.TimeoutError:
        raise HTTPException(504, 'Architecture generation timed out. Reload saved results or try another model.') from None
    except ProviderError as error:
        raise HTTPException(422, str(error)) from None


@app.get("/projects/{project_id}/functions")
def get_functions(project_id: str) -> list[dict]:
    return [fn.model_dump(mode="json") for fn in _artifact(project_id).functions]


@app.get("/projects/{project_id}/quality")
def get_quality(project_id: str) -> list[dict]:
    return [finding.model_dump(mode="json") for finding in _artifact(project_id).quality_findings]


@app.get("/projects/{project_id}/hotspots")
def get_hotspots(project_id: str) -> list[dict]:
    return [hotspot.model_dump(mode="json") for hotspot in _artifact(project_id).hotspots]


@app.get("/projects/{project_id}/impact")
def get_impact(project_id: str, symbol_id: str) -> dict:
    return impact_analysis(_artifact(project_id), symbol_id)


@app.get("/projects/{project_id}/flows")
def get_flow(project_id: str, entrypoint_id: str) -> dict:
    return flow_explanation(_artifact(project_id), entrypoint_id)


@app.get("/projects/{project_id}/docs")
def get_docs(project_id: str, symbol_id: str) -> dict:
    try:
        return function_documentation(_artifact(project_id), symbol_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Symbol not found") from exc


@app.post("/projects/{project_id}/chat")
async def chat(project_id: str, change: ChatRequest, request: Request) -> dict:
    if change.model_id: ai_config.resolve_model('questions', change.model_id)
    artifact = _artifact(project_id)
    user = current_user(request)
    try:
        return await asyncio.wait_for(asyncio.to_thread(chat_turn, artifact, user['id'], change.message,
            change.model_id, change.conversation_id, change.request_id), timeout=90)
    except asyncio.TimeoutError:
        raise HTTPException(504, 'The reply took too long. Reopen the conversation to check whether it finished, then retry if needed.') from None
    except ProviderError as exc:
        raise HTTPException(422, str(exc)) from None


@app.get('/projects/{project_id}/conversations')
def get_conversations(project_id: str, request: Request):
    _artifact(project_id)
    return list_conversations(project_id, current_user(request)['id'])


@app.post('/projects/{project_id}/conversations', status_code=201)
def new_conversation(project_id: str, request: Request):
    _artifact(project_id)
    return create_conversation(project_id, current_user(request)['id'])


@app.get('/projects/{project_id}/conversations/{conversation_id}')
def get_conversation(project_id: str, conversation_id: str, request: Request, before: Optional[int] = None):
    _artifact(project_id)
    return conversation_history(project_id, current_user(request)['id'], conversation_id, before)


@app.post('/projects/{project_id}/chat/batch')
async def batch_chat(project_id: str, change: BatchChatRequest, request: Request):
    artifact = _artifact(project_id)
    user = current_user(request)
    ids = [question.conversation_id for question in change.questions if question.conversation_id]
    if len(ids) != len(set(ids)):
        raise HTTPException(422, 'Questions in a batch must use separate conversations. Follow-ups in the same conversation run sequentially.')
    semaphore = asyncio.Semaphore(settings.ai_max_concurrent)
    async def run(index, question):
        async with semaphore:
            try:
                if question.model_id: ai_config.resolve_model('questions', question.model_id)
                result = await asyncio.to_thread(chat_turn, artifact, user['id'], question.message,
                    question.model_id, question.conversation_id, question.request_id)
                return dict(index=index, ok=True, response=result)
            except HTTPException as exc:
                return dict(index=index, ok=False, error=str(exc.detail))
            except (ProviderError, ai_config.ConfigurationError) as exc:
                return dict(index=index, ok=False, error=str(exc))
    try:
        return {'results': await asyncio.wait_for(asyncio.gather(*(run(i, q) for i, q in enumerate(change.questions))), timeout=95)}
    except asyncio.TimeoutError:
        raise HTTPException(504, 'Some batch replies are still running. Reopen their conversations to inspect completed results.') from None


@app.post("/projects/{project_id}/review")
def review(project_id: str, request: ReviewRequest) -> dict:
    return review_diff(_artifact(project_id), request.diff)


@app.patch('/projects/{project_id}')
def edit_project(project_id: str, change: ProjectEdit):
    with db.session_scope() as session:
        row = session.get(db.ProjectRow, project_id)
        if not row:
            raise HTTPException(404, 'Project not found')
        row.name = change.name
        session.commit()
    return next(project for project in store.list_projects() if project['id'] == project_id)


@app.delete('/projects/{project_id}')
def delete_project(project_id: str, request: Request):
    user = current_user(request)
    if not user or user['role'] != 'admin':
        raise HTTPException(403, 'Only administrators can delete projects.')
    with db.session_scope() as session:
        db.lock_writes(session)
        if not session.get(db.ProjectRow, project_id):
            raise HTTPException(404, 'Project not found')
        active = session.query(db.JobRow).filter(db.JobRow.project_id == project_id, db.JobRow.status.in_(['queued', 'running'])).first()
        indexing = session.get(SearchIndexRow, project_id)
        if active or (indexing and indexing.status == 'indexing'):
            raise HTTPException(409, 'Wait for the current import or search indexing to finish before deleting.')
        for model in [ChatMessageRow, ConversationRow, InferenceCacheRow, InferenceEventRow, ArchitectureRow, ReportRow, SearchVectorRow, SearchIndexRow, AITraceRow, db.ChunkRow, db.FileRow, db.SymbolRow, db.GraphNodeRow, db.GraphEdgeRow, db.FindingRow, db.JobRow]:
            session.query(model).filter(model.project_id == project_id).delete()
        session.query(db.ProjectRow).filter_by(id=project_id).delete()
        session.commit()
    return {'deleted': True}


@app.get('/projects/{project_id}/reports')
def list_reports(project_id: str):
    _artifact(project_id)
    with db.session_scope() as session:
        return [row.payload for row in session.query(ReportRow).filter_by(project_id=project_id).all()][::-1]


@app.post('/projects/{project_id}/reports')
def create_report(project_id: str, request: ReportRequest):
    if request.use_ai and request.model_id: ai_config.resolve_model('documentation', request.model_id)
    return generate_report(_artifact(project_id), request.kind, use_ai=request.use_ai, model_id=request.model_id)


@app.post('/projects/{project_id}/search')
def search_project(project_id: str, request: SearchRequest):
    artifact = _artifact(project_id)
    if request.use_ai and request.model_id:
        ai_config.resolve_model('questions', request.model_id)
    result = retrieve(artifact, request)
    if request.use_ai and result['results']:
        result['explanation'] = answer(artifact, request.query, model_id=request.model_id, retrieval_override=result)
    return result


@app.get('/projects/{project_id}/search/status')
def search_status(project_id: str):
    _artifact(project_id)
    return index_status(project_id)


@app.post('/projects/{project_id}/search/index', status_code=202)
def build_search_index(project_id: str, background_tasks: BackgroundTasks):
    artifact = _artifact(project_id)
    background_tasks.add_task(index_project, artifact)
    return {'status': 'indexing'}


def _artifact(project_id: str):
    artifact = store.get(project_id)
    if not artifact:
        raise HTTPException(status_code=404, detail="Project not found")
    return artifact


@app.exception_handler(ai_config.ConfigurationError)
async def configuration_error(request, exc):
    return JSONResponse({'detail': str(exc)}, status_code=422)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    # Never echo a rejected provider credential in validation responses.
    if request.url.path.startswith('/github/'):
        return JSONResponse({'detail': 'Please restart GitHub authorization from Settings.'}, status_code=422)
    if request.url.path.startswith('/ai/'):
        return JSONResponse({'detail': 'Please check the provider, model, and required fields.'}, status_code=422)
    from fastapi.exception_handlers import request_validation_exception_handler
    return await request_validation_exception_handler(request, exc)


def require_admin(request):
    user=current_user(request)
    if not user or user['role']!='admin': raise HTTPException(403, 'Only administrators can configure AI providers and models.')
    return user


@app.get('/ai/options')
def ai_options():
    return ai_config.configuration()


@app.get('/ai/settings')
def ai_settings(request: Request):
    require_admin(request)
    return ai_config.configuration(admin=True)


@app.get('/ai/metrics')
def ai_metrics(request: Request):
    require_admin(request)
    from .inference import metrics
    return metrics()


@app.put('/ai/settings')
def update_ai_settings(change: ai_config.RoutingInput, request: Request):
    user=require_admin(request)
    return ai_config.save_routing(change,user['id'])


@app.post('/ai/providers', status_code=201)
def add_ai_provider(change: ai_config.ProviderInput, request: Request):
    require_admin(request)
    return ai_config.save_provider(change)


@app.patch('/ai/providers/{provider_id}')
def edit_ai_provider(provider_id: str, change: ai_config.ProviderInput, request: Request):
    require_admin(request)
    return ai_config.save_provider(change, provider_id)


@app.get('/ai/providers/{provider_id}/models')
def discover_ai_models(provider_id: str, request: Request):
    require_admin(request)
    import httpx
    from .provider_http import PublicProviderTransport
    with db.session_scope() as session:
        provider=session.get(ai_config.ProviderRow,provider_id)
        if not provider: raise HTTPException(404,'Provider not found.')
        base=ai_config.validate_endpoint(provider.base_url)
        key=ai_config.provider_key(provider)
        if not key: raise HTTPException(422,'Add an API key before discovering models.')
    try:
        with httpx.Client(transport=PublicProviderTransport(),follow_redirects=False,trust_env=False,timeout=10) as client:
            with client.stream('GET',base+'/models',headers={'Authorization':'Bearer '+key}) as response:
                response.raise_for_status()
                content=b''
                for block in response.iter_bytes():
                    content+=block
                    if len(content)>2000000: raise ValueError('Catalog too large')
        import json
        data=json.loads(content)
        return {'models': sorted({item['id'] for item in data['data'] if isinstance(item.get('id'),str)})[:1000]}
    except Exception:
        raise HTTPException(422,'Could not load the provider catalog. Check its endpoint and key, or enter a model ID manually.') from None


@app.post('/ai/models', status_code=201)
def add_ai_model(change: ai_config.ModelInput, request: Request):
    require_admin(request)
    return ai_config.save_model(change)


@app.patch('/ai/models/{model_id}')
def edit_ai_model(model_id: str, change: ai_config.ModelInput, request: Request):
    require_admin(request)
    return ai_config.save_model(change, model_id)


MODEL_TEST_TIMEOUT_SECONDS = 25


@app.post('/ai/models/{model_id}/test')
async def test_ai_model(model_id: str, request: Request):
    require_admin(request)
    def probe():
        selection=ai_config.resolve_model(identifier=model_id)
        result=LiteLLMTextProvider(selection=selection,token_limit=256,cache=False,retries=0,operation='connection_test').complete([{'role':'user','content':'Reply with OK.'}])
        if not result['content'].strip():
            raise ProviderError('The provider returned no text. The model may have used the response limit for reasoning. Try again or choose another model.')
        return {'ok':True,'model':selection['model'],'provider':selection['provider'],'provider_model':result['model']}
    try:
        return await asyncio.wait_for(asyncio.to_thread(probe), timeout=MODEL_TEST_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        raise HTTPException(504,'Connection test timed out. The provider did not respond in time. Try again or check its availability.') from None
    except ProviderError as error:
        raise HTTPException(422,str(error)) from None
