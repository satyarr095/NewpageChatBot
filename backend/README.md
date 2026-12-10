# NewpageChatBot — Backend

FastAPI service for a document-grounded RAG chatbot. Python 3.13, async
SQLAlchemy 2.x, PostgreSQL + pgvector, JWT.

Three concerns live here, each in its own package: **auth** (`app/api/v1`,
`app/services`), **ingestion** (`app/ingestion`) and **retrieval**
(`app/retrieval`). Routers do HTTP, services hold the rules, repositories hold
the queries.

## Requirements

- Python 3.13 (`uv` manages the virtualenv)
- PostgreSQL 14+ running locally on `:5432`, with the **pgvector** extension
  available — the documents migration runs `CREATE EXTENSION IF NOT EXISTS
  vector`, so the connecting role needs rights to create it
- **Tesseract** 5.x and **Poppler** — `unstructured`'s `hi_res` strategy shells
  out to both

## Setup

```bash
uv sync
```

Create the database and a dedicated role (once):

```bash
createdb newpage_chatbot && createdb newpage_chatbot_test
```

Copy the environment template and fill in real secrets:

```bash
cp .env.example .env
```

Generate each secret with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Beyond the two secrets, set the model provider keys:

| Variable | Needed for | Without it |
|---|---|---|
| `OPENAI_API_KEY` | embeddings and answer generation | ingestion fails per document with a clear error |
| `XAI_API_KEY` | vision description of figures and tables | enrichment falls back to Tesseract OCR text |

Two providers on purpose: xAI exposes no embedding model, verified live
(`/embedding-models` is empty, `/embeddings` 404s).

Apply migrations:

```bash
uv run alembic upgrade head
```

## Run

```bash
uv run uvicorn app.main:app --reload --port 8000
```

Interactive docs at <http://127.0.0.1:8000/docs> (disabled in production).

## Checks

