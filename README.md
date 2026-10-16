# Repository Intelligence Platform

This codebase is now a runnable repository intelligence MVP:

- `repo_intelligence.api`: FastAPI backend for ingestion, graph artifacts, quality findings, impact analysis, flows, docs, hotspots, and chat.
- `repo_intelligence.analyzer`: deterministic Python/JavaScript/TypeScript AST analyzer that builds stable graph nodes/edges before AI is involved.
- `migrations/sql/001_pgvector.sql`: Postgres pgvector initialization for embedding-backed retrieval.
- `web/`: Vercel-ready Next.js operational workbench.

## Accounts and roles

The public landing page is `/`; Get started opens sign-in at `/app`.
The app requires email/password sign-in. The first account created becomes
administrator; later accounts become members. Passwords require at least 12
characters and are stored using salted PBKDF2-SHA256. Sessions expire after seven
days and use secure HttpOnly cookies. Auth attempts are limited per email.

`EMAIL_VERIFICATION_ENABLED=false` allows direct signup and signs the user in
immediately, without sending email. This is the current deployment setting.
Set it to `true` to require a single-use verification link, valid for 30 minutes.
Configure `RESEND_API_KEY` (or `resend_api_token`), `RESEND_FROM_EMAIL`, and
`PUBLIC_APP_URL` before enabling. In verification mode, the first account to
verify becomes admin. Existing direct-signup users must verify their email
when the flag is enabled; their assigned roles are retained.

| Role | Permissions |
| --- | --- |
| Admin | Import, analyze, view shared projects, and manage team roles |
| Member | Import, analyze, and view shared projects |
| Viewer | View existing shared projects |

Admins change roles in Settings → Team access. The last administrator cannot be
demoted. No browser access key is required. The backend service key remains in
Vercel server-side configuration. HTTPS is required for session cookies, including
local frontend authentication testing. Account data is stored in the existing
database; preserve that database when deploying.

## JavaScript and TypeScript analysis

Install Node.js and the dedicated compiler package before starting the backend:

```bash
npm ci --prefix parsers/javascript --ignore-scripts
```

The trusted parser uses TypeScript 5.9.3 syntax trees for `.js`, `.jsx`, `.mjs`,
`.cjs`, `.ts`, `.tsx`, `.mts`, and `.cts` files. Repository code is never imported
or executed. Functions, arrow functions, callbacks, classes, methods, imports,
source spans, and resolvable local/relative-import calls feed the shared graph.
Python's dead-code heuristics are not applied to JavaScript. HTML/CSS/SQL are
not yet parsed. Repositories with no analyzable source fail with an explanation
instead of reporting a successful empty analysis. Partial parse errors are
included in the artifact's `analysis_warnings` field.

Set `JAVASCRIPT_PARSER_PATH` and `NODE_BINARY` for nonstandard installations.
The Dockerfile installs Node.js and the pinned parser package automatically.

Quick backend start:

```bash
python3 -m pip install -e '.[dev]'
python3 -m uvicorn repo_intelligence.api:app --host 127.0.0.1 --port 8000
```

Import a public GitHub repository through the hosted app or API. The backend
clones the default branch, analyzes Python, JavaScript, and TypeScript source without running repository
code, saves graph artifacts, and removes the temporary checkout. Private repositories
require a configured GitHub App connection; see [GITHUB_SETUP.md](GITHUB_SETUP.md).
GitHub sign-in is not available; connect GitHub after signing in with email.
Git must be installed on the backend. Local filesystem ingestion remains available through the CLI.

Create an ingestion job, the same path used by the Vercel app:

```bash
curl -X POST http://127.0.0.1:8000/jobs \
  -H 'Content-Type: application/json' \
  -d '{"repo_url":"https://github.com/owner/repository"}'
```

Quick analysis export:

```bash
repo-intel ingest /path/to/repo --json-out data/artifact.json --no-db
```

Run a queued worker:

```bash
repo-intel worker
```

Run the full local deployment stack:

```bash
docker compose up --build
```

See [DEPLOYMENT.md](DEPLOYMENT.md) for backend, pgvector, and Vercel setup.

---

Repository Intelligence Platform
Architecture Document — Repository Ingestion Pipeline
1. Overview

The Repository Ingestion Pipeline is responsible for transforming a raw source-code repository into a structured knowledge representation that can be used for:

repository insights

architectural understanding

flow reconstruction

optimization detection

chatbot interaction

diagram generation

The ingestion pipeline converts a repository into:

Abstract Syntax Trees (AST)

normalized code entities

traceability metadata

dependency graphs

function specifications

The system is designed to be:

scalable for very large repositories

language extensible

deterministic where possible

minimally dependent on LLM reasoning

The initial implementation supports the Python language with a plugin-based architecture for future expansion.

2. Architectural Goals

The ingestion architecture is designed with the following objectives:

Scalability

Support repositories with thousands of files and millions of lines of code.

Deterministic Analysis

Use static analysis (AST parsing) rather than relying on LLM interpretation of raw code.

Structured Metadata Generation

Convert code into structured representations such as entities, relationships, and metadata graphs.

Language Extensibility

Enable support for additional languages through plugins.

LLM-Assisted Reasoning

