export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL || "/api/backend";

export type ProjectSummary = {
  id: string;
  name: string;
  repo_path: string;
  status: string;
  updated_at: string;
  tech_stack?: TechStack;
  analysis_warnings?: string[];
  stats: {
    files: number;
    functions: number;
    nodes: number;
    edges: number;
    quality_findings: number;
  };
};

export type Technology = {id:string;name:string;category:string;versions:string[];basis:'declared'|'imported'|'source';evidence:{source:string;file_path:string;detail:string}[]};
export type TechStack = {items:Technology[];catalog_version:number;note:string};
export type ChatResponse = {answer:string;evidence:Evidence[];warnings?:string[];mode?:string;model?:string;provider?:string;conversation_id?:string;context_messages?:number;cache_hit?:boolean};
export type Conversation = {id:string;project_id:string;title:string;turns:number;created_at:string;updated_at:string;snapshot_at:string};
export type ChatMessage = {id:string;sequence:number;role:'user'|'assistant';text:string;created_at:string;response?:ChatResponse|null};
export type ConversationHistory = {conversation:Conversation;messages:ChatMessage[];has_more:boolean;next_before:number|null};
export type AIMetrics = {requests:number;cache_hits:number;errors:number;total_tokens:number;p95_latency_ms:number;estimated_cost:number|null;sampled_events:number;event_limit:number;circuits:{provider:string;model:string;retry_in_seconds:number}[];recent:{id:string;created_at:number;provider:string;model:string;status:string;attempts:number;latency_ms:number;usage?:{total_tokens?:number}}[]};

export type IngestionJob = {
  id: string;
  project_id: string;
  repo_path: string;
  status: "queued" | "running" | "succeeded" | "failed";
  progress: number;
  message: string;
  error?: string | null;
  result: {
    project_id?: string;
    name?: string;
    stats?: ProjectSummary["stats"];
  };
  created_at: string;
  updated_at: string;
};

export type FunctionRecord = {
  id: string;
  qualified_name: string;
  file_path: string;
  line_start: number;
  line_end: number;
  calls: string[];
  code?: string;
  is_entrypoint?: boolean;
};

export type Finding = {
  id: string;
  type: string;
  severity: string;
  title: string;
  file_path: string;
  line: number;
};

export type Hotspot = {
  symbol_id: string;
  name: string;
  file_path: string;
  fan_in: number;
  fan_out: number;
  churn: number;
  score: number;
};

async function request<T>(path: string, init?: RequestInit, timeoutMs = 115_000): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
      cache: "no-store",
      signal: controller.signal
    });
    if (response.status === 401 && !path.startsWith("/auth/") && typeof window !== "undefined") {
      window.dispatchEvent(new Event("repo-auth-required"));
    }
    if (!response.ok) {
      const body = await response.text();
      let message = body || response.statusText;
      try { const parsed = JSON.parse(body); message = typeof parsed.detail === "string" ? parsed.detail : "Please check the form fields."; if (parsed.incident_id) message += ` Reference: ${parsed.incident_id}`; } catch {}
      throw new Error(message);
    }
    return await response.json() as T;
  } catch (error) {
    if (controller.signal.aborted) throw new Error("The server took too long to respond. Please try again.");
    throw error;
  } finally { clearTimeout(timeout); }
}

export type Account = { id: string; email: string; role: "admin" | "member" | "viewer" };
export type OperationsStatus = {database:string;ingestion_mode:string;jobs:{queued:number;running:number;succeeded:number;failed:number};events:{id:string;created_at:number;kind:string;reference:string;route:string;error_type:string}[];note:string};
export type GitHubStatus = {configured:boolean;connected:boolean;login:string|null;install_url:string;method:string|null;pat_available:boolean;shared_workspace:boolean};
export type GitHubRepository = {id:string;full_name:string;url:string;private:boolean;description:string};