```bash
uv run pytest -q
```

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
```

```bash
uv run alembic check
```

## API

All paths are under `/api/v1`.

| Method | Path | Auth | Success |
|---|---|---|---|
| `GET` | `/health` | — | 200 — liveness, does not touch the DB |
| `GET` | `/health/ready` | — | 200 / 503 — readiness, runs `SELECT 1` |
| `POST` | `/auth/signup` | — | 201 `UserRead` (no tokens issued) |
| `POST` | `/auth/login` | — | 200 `TokenResponse` + refresh cookie |
| `POST` | `/auth/refresh` | refresh cookie | 200 `TokenResponse`, rotated cookie |
| `POST` | `/auth/logout` | refresh cookie | 204, always |
| `POST` | `/auth/logout-all` | Bearer access | 204 |
| `GET` | `/auth/me` | Bearer access | 200 `UserRead` |
| `GET`/`POST` | `/projects` | Bearer access | 200 list / 201 `ProjectRead` |
| `GET` | `/projects/{id}` | Bearer access | 200 `ProjectRead` |
| `DELETE` | `/projects/{id}` | Bearer access | 204 — takes documents, chunks, chats and files with it |
| `POST`/`GET` | `/projects/{id}/documents` | Bearer access | 202 upload / 200 list with status |
| `GET` | `/projects/{id}/chunks/{chunk_id}` | Bearer access | 200 `ChunkRead` — backs the source drawer |
| `GET` | `/projects/{id}/chat/sessions` | Bearer access | 200 list |
| `DELETE` | `/projects/{id}/chat/sessions/{sid}` | Bearer access | 204 |
| `GET` | `/projects/{id}/chat/sessions/{sid}/messages` | Bearer access | 200 list |
| `WS` | `/projects/{id}/chat/ws` | token in first frame | streamed stages, sources, tokens |

A project owned by another user returns **404, not 403**. 403 would confirm the
id exists, turning the API into an oracle for enumerating other tenants' ids.

The WebSocket takes its token in the first frame, never in the query string —
URLs leak into access logs, proxies and browser history.

Errors share one envelope:

```json
{"error": {"code": "invalid_credentials", "message": "...", "details": null, "request_id": "..."}}
```

Clients should branch on `code`, never on `message`.

## How passwords are stored

Passwords are **hashed, not encrypted**. Encryption is reversible, so a leaked
key would expose every password at once. The construction is:

```
Argon2id( base64( HMAC-SHA256(pepper, NFKC(password)) ) )
```

- **Salt** — per-password, 16 random bytes, generated and stored inside the
  Argon2 hash string by `argon2-cffi`. Nothing is hand-rolled.
- **Pepper** (`PASSWORD_PEPPER`) — one application-wide secret, held only in
  the environment and never in the database. Because it sits *inside* the
  irreversible step, an attacker with a dump of the `users` table but without
  the pepper cannot mount an offline cracking attack at all.

Argon2id parameters are `t=3, m=64 MiB, p=2`, above the OWASP floors. Hashing
costs ~20–37 ms, so every hash and verify is offloaded to a worker thread
(`anyio.to_thread.run_sync`) behind a semaphore — 20 ms of CPU inside an
`async def` would stall every concurrent request, health checks included.

### Secret rotation — read before rotating

- **`JWT_SECRET_KEY`** — rotating invalidates all live tokens. Everyone is
  logged out and can log straight back in. Cheap; this is the correct emergency
  response to a suspected key compromise.
- **`PASSWORD_PEPPER`** — rotating invalidates **every stored password** and
  would require a reset for every user. The `users.password_pepper_version`
  column exists so a future rotation can re-pepper lazily on next successful
  login instead of locking everyone out. Do not change this value casually, and
  back it up alongside your other secrets.

## Session handling

The access token is short-lived (15 min) and returned in the response body for
the client to hold **in memory**. The refresh token is a 256-bit random string
delivered in an `HttpOnly`, `SameSite=Lax` cookie scoped to `/api/v1/auth`, so
JavaScript cannot read it and an XSS bug cannot steal a persistent session.

Only a keyed HMAC-SHA256 digest of each refresh token is stored, never the
token itself — a database leak yields no usable sessions.

Refresh tokens **rotate** on every use, with **reuse detection**: replaying an
already-rotated token revokes the entire session family, because a replay
proves the chain is compromised. A 10-second grace window
(`REFRESH_REUSE_GRACE` in `app/services/auth.py`) tolerates a benign
double-submit — two browser tabs, a mashed reload, or React StrictMode's
double-invoked mount effect — which would otherwise log users out constantly in
development. Set it to `0` for strict behaviour.

The `typ` claim on each JWT distinguishes `access` from `refresh` and is
enforced on both paths. Without it, a refresh token presented as a Bearer token
would authenticate normally, silently turning a 15-minute credential into a
7-day one.

## Known limitations

These are deliberate and documented, not oversights. The root
[`README`](../README.md) lists the full productionization gap; these are the
ones that live in this service:

- **Rate limiting is in-memory and therefore per-process.** With multiple
  workers the effective limit multiplies, and limits reset on deploy.
  Production needs a shared backend (`storage_uri="redis://..."` in
  `app/core/rate_limit.py`). This is the first production prerequisite.
- **Signup leaks account existence** via its 409 response. The alternatives
  need an email channel that does not exist yet. Mitigated by a hard rate limit
  (3/min); revisit when email verification lands.
- **No email verification.** `users.is_verified` exists but nothing gates on it.
- **No cross-tab refresh coordination** on the client. The server-side grace
  window covers the common case; `BroadcastChannel` leader election is the
  complete fix.
- **The app role owns its database**, so it can run DDL. A production
  deployment should split this into a migrator role (DDL) and a least-privilege
  app role (DML only).
- **`user_sessions.ip_address` is PII.** There is no pruning job; add
  `DELETE FROM user_sessions WHERE expires_at < now() - interval '30 days'` on a
  schedule before going live.
- **PostgreSQL 14** is used because it was already running locally. It also
  lacks `ALTER COLUMN … SET EXPRESSION` (PG 17+), which is why the chunk-weight
  migration drops and recreates `search_tsv` and its GIN index rather than
  altering it. That recomputes every row — convenient here, an exclusive lock
  on a large table. Move to a supported major version before production.
- **Ingestion runs in a FastAPI `BackgroundTask`**, in the same process as
  request handling. A `hi_res` parse plus enrichment is tens of seconds of CPU,
  a deploy mid-ingest loses the job, and there is no retry. This needs a real
  task queue before production.
- **No reprocess path.** Pipeline improvements apply only to newly uploaded
  documents; there is no way to re-ingest an existing corpus.
- **No evaluation harness.** There is no golden question set and no retrieval
  or faithfulness metrics, so answer quality can only be judged by hand.

## Layout

```
app/
├── main.py           app factory + lifespan (engine setup/teardown)
├── core/             config, security, errors, logging, cookies, rate limit, clock
├── db/               declarative base + async engine/session
├── models/           SQLAlchemy ORM models
├── schemas/          Pydantic request/response models
├── repositories/     queries only, no business rules
├── services/         business rules; raises domain errors, never HTTPException
├── api/v1/           HTTP layer only
├── ingestion/        parser → chunker → separator → enricher → embedder
└── retrieval/        history → condenser → retriever → reranker → context → generator
```

Routers do HTTP, services hold the rules, repositories hold the queries. That
separation is what let the RAG layer land additively — `ingestion/` and
`retrieval/` are self-contained packages with their own routers, services,
repositories and models, and `core/` and `db/` were untouched.

### Ingestion

`partition_pdf(strategy="hi_res")` infers table structure and crops both Image
**and** Table blocks. Each chunk is split into text, tables and image crops,
then a vision model describes the figures and transcribes the tables to
markdown; Tesseract is the fallback, not the primary reader — measured against
the same charts it loses every data value.

Chunks therefore carry two texts: `content`, what the document literally says,
and `embedding_text`, the generated description. The description is what gets
embedded. This is **multi-representation indexing**, and it is the reason
questions about figures are answerable at all: a chart's flattened text is
noise like `10 8 ) M $ ( e u n 6 e v e R`.

Image bytes never reach the database — crops are written under
`UPLOAD_DIR/<project_id>/<document_id>/images/` and only paths are stored.

### Retrieval

Stages A–G, one module each, orchestrated by `retrieval/service.py`: conversation
window → condense the follow-up into a standalone question → embed → hybrid
search → LLM rerank → budgeted context block → streamed answer.

Hybrid search fuses two top-30 queries with Reciprocal Rank Fusion: pgvector
HNSW cosine, and PostgreSQL full-text over a weighted `tsvector`. For chunks
with a figure or table the description is weight `A` and the raw text `B`; for
prose it is the other way round.

**`project_id = :pid` is required on both legs.** It is the tenant boundary, not
a filter applied afterwards.