Use LLMs only for high-level reasoning such as functionality descriptions.

Models used may include:

Gemini

NVIDIA NIM

3. High-Level Pipeline Architecture

The repository ingestion pipeline consists of multiple sequential processing stages.

Repository
    │
    ▼
Repository Scanner
    │
    ▼
File Classification
    │
    ▼
AST Generation
    │
    ▼
Entity Extraction
    │
    ▼
Traceability Graph Builder
    │
    ▼
Functionality Spec Generator
    │
    ▼
Metadata Aggregation
    │
    ▼
Knowledge Store

Each stage produces artifacts that are consumed by subsequent stages.

4. Component Architecture
4.1 Repository Scanner
Purpose

The repository scanner performs initial discovery and builds an index of all files.

Responsibilities

Traverse repository directories

Identify source code files

Detect programming languages

Generate repository metadata

Input
Repository Path
Output
repo_metadata.json
file_index.json

Example metadata:

repo_name
languages_detected
total_files
source_file_count
directory_structure
4.2 File Classifier
Purpose

Classify files into meaningful categories to filter out non-relevant files.

Responsibilities

Filter test files

Ignore build artifacts

Ignore virtual environments

Identify application layers

Example Categories
controllers
services
repositories
models
utilities
Output
classified_files.json
4.3 AST Generation
Purpose

Convert source code into Abstract Syntax Trees for deterministic analysis.

For Python files, AST parsing uses the built-in Python AST module.

Responsibilities

Parse each source file

Generate structured AST representation

Capture syntactic constructs

Extracted Elements
imports
classes
functions
decorators
method calls
variables
Output
asts/
   file_name.ast.json
4.4 Entity Extraction
Purpose

Transform AST structures into normalized code entities.

Entity Types
Repository
Module
File
Class
Function
Method
Import
Example Entity
Function
name: login
file: auth_controller.py
parameters: username,password
class: AuthController
Output
entities.json
4.5 Traceability Graph Builder
Purpose

Construct a graph of relationships between code entities.

This graph forms the foundation for:

flow reconstruction

dependency analysis

architecture discovery

Relationship Types
CALLS
IMPORTS
DEFINES
BELONGS_TO
DEPENDS_ON
Example Traceability Graph
AuthController.login
      │
      CALLS
      ▼
AuthService.authenticate
      │
      CALLS
      ▼
UserRepository.find_user
Output
traceability_graph.json
4.6 Functionality Specification Generator
Purpose

Generate human-readable descriptions of code functionality.

This stage uses LLM reasoning based on structured metadata rather than raw code.

LLMs used:

Vertex AI

Input
Function Metadata
Call Graph
Dependencies
Parameters
Output
function_specs.json

Example:

Function: login

Purpose:
Handles user authentication requests and delegates authentication to AuthService.

Inputs:
username
password

Dependencies:
AuthService
4.7 Metadata Aggregation
Purpose

Aggregate outputs from all ingestion stages into a unified knowledge representation.

Aggregated Data
repository metadata
file index
entities
dependency graph
call graph
function specifications
traceability metadata
Output
repo_analysis/

repo.json
entities.json
traceability_graph.json
function_specs.json
5. Knowledge Store Design

The ingestion pipeline produces a structured knowledge store used by downstream systems such as agents and chatbots.

Metadata Types
Repository Metadata
File Metadata
Function Metadata
Call Graph
Dependency Graph
Traceability Graph
Functional Specifications
Storage Format

Initial implementation may use JSON-based storage.

Future implementations may leverage:

graph databases

vector stores

hybrid knowledge graphs

6. Parallel Processing Architecture

Large repositories require parallel processing to reduce ingestion time.

Parallelizable Stages
AST Generation
Entity Extraction
Spec Generation
Worker Pool Architecture
File Index
    │
    ▼
Worker Pool
    │
    ▼
AST Extraction
    │
    ▼
Entity Extraction

This design enables processing thousands of files efficiently.

7. Extensibility Design

The ingestion pipeline supports additional languages via a plugin architecture.

Each plugin must implement:

Language Detection
AST Parsing
Entity Extraction
Relationship Extraction

Future language support may leverage Tree-sitter for multi-language parsing.

8. Error Handling and Resilience

The ingestion pipeline must be resilient to malformed or incomplete code.

Strategies

Skip files with parsing errors

Log failures with metadata

Continue pipeline execution

Error logs should capture:

file path
error type
stack trace
9. Integration with Agent Systems

Once ingestion completes, the metadata becomes accessible to agents implemented using Agno.

Agents can query the knowledge store to generate:

architecture diagrams

flow diagrams

performance insights

optimization recommendations

Outputs may include:

Mermaid diagrams

text explanations

code examples

## Readiness and connected GitHub imports

- [GitHub connection setup](GITHUB_SETUP.md): connect an existing account to a GitHub App and import selected private repositories with explicit workspace sharing.
- [Evaluation](EVALUATION.md): pinned real repositories, graph/source/retrieval/persistence gates, and locally calibrated confidence-based judge escalation.
- [Operational recovery](DEPLOYMENT_OPERATIONS.md#readiness-and-recovery--16-october-2026): verified SQLite backup/restore drills, import retries, and redacted failure monitoring.
