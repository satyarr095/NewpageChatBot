# NewpageChatBot — frontend

React + TypeScript + Vite client for the RAG chatbot: signup and login, a
project dashboard, PDF upload, and a streaming chat view with citations that
open the source chunk — including the transcribed table or the described
figure a chunk came from.

## Requirements

**Node ≥ 22.12** (`.nvmrc` pins 24). Vite 8 is built on rolldown, whose native
binding declares `engines.node: "^20.19.0 || >=22.12.0"`. On an older Node, npm
_skips_ that optional binding with only an `EBADENGINE` warning and the install
appears to succeed — then `vite` dies at startup with "Cannot find native
binding". If you hit that, switch Node and reinstall from scratch:

```bash
nvm use && rm -rf node_modules package-lock.json && npm install
```

## Commands

```bash
npm install       # install dependencies
npm run dev       # dev server on http://localhost:5173
npm run build     # typecheck (tsc --noEmit) then production build to dist/
npm run preview   # serve the built bundle
npm run lint      # eslint
npm run typecheck # tsc --noEmit on its own
npm run format    # prettier --write
npm test          # vitest run
npm run test:coverage
```

### What the tests cover, and why

Six files, 38 tests. The suite is deliberately uneven: it covers the places
where a bug is invisible by hand, and skips the places where looking at the
page tells you more than an assertion would.

| File                                        | Tests | Why it exists                                                |
| ------------------------------------------- | ----- | ------------------------------------------------------------ |
| `lib/apiClient.test.ts`                     | 10    | the refresh pipeline — timing-dependent, logs real users out |
| `lib/chatSocket.test.ts`                    | 9     | socket lifecycle, auth close codes, reconnect                |
| `components/chat/AssistantMessage.test.tsx` | 7     | citation parsing and markdown/table rendering                |
| `components/chat/sanitize.test.ts`          | 4     | HTML sanitising before it reaches the DOM                    |
| `components/chat/SourceDrawer.test.tsx`     | 4     | transcription preferred over the raw HTML husk               |
| `components/projects/ProjectCard.test.tsx`  | 4     | the destructive delete control                               |

The refresh pipeline is the oldest and most heavily tested part, and the
reasoning generalises to the rest: its failures are intermittent,
timing-dependent and nearly impossible to reproduce by hand — and getting it
wrong logs users out for real, because the server rotates refresh tokens and
revokes the whole session family when one is replayed.

Its tests assert **call counts** on a recording `fetch` stub rather than merely
that requests resolved: single-flight collapsing, the StrictMode double-invoke
shape, the latch resetting afterwards, token clearing on a failed refresh, the
one-retry cap, body re-serialisation on retry, no recursion from
`/auth/refresh`, and no refresh on the login/signup/refresh handshake paths.

Every guard is mutation-checked — broken deliberately to confirm the matching
test goes red:

| Mutation                                      | Tests that fail                                         |
| --------------------------------------------- | ------------------------------------------------------- |
| latch replaced with `return performRefresh()` | single-flight, StrictMode shape, failed-refresh waiters |
| `.finally()` reset removed                    | latch resets                                            |
| one-retry `if` turned into a loop             | retry cap                                               |
| retry sends no body                           | body re-serialisation                                   |
| `NO_REFRESH_PATHS` emptied                    | handshake paths                                         |
| delete button nested inside the card's link   | card delete stays outside the anchor                    |
| delete button hidden until hover              | card delete visible at rest                             |

There are still no end-to-end tests. The flows they would cover — upload a PDF,
wait for ingestion, ask a question — depend on two model providers and tens of
seconds of parsing, so they belong in a seeded integration suite rather than in
`vitest`.

## The proxy assumption

`vite.config.ts` proxies `/api` → `http://127.0.0.1:8000`, so the backend must be
running there for anything beyond the static page to work. The app itself calls
only relative paths (`/api/v1/...`).

**Always open the app as `http://localhost:5173`, never `127.0.0.1:5173`.** They
are distinct cookie hosts: mixing them silently drops the refresh cookie and
every reload logs you out. The proxy target stays `127.0.0.1` on purpose —
Node may resolve `localhost` to `::1` while uvicorn listens on IPv4.

Because the browser talks to one origin, front and back are same‑origin and the
httpOnly refresh cookie stays first‑party with no `SameSite` friction.

## How the session works

