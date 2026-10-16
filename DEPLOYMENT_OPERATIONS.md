# Deployment operations

## Search and report behavior

All persisted imports (queued jobs, direct API imports, and CLI ingestion with database storage)
attempt NVIDIA semantic indexing. The embedding provider and model are independent of the selected
text-generation model. Both source passage and semantic-query embeddings use the NVIDIA configuration.
Indexing failures do not fail the source import: graph and keyword retrieval remain available, with
the indexing error visible in Search and an option to retry NVIDIA indexing.

Hybrid search combines graph neighborhoods, source keywords, and NVIDIA semantic ranks. Both hybrid
and semantic-only requests fall back to graph plus keyword retrieval if the semantic index is missing
or query embeddings fail. The response exposes `fallback`, `effective_mode`, and `semantic` provider,
model, and status; the interface shows the fallback explicitly and provides Retry NVIDIA. A retry for
a missing index rebuilds it first, then reruns the submitted search once indexing is ready. Search
can also return an AI explanation citing the exact retrieved evidence, using the chosen question model.
AI failures preserve source evidence and provide a separate explanation retry.

Repositories without dependency manifests use a clearly marked inventory of observed Python imports.
Standard-library and local imports are excluded. Distribution names are candidates; registry metadata
can establish available package releases, but inferred imports never establish installed versions or
confirmed lifecycle status. Both dependency and deprecation reports retain that uncertainty and can
include AI explanations of the observed evidence. Older empty reports offer a refresh action.

AI prose in reports, search, chat, and architecture is rendered as formatted React content. Markdown
exports remain available. Raw HTML and remote images are disabled; links use the renderer's safe URL
handling. Source evidence continues to display as literal code.

## Hybrid architecture

Architecture has a separate AI interpretation workflow. `GET /projects/{id}/architecture/hybrid?model_id=...`
reads a saved interpretation without running inference. `POST` to the same path accepts
`{"model_id":"registered-model-id","refresh":false}`; an omitted model uses the documentation default.
Members and administrators can generate; viewers can inspect saved results.

The context combines source snippets with parsed imports, calls, routes, and data/resource references.
AI names components and describes responsibilities using source citation handles. Schema and membership
validation reject unknown sources, overlapping assignments, duplicate IDs, and module-only components
misrepresented as services or stores. Relationships and both Mermaid exports are compiled from actual
cross-component graph edges. AI never supplies executable diagram syntax. The calls/data view excludes
import-only relationships and does not claim a runtime sequence or deployment topology.

Results live in `project_architectures`, keyed by snapshot, prompt version, provider endpoint/options,
and configured model. Refresh failures retain the previous valid result. Reimports and model edits use
different cache keys; project deletion removes saved architectures. `ai_traces` records architecture
model/provider, usage, latency, evidence IDs, validation outcome, and prompt version. No raw provider
credentials are stored in those results or traces.

The frontend keeps Files & libraries and adds System components, Calls & data, source inspection,
model selection, and Mermaid downloads. Generation is explicit, with a 55-second provider timeout,
65-second API deadline, and 75-second browser deadline. Source sampling and coverage limitations
appear with the result. No semantic index rebuild is required for this repository-wide graph/source workflow.

The legacy `/architecture?kind=...` endpoint remains a static source diagram export for compatibility.
It is not used for the new AI architecture views.

Current deployment, verified 15 October 2026.

## Public endpoints

- Public landing: https://repo-intelligence.shiptek.space
- Sign-in and workbench: https://repo-intelligence.shiptek.space/app
- Backend health: https://api.shiptek.space/health
- Frontend backend proxy: https://repo-intelligence.shiptek.space/api/backend/health

DNS is hosted by Spaceship. See [DNS_SETUP.md](DNS_SETUP.md).

## Backend

Source lives at `/home/opc/projects/repo-intelligence`.
The systemd unit is `repo-intelligence-backend.service`.
A drop-in overrides the old conflicting port 8000 with `172.18.0.1:8100`.
This is the Docker host gateway interface used by Traefik; it is not a public-interface listener.
The existing environment file remains `/etc/repo-intelligence/backend.env`.

```bash
sudo systemctl status repo-intelligence-backend --no-pager
sudo journalctl -u repo-intelligence-backend -n 50 --no-pager
curl http://172.18.0.1:8100/health
```

