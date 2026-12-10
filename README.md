![Ingestion pipeline notes](docs/readme-notes/01-ingestion.jpg)
![Retrieval pipeline and tech stack notes](docs/readme-notes/02-retrieval.jpg)
![Chunking, retrieval, and structure notes](docs/readme-notes/03-structure.jpg)
![Guardrails and operations notes](docs/readme-notes/04-ops.jpg)

# NewpageChatBot

A document-grounded RAG chatbot. Upload PDFs to a project, then ask questions
about them and get streamed answers with citations back to the exact chunk —
including figures and tables, which are read by a vision model at ingestion
time rather than guessed at from scrambled OCR text.

- **Backend** — FastAPI, Python 3.13, async SQLAlchemy 2, PostgreSQL + pgvector
- **Frontend** — React 19, TypeScript, Vite, Tailwind v4
- **Models** — OpenAI for embeddings and answers, xAI/Grok for vision enrichment

---

## a. Quick setup

### Prerequisites

| Requirement | Version     | Why                                                                                                                            |
| ----------- | ----------- | ------------------------------------------------------------------------------------------------------------------------------ |
| Python      | 3.13        | managed by [`uv`](https://docs.astral.sh/uv/)                                                                                  |
| Node        | **≥ 22.12** | Vite 8's native binding declares `^20.19.0 \|\| >=22.12.0`. `.nvmrc` pins 24. Node 22.11 **fails at startup**, not at install. |
| PostgreSQL  | 14+         | with the **pgvector** extension available                                                                                      |
| Tesseract   | 5.x         | OCR inside `unstructured`'s `hi_res` strategy                                                                                  |
| Poppler     | any         | `pdftoppm`, used to rasterise PDF pages                                                                                        |

On macOS, everything except Node:

```bash
brew install uv postgresql@14 pgvector tesseract poppler
```

Node is pinned by `.nvmrc`, so install it through `nvm` rather than Homebrew —
`nvm install` in the repo root picks up the pinned version.

### 1. Database

```bash
createdb newpage_chatbot && createdb newpage_chatbot_test
```

The first migration runs `CREATE EXTENSION IF NOT EXISTS vector`, so the role
you connect as needs rights to create an extension (superuser on a stock local
install). On a managed provider, enable `vector` from the console first.

### 2. Backend

```bash
cd backend && uv sync
```

```bash
cp .env.example .env
```

Fill in `.env`. Every secret must be at least 32 characters — the app refuses
to boot otherwise. Generate each one with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

The values you must set:

| Variable                            | Needed for                                                                                        |
| ----------------------------------- | ------------------------------------------------------------------------------------------------- |
| `DATABASE_URL`, `TEST_DATABASE_URL` | everything                                                                                        |
| `JWT_SECRET_KEY`                    | signing access and refresh tokens                                                                 |
| `PASSWORD_PEPPER`                   | password hashing — **rotating this invalidates every stored password**                            |
| `OPENAI_API_KEY`                    | embeddings and answer generation                                                                  |
| `XAI_API_KEY`                       | vision enrichment of figures and tables (optional — without it, ingestion falls back to OCR text) |

Apply migrations and start the server:

```bash
uv run alembic upgrade head
```

```bash
uv run uvicorn app.main:app --reload --port 8000
```

### 3. Frontend

```bash
cd frontend && nvm use && npm install
```

```bash
npm run dev
```

Open <http://localhost:5173>.

> **Use `localhost` everywhere, never `127.0.0.1`.** Browsers treat them as
> different cookie hosts, which silently breaks the refresh cookie and logs you
> out every 15 minutes. `CORS_ORIGINS` is set to `http://localhost:5173` to
> match.

### Checks

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests && uv run pytest -q
```

```bash
cd frontend && npm run typecheck && npm run lint && npm test
```

---

## b. Architecture overview

Three processes: a React SPA, a FastAPI service, and PostgreSQL doing double
duty as the relational store **and** the vector/full-text index. There is no
separate vector database and no separate search cluster.

```mermaid
flowchart TB
    subgraph client["React SPA (:5173)"]
        UI["Projects · Chat · Source drawer"]
    end

    subgraph api["FastAPI (:8000)"]
        REST["REST /api/v1"]
        WS["WebSocket /chat/ws"]
        ING["Ingestion pipeline"]
        RET["Retrieval pipeline"]
    end

    subgraph db["PostgreSQL + pgvector"]
        T["users · projects · documents<br/>document_chunks · chat_sessions · chat_messages"]
        IDX["HNSW cosine index<br/>GIN full-text index"]
    end

    EXT["OpenAI · embeddings + answers<br/>xAI/Grok · vision enrichment"]

    UI -->|"REST: auth, projects, upload"| REST
    UI <-->|"streamed tokens + citations"| WS
    REST --> ING
    WS --> RET
    ING --> EXT
    RET --> EXT
    ING --> T
    RET --> IDX
    IDX -.-> T
```

### Ingestion — upload to searchable chunk

Kicked off by `POST /projects/{id}/documents` and run in a FastAPI background
task. One document at a time, each independent: a failure marks that document
`failed` and leaves the rest alone.

```
PDF
 └─ parser.py      unstructured partition_pdf, strategy=hi_res
                   infers table structure, crops Image *and* Table blocks
 └─ chunker.py     chunk_by_title, keeping orig_elements
 └─ separator.py   split each chunk into text / tables / image crops
 └─ enricher.py    vision model describes figures and transcribes tables
                   to markdown; Tesseract OCR is the fallback only
 └─ embedder.py    text-embedding-3-small, 1536-d
 └─ repository     rows in documents + document_chunks
```

The important idea is **multi-representation indexing**. A chart is pixels; its
flattened text is garbage like `10 8 ) M $ ( e u n 6 e v e R`. So each chunk
carries two texts: `content` (what the document literally says) and
`embedding_text` (the generated description). The description is what gets
embedded and searched; both are available at answer time. Table crops are sent
to the vision model as images, because `unstructured`'s inferred
`text_as_html` is a header-only husk with an empty `<tbody>` and the flattened
text is column-major, so row-to-value mapping is otherwise unrecoverable.

Full-text weighting follows the same logic: for chunks with a figure or table
the description is weight `A` and the raw text `B`; for ordinary prose it is
the other way round.

### Retrieval — question to streamed answer

Driven over a WebSocket so the client can show progress per stage. Stages are
named A–G in the code, one module each:

| Stage | Module         | What it does                                   |
| ----- | -------------- | ---------------------------------------------- |
| A     | `history.py`   | the conversation window handed to later stages |
| B     | `condenser.py` | rewrite a follow-up into a standalone question |
| C–D   | `retriever.py` | embed the query, then hybrid search            |
| E     | `reranker.py`  | LLM scores the survivors, drops the weak ones  |
| F     | `context.py`   | assemble a numbered, budgeted prompt block     |
| G     | `generator.py` | stream the answer with citations               |

Hybrid search runs two queries and fuses them with **Reciprocal Rank Fusion**:

- **Vector** — pgvector HNSW, cosine distance, top 30
- **Lexical** — PostgreSQL full-text over the weighted `tsvector`, top 30

Both legs filter on `project_id`. That predicate is the tenant boundary and is
mandatory on each leg, not applied afterwards.

Context assembly reserves budget for structured evidence _before_ prose, so a
long passage cannot starve the table the question is actually about, and
truncation happens at line boundaries so a table never ends mid-row. Generated
descriptions are labelled as such in the prompt, so the model cites them
honestly rather than presenting them as verbatim document text.

### Authentication

Short-lived access token (15 min) held **in memory** by the client; refresh
token in an `HttpOnly`, `SameSite=Lax` cookie scoped to `/api/v1/auth`. Refresh
tokens rotate on every use with reuse detection — a replay revokes the whole
session family. Only a keyed HMAC digest of each refresh token is stored.

Passwords are `Argon2id(base64(HMAC-SHA256(pepper, NFKC(password))))` —
hashed, never encrypted. The pepper lives only in the environment, so a dump of
the `users` table cannot be attacked offline.

Tenant isolation is enforced server-side on every route: `user_id` comes from
the access token, never from the path or body, and a resource owned by someone
else returns **404, not 403**, so the API cannot be used to probe for ids.

### Layout

```
backend/app/
├── core/          config, security, errors, logging, rate limit
├── db/            engine, session, declarative base
├── models/        users, sessions, projects
├── repositories/  queries only, no business rules
├── services/      business rules; raise domain errors, never HTTPException
├── api/v1/        HTTP layer only
├── ingestion/     parser → chunker → separator → enricher → embedder
└── retrieval/     history → condenser → retriever → reranker → context → generator

frontend/src/
├── auth/          context, protected route
├── components/    chat/, projects/, ui/
├── lib/           apiClient (refresh pipeline), chatSocket
└── pages/         AuthPage, DashboardPage, ChatPage
```

---

## c. What would be required to productionize this

The application is correct and tested, but it is built to run as a single
process on one machine. The gap to production is mostly operational.

### Blocking — would break or leak under real traffic

1. **Move ingestion off the web process.** Uploads are handled by FastAPI
   `BackgroundTasks`, which runs in the same worker as request handling. A
   `hi_res` parse plus vision enrichment takes tens of seconds of CPU and
   blocks a worker; a deploy mid-ingest loses the job with no retry and no
   dead-letter queue. This needs a real queue (Celery, arq, RQ) with
   idempotent, retryable tasks and visible job state.
2. **Shared rate-limit storage.** `slowapi` is configured `storage_uri="memory://"`,
   so limits are per-process — with _N_ workers the effective limit is *N*×
   and every deploy resets it. Point it at Redis.
3. **Object storage for uploads.** Files go to a local `./data/uploads`
   directory, which does not survive a container restart and cannot be shared
   between instances. Move to S3/GCS and keep only keys in the database.
4. **Split the database roles.** The app role currently owns its schema and can
   run DDL. Production wants a migrator role for DDL and a least-privilege app
   role restricted to DML.
5. **Upgrade PostgreSQL.** 14 was chosen because it was already installed
   locally. It also lacks `ALTER COLUMN … SET EXPRESSION` (PG 17+), which is
   why the full-text weighting migration has to drop and recreate the generated
   column and its GIN index — fine at a few hundred rows, an exclusive lock and
   a full rebuild at scale. Move to a supported major version and do index
   changes `CONCURRENTLY`.
6. **Prune PII.** `user_sessions.ip_address` is personal data with no retention
   policy. Add a scheduled
   `DELETE FROM user_sessions WHERE expires_at < now() - interval '30 days'`.
7. **Real secret management.** Secrets come from a `.env` file. Use a secrets
   manager with rotation. Note that `PASSWORD_PEPPER` cannot simply be rotated —
   the `users.password_pepper_version` column exists so a future rotation can
   re-pepper lazily on next login instead of locking everyone out; that code
   still needs writing.

### Reliability and cost

8. **Backfill and reprocess tooling.** Pipeline improvements only affect newly
   uploaded documents today. There is no way to re-ingest an existing corpus,
   which makes every parser or enrichment change effectively a fork in the data.
9. **Budget and backpressure on model calls.** Vision enrichment is per-figure
   and unbounded; a 500-page scanned PDF is an expensive surprise. Needs
   per-tenant quotas, a cost ceiling per document, caching by content hash, and
   circuit breakers around both providers.
10. **Retries and timeouts on provider calls.** A transient 500 from the
    embedding or chat endpoint currently fails the operation. Add bounded
    retries with jitter, and a fallback when the vision provider is down.
11. **WebSocket scaling.** Chat holds a long-lived socket per user. Behind a
    load balancer this needs sticky sessions or a shared pub/sub backplane, plus
    idle timeouts and a per-connection message cap.

### Quality and safety

12. **An evaluation harness.** This is the biggest gap for a RAG system. There
    is no golden question set, no retrieval metrics (recall@k, MRR), no
    faithfulness or citation-accuracy scoring, so a prompt or model change
    cannot be judged except by hand. Nothing else on this list protects answer
    quality from silent regression.
13. **Email verification.** `users.is_verified` exists but nothing gates on it,
    and signup leaks account existence through its 409 — acceptable only
    because a 3/min rate limit sits in front of it.
14. **Document-level permissions.** Isolation is per-user. Sharing a project
    with a teammate needs a real membership and role model.
15. **Input hardening.** Upload limits exist (`INGEST_MAX_FILES`,
    `INGEST_MAX_TOTAL_MB`) but there is no malware scan, no page-count ceiling,
    and no content-type verification beyond the declared MIME type.

### Operations

16. **Observability.** `structlog` emits structured logs with request ids;
    production also wants distributed tracing across the pipeline stages,
    metrics (retrieval latency per stage, token spend per tenant, ingestion
    success rate), and alerting.
17. **CI/CD.** The gate commands above should run on every pull request, with
    migrations applied against a disposable database and a blocked merge on
    failure.
18. **Deployment hardening.** `COOKIE_SECURE=true` and HTTPS everywhere (the
    config already forces this when `ENVIRONMENT=production`), `/docs` disabled,
    real `CORS_ORIGINS`, container images, health-check-driven rolling deploys,
    and backups with a tested restore.

![Problem statement and system architecture](docs/readme-notes/05-problem-statement.jpg)
![Frontend pages and backend API notes](docs/readme-notes/06-frontend-backend.jpg)
![User stories for auth, dashboard, and ingestion](docs/readme-notes/07-user-stories.jpg)
![Retrieval, chat, and testing notes](docs/readme-notes/08-retrieval-testing.jpg)