The access token lives in a module‑scoped variable in `src/lib/apiClient.ts` and
**nowhere else** — never `localStorage`, never `sessionStorage`, never a
JS‑readable cookie. An XSS bug therefore cannot lift a persistent session out of
web storage. The refresh token is an httpOnly cookie the browser manages and JS
cannot read; every request goes out with `credentials: "include"`.

The cost of that choice is that a page reload loses the access token, so
`AuthContext` recovers the session on mount by calling `/auth/refresh`, and
`ProtectedRoute` renders a loading state until that settles. Without that
loading branch an authenticated user would be bounced to the login page on
every refresh.

### Single‑flight refresh

The backend **rotates** refresh tokens and detects reuse: presenting a token
that has already been spent revokes the whole session chain. So there must
never be two `/auth/refresh` calls in flight at once.

`refreshOnce()` enforces it — concurrent callers await the same promise:

```ts
refreshPromise ??= performRefresh().finally(() => {
  refreshPromise = null;
});
```

That one guard covers two separate hazards:

1. **Parallel 401s.** Two requests expiring together would otherwise fire two
   refreshes; the second presents what the first just rotated away.
2. **React 19 StrictMode.** Mount effects are double‑invoked in development, so
   naive session recovery fires `/refresh` twice — the second call presenting a
   just‑revoked token and logging the user out _only in dev_. The second
   invocation lands on the in‑flight promise instead.

The original request is retried **exactly once** after a refresh; a second 401
propagates as a real auth failure. `/auth/login`, `/auth/signup` and
`/auth/refresh` never trigger a refresh — that would recurse.

Access tokens are refreshed reactively, on the 401 that proves one expired,
rather than from a background timer. One code path, one source of truth.

## Error handling

Error bodies are read defensively, because the shape varies by endpoint and
framework layer. All of these are handled, and the field errors are mapped onto
the matching inputs:

```
{ "error":  { "code", "message", "details": [{field, code, message}], "request_id" } }
{ "detail": { "code", "message", "request_id" } }
{ "detail": "a plain string" }          ← FastAPI's default shape
{ "detail": [ { "loc": [...], "msg" } ] } ← FastAPI validation errors
(no body at all)
```

Code branches on `code`/`status`, never on message text, and nothing can reach
the DOM as `[object Object]`. 401 shows the server's generic "incorrect email or
password", while 409, 422, 423 (locked) and 429 (rate limited) each surface
their own message.

## Layout

```
src/
├── main.tsx              providers + router
├── App.tsx               routes
├── index.css             @import "tailwindcss" + @theme tokens
├── lib/
│   ├── apiClient.ts      fetch wrapper, token store, single-flight refresh
│   ├── chatSocket.ts     chat WebSocket: framing, auth, reconnect
│   ├── validation.ts     shared email/password rules + strength scoring
│   └── formErrors.ts     ApiError → form-level and field-level messages
├── auth/                 AuthContext, useAuth, ProtectedRoute
├── pages/                AuthPage, DashboardPage, ChatPage
├── components/
│   ├── chat/             MessageList, Composer, SourcesPanel, SourceDrawer,
│   │                     CitationChip, StageIndicator, SessionSidebar
│   ├── projects/         ProjectCard, CreateProjectModal
│   └── ui/               Button, Input, Modal, ConfirmDialog, Alert, …
└── types/api.ts          API response shapes
```

## Styling

Tailwind **v4** via `@tailwindcss/vite`. All configuration is in
`src/index.css` — there is no `tailwind.config.js` and no `postcss.config.js`.

Colour tokens are declared once in `@theme` and redeclared inside a
`prefers-color-scheme: dark` block. Utilities compile to `var(--color-*)`, so
overriding the variable is all dark mode needs; components carry no `dark:`
variants. Note the v4 renames: `bg-linear-to-r` (not `bg-gradient-to-r`),
`shadow-sm`/`shadow-xs`, `ring-2` for a 1px‑default ring, and an explicit border
colour everywhere since the default is now `currentColor`.

## Routes

| Route                       | Behaviour                                                         |
| --------------------------- | ----------------------------------------------------------------- |
| `/`                         | `AuthPage`; redirects to `/dashboard` when already authenticated  |
| `/dashboard`                | protected; project list, create and delete                        |
| `/projects/:projectId/chat` | protected; upload, chat sessions, streamed answers with citations |
| anything else               | redirects to `/`                                                  |