Configuration source: `infra/systemd/port.conf`.
Installed at `/etc/systemd/system/repo-intelligence-backend.service.d/port.conf`.

## Reverse proxy and TLS

Dokploy Traefik owns ports 80 and 443. It routes `api.shiptek.space` to
`http://172.18.0.1:8100`, redirects HTTP to HTTPS, and uses its existing
`letsencrypt` certificate resolver.

Configuration source: `infra/traefik/repo-intelligence.yml`.
Installed at `/etc/dokploy/traefik/dynamic/repo-intelligence.yml`.
Traefik watches this directory; no shared proxy restart was required.
The legacy standalone nginx configuration is unused.

## Frontend

Existing Vercel project: `web`, linked by `web/.vercel/project.json`.
Production `BACKEND_API_BASE_URL` is `https://api.shiptek.space`.
`BACKEND_API_KEY` remains server-side to authenticate the Vercel proxy.
The old `APP_ACCESS_KEY` variable is no longer used.
The frontend uses the server-side `/api/backend` proxy.

Users sign up and sign in with email and password.
The first account becomes administrator; later accounts become members.
Admins manage roles under Settings → Team access.
Sessions are stored as hashes in the backend database and sent in secure HttpOnly cookies.
Do not commit credentials or print them in logs.

## Verification

```bash
curl https://api.shiptek.space/health
curl https://repo-intelligence.shiptek.space/api/backend/health
curl -o /dev/null -w '%{http_code}\n' https://api.shiptek.space/projects
curl -o /dev/null -w '%{http_code}\n' https://repo-intelligence.shiptek.space/api/backend/projects
```

Health should return 200. Protected requests without keys should return 401.
All 35 backend tests passed using the host Python environment. The frontend production build also passed.

## GitHub import

The hosted form and `/jobs` API accept `repo_url` for public GitHub repositories.
The backend clones the default branch into temporary storage, analyzes Python, JavaScript, and TypeScript
source, persists the graph, and removes the checkout. Git is required on the
backend; no repository installation or code execution is performed.
The public `rohit4034/repo-intelligence` repository was successfully imported
through the authenticated local jobs API. Local paths remain supported by the CLI.

## Optional email verification

`EMAIL_VERIFICATION_ENABLED=false` is configured in the project `.env`.
Signup creates the account and session directly; no email provider is called.
The first account becomes admin and later accounts become members.

To enable verification later, configure a verified sender in `RESEND_FROM_EMAIL`
and the sending key in `RESEND_API_KEY` or `resend_api_token`, then set the flag
to `true` and restart the backend. Set `PUBLIC_APP_URL` to the frontend HTTPS URL.
Verification uses hashed, single-use tokens expiring after 30 minutes.

## UI verification

Desktop (1440px) and mobile (390px) browser checks covered the public landing
page, interactive architecture/source preview, Get started → sign-in, direct
signup → first admin, secure session cookies, GitHub import, signout and
sign-in. These checks used isolated temporary services and did not create
production accounts. The new favicon is served by Next.js at `/icon.svg`.

## Language parsers

Python uses the built-in AST module. JavaScript/TypeScript use the pinned
compiler package in `parsers/javascript`; install with
`npm ci --prefix parsers/javascript --ignore-scripts`. The backend needs Node.js
on PATH or `NODE_BINARY`. No repository dependencies are installed or executed.

Pitlane was reanalyzed in place after JavaScript support was added: 15 indexed
files, 67 functions/callbacks, 92 graph nodes, and 215 edges. No parse warnings
were reported. Existing project IDs and user accounts were retained.

## Workspace and retrieval update — 15 October 2026

The Vercel frontend now includes `/app/projects` and `/app/settings`; `/app?project=<id>` opens a saved repository. Sessions use the existing secure HttpOnly cookie and account database. Projects are shared workspace resources. Members can import and rename; administrators can delete; viewers can read saved reports and graph views.

The systemd service retains `/usr/bin/python3` because this host denies execution through the home-directory virtualenv symlink. `/etc/repo-intelligence/backend.env` sets `PYTHONPATH` to the application source and `.venv/lib/python3.9/site-packages`, which contains the verified application dependencies. The service still listens on `172.18.0.1:8100`; existing Traefik routing is unchanged.

