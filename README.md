# NewpageChatBot

A production-grade RAG chatbot, built in phases. **Phase 1 (current): the
authentication slice** — a React login/signup page, a FastAPI auth backend, and
a local PostgreSQL database.

No RAG, vector search, or chat functionality exists yet. Phase 1 deliberately
gets one vertical slice correct so later work builds on a solid foundation
rather than retrofitting a prototype.

## Layout

| Path | What it is |
|---|---|
| [`backend/`](backend/) | FastAPI auth service — Python 3.13, async SQLAlchemy, PostgreSQL, JWT |
| [`frontend/`](frontend/) | React 19 + TypeScript + Tailwind v4 SPA (Vite) |

Each half has its own README with setup and commands.

## Quick start

Two terminals.

**Backend** (first run: see [`backend/README.md`](backend/README.md) for database and `.env` setup):

```bash
cd backend && uv run uvicorn app.main:app --reload --port 8000
```

**Frontend:**

```bash
cd frontend && npm run dev
```

Then open <http://localhost:5173>.

Use `localhost` consistently rather than mixing it with `127.0.0.1` — browsers
treat them as different cookie hosts, which breaks the refresh cookie.

## Toolchain

| Tool | Version | Note |
|---|---|---|
| Node | **≥ 22.12** | Vite 8 requires `^20.19.0 \|\| >=22.12.0`. Node 22.11 is **too old**. |
| Python | 3.13 | managed by `uv` |
| PostgreSQL | 14+ | local instance on `:5432` |

## How authentication works

The access token is short-lived (15 minutes) and held **in memory** by the
client. The refresh token lives in an `HttpOnly` cookie that JavaScript cannot
read, rotates on every use, and has reuse detection — so an XSS bug cannot
steal a persistent session.

Passwords are hashed with **Argon2id plus a server-side pepper**, never
encrypted. See [`backend/README.md`](backend/README.md) for the full rationale,
the secret-rotation consequences, and the list of known phase-1 limitations.
