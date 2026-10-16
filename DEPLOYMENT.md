# Deployment

This repo is now split into two deployable surfaces:

- Backend: FastAPI service running near the code/repository instance.
- Frontend: Next.js app in `web/`, deployable on Vercel.

## Backend On This Instance

Install dependencies:

```bash
python3 -m pip install -e '.[dev]'
```

Run with the SQLite fallback:

```bash
python3 -m uvicorn repo_intelligence.api:app --host 127.0.0.1 --port 8000
```

Run the full backend stack with Postgres, pgvector, API, and worker:

```bash
docker compose up --build
```

Run only Postgres with pgvector:

```bash
docker compose up -d postgres
export DATABASE_URL=postgresql+psycopg://repo_intelligence:repo_intelligence@localhost:5432/repo_intelligence
python3 -m uvicorn repo_intelligence.api:app --host 127.0.0.1 --port 8000
```

Ingest a repository directly:

```bash
repo-intel ingest /path/to/repo --project-id my-repo
```

Create a production-shaped ingestion job:

```bash
curl -X POST http://127.0.0.1:8000/jobs \
  -H 'Content-Type: application/json' \
  -d '{"repo_url":"https://github.com/owner/repository"}'
```

Run a separate worker if `INGESTION_MODE=queued`:

```bash
repo-intel worker
```

Direct API ingest is still available for local smoke tests:

```bash
curl -X POST http://127.0.0.1:8000/projects \
  -H 'Content-Type: application/json' \
  -d '{"repo_url":"https://github.com/owner/repository"}'
```

## Vercel App

Set the Vercel project root directory to `web`.

Environment variable:

```text
NEXT_PUBLIC_API_BASE_URL=https://your-backend-host
```

The Vercel app accepts public GitHub repository URLs and calls the backend `/jobs` endpoint. The backend requires Git and clones the default branch into temporary storage. It does not execute repository code.

For local frontend development, use Node 18.18+:

```bash
cd web
npm install
npm run dev
```

## Current Capabilities

- Repository ingestion for Python codebases.
- Stable graph nodes and edges for repositories, files, classes, functions, methods, modules, routes, CLI commands, DB resources, external resources, imports, calls, references, route mappings, reads, writes, tests, and external uses.
- Architecture Mermaid generation as flowchart, architecture-beta, and C4 variants.
- Function documentation from AST metadata and evidence spans.
- Impact analysis with reverse call traversal.
- Dead code and unused import findings.
- Dependency hotspot ranking from fan-in, fan-out, and Git churn.
- Flow explanation from an entrypoint through calls, DB IO, and external-resource edges.
- PR review scaffold from diff to touched symbols, impact, and evidence-gated findings.
- Job-backed ingestion with inline mode for MVP and queued mode for separate workers.
- Chat endpoint grounded in deterministic artifacts.
- pgvector initialization schema for future embedding retrieval.