C++ and C# use syntax-only Tree-sitter extraction. Dynamic dispatch, templates/macros, reflection, generated code and unresolvable calls are incomplete; this is not a compiler/typechecker. JavaScript/TypeScript still use the installed trusted TypeScript parser.

NVIDIA keys remain backend-only. `CHAT_PROVIDER=nvidia` selects the configured Nemotron model. Optional `CHAT_PROVIDER=groq`, `GROQ_API_KEY`, and `GROQ_MODEL` select Groq for answers; NVIDIA remains the embedding provider. Groq configuration is tested with a mock, not a live key. Provider errors degrade to retrieved source evidence. Answers validate evidence IDs; usage, actual provider model and latency are recorded in `ai_traces`.

Vector retrieval persists real 2048-dimensional NVIDIA embeddings in `search_vectors`. The current SQLite deployment uses exact cosine ranking, not a pgvector ANN index. Hybrid retrieval performs graph lookup/expansion first, followed by keyword/vector ranking and reciprocal-rank fusion. This implementation is intended for the current repository sizes; large corpora need a native vector index and performance evaluation.

Reports persist snapshot and check dates and can export Markdown. Direct npm, PyPI and NuGet dependencies are checked against official metadata, with a maximum of 24 declarations per report. Explicit Node.js and .NET targets can receive official support deadlines. Version ranges without an installed version, unsupported ecosystems and failed lookups remain unknown. These reports do not perform a transitive vulnerability audit. Publisher deprecation, newer releases, withdrawn versions and end of support are separate statuses.

Both existing Pitlane projects were refreshed in place with manifests and semantic indexes. Old saved projects without manifest snapshots should be imported again before expecting dependency coverage. A private local SQLite backup was saved under `/tmp/repo-intelligence-before-workspace-*.sqlite` before deployment. Do not publish this file: it includes account/session data.

## Admin-managed AI configuration

Settings now manages the `ai_providers`, `ai_models`, and `ai_routing` tables. Administrators can add and edit hosted OpenAI-compatible providers, save an API key, discover model IDs, register/disable models, test a connection, and save separate question/document defaults. Members only receive approved model choices through `/ai/options`; provider credentials and endpoints are restricted to administrators. Both questions and report generation accept an optional registered model ID for a per-run override. Model/provider edits apply to subsequent requests without a restart.

`AI_CREDENTIALS_KEY` is a persistent Fernet encryption key in the backend service environment, separate from the database. Back it up securely alongside service configuration. Do not change or remove it without decrypting/re-encrypting saved credentials; replacing it makes existing saved keys unreadable. API responses never return plaintext keys or ciphertext. NVIDIA and Groq can retain server-managed keys until an administrator saves an override. Changing a provider endpoint requires re-entering its API key. Provider requests connect only to validated public HTTPS addresses, pin the connection address while retaining the original TLS identity, and do not follow redirects or use host proxies.

The initial catalog includes NVIDIA Nemotron and Groq GPT-OSS 120B (`openai/gpt-oss-120b`). A model with no configured key is unavailable. Existing routing defaults remain unchanged when a new model is added. Embedding configuration remains separate, so choosing another explanation model does not invalidate search indexes.

AI report explanations are optional and retain deterministic report sections, registry findings, evidence, and warnings. The generated report/export records the selected provider/model. Question and document traces include purpose, provider, registered model ID, actual provider model, token usage and latency. A ten-minute response cache is scoped to project, purpose, provider endpoint/model, question, and exact evidence pack; evidence-ID validation is repeated for cache hits.

## Inference, conversations, and technology evidence

Text inference now shares a bounded gateway (default four concurrent requests), persistent prompt/evidence cache (24 hours), transient-error exponential retries, and a provider/model circuit breaker (three failed requests; 30-second pause). Connection tests bypass caching and retries. Cache keys include project, exact prompt, provider configuration, credentials fingerprint, and generation settings. Schema-invalid answers invalidate the cached response. Concurrency limits and circuits are process-local; use a shared coordinator before scaling to multiple workers. NVIDIA remains the embedding provider.