export type RepoGraph = { nodes: {id:string;type:string;name:string;span?:{file_path:string;line_start:number;line_end:number}}[]; edges:{id:string;source:string;target:string;type:string;span?:{file_path:string;line_start:number;line_end:number}}[] };
export type Dependency = {name:string;ecosystem:string;declared:string;resolved:string;latest:string;status:string;reason:string;action:string;source_url:string;manifest:string;used_by:string[];evidence_source?:string;import_names?:string[]};
export type DependencyBasis = {mode:'imports'|'manifest'|'none'|'unknown';title:string;message:string;manifest_files?:string[];lockfiles?:string[];lockfile_status?:string;exact_versions?:number;checked?:number};
export type Report = {dependency_basis?:DependencyBasis;ai_summary?:{answer:string;model?:string;provider?:string;mode:string;warnings:string[];evidence:Evidence[]};id:string;kind:string;title:string;created_at:string;snapshot_at:string;sections:{title:string;body:string}[];dependencies:Dependency[];markdown:string};
export type Evidence = {evidence_id:string;name:string;file_path:string;line_start:number;line_end:number;text:string};
export type SearchResult = {results:Evidence[];warnings:string[];stages:string[];mode:string;effective_mode:string;fallback:boolean;semantic:{provider:string;model:string;status:'ready'|'not_requested'|'not_indexed'|'unavailable'};explanation?:{answer:string;model?:string;provider?:string;mode:string;warnings:string[];evidence:Evidence[]}};
export type AIProvider={id:string;name:string;base_url:string;enabled:boolean;configured:boolean;credential_source:string;nvidia_thinking:boolean;error:string};
export type AIModel={id:string;name:string;model_id:string;provider_id:string;provider_name:string;enabled:boolean;ready:boolean};
export type AIConfig={defaults:{questions:string;documentation:string};models:AIModel[];providers?:AIProvider[];ai_enabled:boolean;credential_storage_ready?:boolean};
export type ProviderDraft={name:string;base_url:string;api_key?:string;enabled:boolean;nvidia_thinking:boolean};
export type ModelDraft={name:string;model_id:string;provider_id:string;enabled:boolean};
export type ArchitectureComponent = {id:string;name:string;kind:string;responsibility:string;source_ids:string[];files:string[]};
export type ArchitectureRelationship = {id:string;source:string;target:string;type:string;label:string;evidence_ids:string[]};
export type HybridArchitecture = {
  mode:'hybrid_ai'; summary:string;summary_sources:string[];components:ArchitectureComponent[];
  relationships:ArchitectureRelationship[];evidence:Evidence[];limitations:string[];warnings:string[];
  model:string;provider:string;model_name:string;configured_model_id:string;snapshot_at:string;generated_at:string;
  cache_hit:boolean;coverage:{included:number;context:number;files:number};diagrams:{system:string;dataflow:string};
};
export const api = {
  operationsStatus:()=>request<OperationsStatus>('/operations/status'),
  githubStatus:()=>request<GitHubStatus>('/github/status'),
  connectGitHub:()=>request<{authorization_url:string}>('/github/connect',{method:'POST'}),
  completeGitHub:(code:string,state:string)=>request<{connected:boolean;login:string}>('/github/complete',{method:'POST',body:JSON.stringify({code,state})}),
  githubRepositories:(page=1)=>request<{repositories:GitHubRepository[];next_page:number|null}>('/github/repositories?page='+page),
  connectGitHubPat:(token:string)=>request<{connected:boolean;login:string;method:string}>('/github/connect-pat',{method:'POST',body:JSON.stringify({token})}),
  disconnectGitHub:()=>request('/github/connection',{method:'DELETE'}),
  retryJob:(id:string)=>request<IngestionJob>(`/jobs/${id}/retry`,{method:'POST'}),
  conversations:(id:string)=>request<Conversation[]>(`/projects/${id}/conversations`),
  newConversation:(id:string)=>request<Conversation>(`/projects/${id}/conversations`,{method:'POST'}),
  conversation:(id:string,conversationId:string,before?:number)=>request<ConversationHistory>(`/projects/${id}/conversations/${conversationId}${before!==undefined?'?before='+before:''}`),
  batchChat:(id:string,questions:string[],model_id?:string)=>request<{results:{index:number;ok:boolean;response?:ChatResponse;error?:string}[]}>(`/projects/${id}/chat/batch`,{method:'POST',body:JSON.stringify({questions:questions.map(message=>({message,model_id}))})}),
  aiMetrics:()=>request<AIMetrics>('/ai/metrics'),
  architecture:(id:string,model_id?:string)=>request<HybridArchitecture|null>(`/projects/${id}/architecture/hybrid${model_id?'?model_id='+encodeURIComponent(model_id):''}`),
  generateArchitecture:(id:string,model_id?:string,refresh=false)=>request<HybridArchitecture>(`/projects/${id}/architecture/hybrid`,{method:'POST',body:JSON.stringify({model_id,refresh})},75_000),
  aiOptions:()=>request<AIConfig>('/ai/options'),
  aiSettings:()=>request<AIConfig>('/ai/settings'),
  saveAIRouting:(value:{questions:string;documentation:string})=>request<AIConfig>('/ai/settings',{method:'PUT',body:JSON.stringify(value)}),
  saveProvider:(value:ProviderDraft,id?:string)=>request<AIProvider>(id?`/ai/providers/${id}`:'/ai/providers',{method:id?'PATCH':'POST',body:JSON.stringify(value)}),
  saveModel:(value:ModelDraft,id?:string)=>request<AIModel>(id?`/ai/models/${id}`:'/ai/models',{method:id?'PATCH':'POST',body:JSON.stringify(value)}),
  discoverModels:(id:string)=>request<{models:string[]}>(`/ai/providers/${id}/models`),
  testModel:(id:string)=>request<{ok:boolean;provider:string;model:string}>(`/ai/models/${id}/test`,{method:'POST'},30_000),
  graph: (id:string) => request<RepoGraph>(`/projects/${id}/graph`),
  rename: (id:string,name:string) => request<ProjectSummary>(`/projects/${id}`,{method:'PATCH',body:JSON.stringify({name})}),
  deleteProject: (id:string) => request(`/projects/${id}`,{method:'DELETE'}),
  reports: (id:string) => request<Report[]>(`/projects/${id}/reports`),
  generateReport: (id:string,kind:string,use_ai=false,model_id?:string) => request<Report>(`/projects/${id}/reports`,{method:'POST',body:JSON.stringify({kind,use_ai,model_id})}),
  search: (id:string,query:string,mode:string,use_ai=false,model_id?:string) => request<SearchResult>(`/projects/${id}/search`,{method:'POST',body:JSON.stringify({query,mode,use_ai,model_id})}),
  searchStatus: (id:string) => request<{status:string;indexed:number;total:number;error:string}>(`/projects/${id}/search/status`),
  index: (id:string) => request(`/projects/${id}/search/index`,{method:'POST'}),
  me: () => request<Account>("/auth/me"),
  authStatus: () => request<{ first_account: boolean; email_verification_required: boolean }>("/auth/status"),
  signIn: (email: string, password: string) => request<Account>("/auth/signin", { method: "POST", body: JSON.stringify({ email, password }) }),
  signUp: (email: string, password: string) => request<({ verification_required: true; email: string }) | (Account & { verification_required: false })>("/auth/signup", { method: "POST", body: JSON.stringify({ email, password }) }),
  resendVerification: (email: string) => request<{ message: string }>("/auth/resend-verification", { method: "POST", body: JSON.stringify({ email }) }),
  verifyEmail: (token: string) => request<Account>("/auth/verify-email", { method: "POST", body: JSON.stringify({ token }) }),
  signOut: () => request("/auth/signout", { method: "POST" }),
  users: () => request<Account[]>("/auth/users"),
  changeRole: (id: string, role: Account["role"]) => request<Account>(`/auth/users/${id}`, { method: "PATCH", body: JSON.stringify({ role }) }),
  projects: () => request<ProjectSummary[]>("/projects"),
  jobs: () => request<IngestionJob[]>("/jobs"),
  job: (jobId: string) => request<IngestionJob>(`/jobs/${jobId}`),
  createJob: (repoUrl: string, githubConnection=false, shareWithWorkspace=false) =>
    request<IngestionJob>("/jobs", {
      method: "POST",
      body: JSON.stringify({ repo_url: repoUrl, github_connection:githubConnection, share_with_workspace:shareWithWorkspace })
    }),
  ingest: (repoUrl: string) =>
    request<{ project_id: string; name: string; stats: ProjectSummary["stats"] }>("/projects", {
      method: "POST",
      body: JSON.stringify({ repo_url: repoUrl })
    }),
  functions: (projectId: string) => request<FunctionRecord[]>(`/projects/${projectId}/functions`),
  quality: (projectId: string) => request<Finding[]>(`/projects/${projectId}/quality`),
  hotspots: (projectId: string) => request<Hotspot[]>(`/projects/${projectId}/hotspots`),
  sourceDiagram: (projectId: string, kind = "flowchart") =>
    request<{ kind: string; mermaid: string }>(`/projects/${projectId}/architecture?kind=${encodeURIComponent(kind)}`),
  impact: (projectId: string, symbolId: string) =>
    request<{ target: string; direct_dependencies: unknown[]; impacted_callers: unknown[] }>(
      `/projects/${projectId}/impact?symbol_id=${encodeURIComponent(symbolId)}`
    ),
  flow: (projectId: string, symbolId: string) =>
    request<{ entrypoint: string; paths: unknown[] }>(
      `/projects/${projectId}/flows?entrypoint_id=${encodeURIComponent(symbolId)}`
    ),
  docs: (projectId: string, symbolId: string) =>
    request<Record<string, unknown>>(`/projects/${projectId}/docs?symbol_id=${encodeURIComponent(symbolId)}`),
  chat: (projectId: string, message: string, modelId?:string,conversation_id?:string,request_id?:string) =>
    request<ChatResponse>(`/projects/${projectId}/chat`, {
      method: "POST",
      body: JSON.stringify({ message, model_id:modelId,conversation_id,request_id })
    }),
  review: (projectId: string, diff: string) =>
    request<Record<string, unknown>>(`/projects/${projectId}/review`, {
      method: "POST",
      body: JSON.stringify({ diff })
    })
};