`AI_MAX_CONCURRENT`, `AI_RETRY_ATTEMPTS`, `AI_CACHE_SECONDS`, `AI_CIRCUIT_FAILURES`, and `AI_CIRCUIT_SECONDS` control these defaults. New SQLAlchemy tables are created at application startup. Cache and inference event rows persist in the existing database. Raw provider responses are stored for diagnosis; structured logs and the administrator-only `/ai/metrics` response exclude prompt text, raw response content, and credentials. Metrics show latency, attempts, cache hits, errors and supplied token usage. Cost is unknown unless the provider supplies an estimate.

Conversations are scoped to the authenticated account and project. The API persists question/reply pairs with their evidence and provider details, supports paginated history, and uses up to 12 recent messages (8,000 characters) for follow-ups. Each reply retrieves current evidence; historical citations are not treated as current evidence. Request IDs prevent duplicate saved turns when clients retry. A per-conversation lease serializes turns; batches accept up to eight independent questions and start separate conversations. Deleting a project also removes its conversations, scoped inference cache and events.

Project technology detection uses `tech_stack_catalog.json` in the Python package. Add detection rules there to extend the catalog; the interface groups results automatically. Each result retains source/manifest evidence and distinguishes declared ranges from observed imports and source languages. Versions are never inferred from imports. Dependency reports show captured manifests and lockfiles, distinguish absent lockfiles from legacy snapshots without recorded capture status, and prominently label import-only findings and unknown installed versions.

## Readiness and recovery — 16 October 2026

Source ingestion is marked successful after graph persistence; users can open the project while semantic search prepares. The worker claims queued jobs inside the database write lock. A failure marks that job failed and records a redacted operational event; it does not stop the queue loop. `worker --once` handles at most one job. Imports with no progress for `INGESTION_STALE_SECONDS` (default 30 minutes) become failed with an interrupted message. Retry creates a new attempt ID for the same project; old attempts cannot update it or persist a late artifact. The latest failed import can be retried from Saved projects. Connection-backed retries require the original connecting account. The default is long enough for the current parser and indexing operations; raise it when processing substantially larger repositories.

Settings → Operational health is administrator-only. It reports database connectivity, job counts and 30 days of redacted request/import failures. Request failures have an incident ID; logs and the dashboard omit raw SQL errors, source contents, request bodies, and credentials. External uptime alert delivery still requires an alert destination. `/health` remains a lightweight liveness check, not proof that ingestion or providers are healthy.

### Verified SQLite backups

```bash
repo-intel backup /private/backup-directory/snapshot.sqlite
repo-intel verify-backup /private/backup-directory/snapshot.sqlite
```

Backup uses SQLite's online backup API and creates an owner-only file. Verification restores into a temporary database, runs integrity checks, and compares the logical schema/data hash and every table count. It never replaces the live database. The readiness snapshot lives outside the repository under `/home/opc/projects/.backups/repo-intelligence/`; do not publish it.

`infra/systemd/repo-intelligence-backup.service` and its timer run `scripts/backup.py`, verify every backup and retain 14 days of generated backups. Schedule: daily at 03:00–03:05 Asia/Kolkata (21:30 UTC plus up to five minutes of jitter). The readiness snapshot is excluded from automatic pruning. Keep encryption keys and deployment environment in a separate secure backup; database restoration alone cannot decrypt provider/GitHub credentials.

```bash
sudo install -m 0644 infra/systemd/repo-intelligence-backup.service /etc/systemd/system/
sudo install -m 0644 infra/systemd/repo-intelligence-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now repo-intelligence-backup.timer
sudo systemctl start repo-intelligence-backup.service
sudo journalctl -u repo-intelligence-backup.service -n 10 --no-pager
```

These local copies protect against database corruption and accidental changes. They do not protect against losing this host. Off-host storage and an external alert destination remain deployment configuration work. PostgreSQL deployments must use `pg_dump` and verify a `pg_restore` into an isolated database; the SQLite command refuses PostgreSQL URLs.

For an actual SQLite recovery, stop backend and worker, preserve the current database and any WAL/SHM sidecars in a separate directory, verify the chosen backup, then place the restored database at the configured `DATABASE_URL` path with the service user's ownership. Remove stale WAL/SHM files from that path only after the old files have been preserved. Restore the matching encryption keys, restart, and verify accounts, projects, reports and connections. Do not copy a database over a running process.

See [GITHUB_SETUP.md](GITHUB_SETUP.md) for GitHub App registration and selected private-repository access, and [EVALUATION.md](EVALUATION.md) for pinned real-source checks and calibrated judge escalation.
