import type {
  ChatMessage,
  ChatSession,
  ChunkDetail,
  DocumentResponse,
  FieldError,
  ProjectResponse,
  TokenResponse,
  UserResponse,
} from "../types/api";

/**
 * Thin fetch wrapper for the auth API.
 *
 * Two rules drive the whole design:
 *
 * 1. The access token lives in a module-scoped variable and NOWHERE else.
 *    It is never written to localStorage or sessionStorage, so an XSS bug
 *    cannot lift a persistent session out of web storage. The cost is that a
 *    reload loses it, which is why `AuthContext` recovers on mount.
 * 2. The refresh token is an httpOnly cookie, which means every request must
 *    be sent with `credentials: "include"` and the backend *rotates* the
 *    cookie on each use. Rotation comes with reuse detection: presenting an
 *    already-spent refresh token revokes the whole session chain. So refresh
 *    must be single-flight — see `refreshOnce`.
 */

const API_BASE = "/api/v1";

/** Endpoints that must never trigger a refresh: they *are* the auth handshake. */
const NO_REFRESH_PATHS = ["/auth/login", "/auth/signup", "/auth/refresh"];

let accessToken: string | null = null;

export function getAccessToken(): string | null {
  return accessToken;
}

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function clearAccessToken(): void {
  accessToken = null;
}

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly fieldErrors: FieldError[];

  constructor(
    status: number,
    code: string,
    message: string,
    requestId: string | null = null,
    fieldErrors: FieldError[] = [],
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.fieldErrors = fieldErrors;
  }
}

/** A network failure or an offline browser — never a server verdict. */
export class NetworkError extends Error {
  constructor(message = "Could not reach the server. Check your connection and try again.") {
    super(message);
    this.name = "NetworkError";
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asText(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value.trim() : null;
}

function fallbackMessage(status: number): string {
  switch (status) {
    case 400:
      return "That request could not be processed.";
    case 401:
      return "Invalid email or password.";
    case 403:
      return "You do not have access to that.";
    case 404:
      return "We could not find what you asked for.";
    case 409:
      return "That email is already registered.";
    case 422:
      return "Please check the details you entered.";
    case 423:
      return "This account is temporarily locked after too many failed attempts.";
    case 429:
      return "Too many attempts. Please wait a moment and try again.";
    default:
      return status >= 500
        ? "Something went wrong on our end. Please try again."
        : "Something went wrong. Please try again.";
  }
}

/**
 * Pulls field errors out of either envelope:
 *   `details: [{ field, code, message }]`           (this API)
 *   `detail:  [{ loc: ["body","email"], msg, … }]`  (FastAPI's default 422)
 */
function toFieldErrors(value: unknown): FieldError[] {
  if (!Array.isArray(value)) return [];

  const errors: FieldError[] = [];
  for (const entry of value) {
    if (!isRecord(entry)) continue;

    let field = asText(entry.field);
    if (field === null && Array.isArray(entry.loc)) {
      const last = entry.loc.at(-1);
      field = asText(last);
    }

    const message = asText(entry.message) ?? asText(entry.msg);
    if (field === null || message === null) continue;

    const code = asText(entry.code) ?? asText(entry.type);
    errors.push({ field, message, ...(code !== null ? { code } : {}) });
  }
  return errors;
}

/**
 * The error body is read defensively. Known shapes:
 *   `{ error:  { code, message, details, request_id } }`
 *   `{ detail: { code, message, request_id } }`
 *   `{ detail: "plain string" }`      ← must not render as "[object Object]"
 *   `{ detail: [ … ] }`              ← FastAPI validation errors
 *   no body at all
 */
async function toApiError(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = (await response.json()) as unknown;
  } catch {
    // Empty or non-JSON body; the status alone has to carry the meaning.
  }

  let code = `http_${String(response.status)}`;
  let message: string | null = null;
  let requestId: string | null = null;
  let fieldErrors: FieldError[] = [];

  if (isRecord(body)) {
    const envelope = isRecord(body.error) ? body.error : isRecord(body.detail) ? body.detail : null;

    if (envelope !== null) {
      code = asText(envelope.code) ?? code;
      message = asText(envelope.message);
      requestId = asText(envelope.request_id);
      fieldErrors = toFieldErrors(envelope.details ?? envelope.detail);
    } else if (typeof body.detail === "string") {
      message = asText(body.detail);
    } else if (Array.isArray(body.detail)) {
      fieldErrors = toFieldErrors(body.detail);
      message = fieldErrors[0]?.message ?? null;
    } else {
      message = asText(body.message);
    }

    requestId ??= asText(body.request_id);
  }

  return new ApiError(
    response.status,
    code,
    message ?? fallbackMessage(response.status),
    requestId,
    fieldErrors,
  );
}

// ---------------------------------------------------------------------------
// Single-flight refresh
// ---------------------------------------------------------------------------

export interface RefreshResult {
  accessToken: string;
  /** Present only when the backend embeds the user alongside the tokens. */
  user: UserResponse | null;
}

let refreshPromise: Promise<RefreshResult | null> | null = null;

/**
 * Never rejects: a failed refresh simply means "no session", which every
 * caller treats as `unauthenticated`. That keeps the shared promise safe to
 * await from many places without unhandled-rejection noise.
 */
async function performRefresh(): Promise<RefreshResult | null> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/auth/refresh`, {
      method: "POST",
      credentials: "include",
      headers: { Accept: "application/json" },
    });
  } catch {
    accessToken = null;
    return null;
  }

  if (!response.ok) {
    accessToken = null;
    return null;
  }

  let payload: TokenResponse;
  try {
    payload = (await response.json()) as TokenResponse;
  } catch {
    accessToken = null;
    return null;
  }

  if (typeof payload.access_token !== "string" || payload.access_token === "") {
    accessToken = null;
    return null;
  }

  accessToken = payload.access_token;
  return { accessToken: payload.access_token, user: payload.user ?? null };
}

/**
 * THE single entry point for refreshing. Every concurrent caller awaits the
 * same in-flight promise, so only one `/auth/refresh` is ever on the wire.
 *
 * Why it matters twice over:
 *  - Two parallel 401s would otherwise fire two refreshes; the second presents
 *    a token the first just rotated away, reuse detection fires, and the whole
 *    session chain is revoked.
 *  - React 19 StrictMode double-invokes mount effects in development, so the
 *    session-recovery effect in `AuthContext` runs twice. Without this guard
 *    that alone logs the user out — but only in dev, which is a nasty thing to
 *    debug. The second invocation lands here while the first is still in
 *    flight and gets the same promise.
 */
export function refreshOnce(): Promise<RefreshResult | null> {
  refreshPromise ??= performRefresh().finally(() => {
    refreshPromise = null;
  });
  return refreshPromise;
}

// ---------------------------------------------------------------------------
// Request pipeline
// ---------------------------------------------------------------------------

export interface RequestOptions {
  method?: "GET" | "POST" | "DELETE";
  body?: unknown;
  /** Send the bearer token, and refresh-and-retry once on a 401. */
  auth?: boolean;
  signal?: AbortSignal;
}

const SESSION_EXPIRED = (): ApiError =>
  new ApiError(401, "session_expired", "Your session has expired. Please sign in again.");

/**
 * Exported so the retry pipeline can be tested directly with an authenticated
 * POST. The `api` object below has no such endpoint yet (`/auth/me` is the
 * only authenticated call and it is a GET), so body re-serialisation on retry
 * is otherwise unreachable from a test. Phase 2 will use this directly.
 */
export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, auth = false, signal } = options;

  // FormData must be handed to fetch untouched. Serialising it would destroy
  // the files, and setting Content-Type ourselves would omit the multipart
  // boundary the browser generates - the request then fails to parse server
  // side with an error that points at the server, not at this line.
  const isFormData = body instanceof FormData;

  const send = async (token: string | null): Promise<Response> => {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (body !== undefined && !isFormData) headers["Content-Type"] = "application/json";
    if (token !== null) headers.Authorization = `Bearer ${token}`;

    try {
      return await fetch(`${API_BASE}${path}`, {
        method,
        credentials: "include", // the refresh cookie must travel with every call
        headers,
        // A FormData instance is re-readable, so the one-shot retry below can
        // resend this exact object after a refresh.
        ...(body !== undefined ? { body: isFormData ? body : JSON.stringify(body) } : {}),
        ...(signal !== undefined ? { signal } : {}),
      });
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
      throw new NetworkError();
    }
  };

  let token: string | null = null;
  let alreadyRefreshed = false;

  if (auth) {
    token = accessToken;
    if (token === null) {
      // Nothing in memory (a reload just wiped it): mint one from the cookie
      // before spending a request on a guaranteed 401.
      const session = await refreshOnce();
      alreadyRefreshed = true;
      if (session === null) throw SESSION_EXPIRED();
      token = session.accessToken;
    }
  }

  let response = await send(token);

  const mayRefresh = auth && !NO_REFRESH_PATHS.includes(path);
  if (response.status === 401 && mayRefresh && !alreadyRefreshed) {
    const session = await refreshOnce();
    if (session === null) throw SESSION_EXPIRED();
    // Exactly one retry. A second 401 is a real auth failure and propagates.
    response = await send(session.accessToken);
  }

  if (!response.ok) throw await toApiError(response);

  if (response.status === 204) return undefined as T;

  const text = await response.text();
  if (text === "") return undefined as T;
  return JSON.parse(text) as T;
}

// ---------------------------------------------------------------------------
// Endpoints
// ---------------------------------------------------------------------------

export const api = {
  /** 201 with the new user. Does NOT establish a session. */
  signup(email: string, password: string): Promise<UserResponse> {
    return request<UserResponse>("/auth/signup", { method: "POST", body: { email, password } });
  },

  /** Stores the access token in memory; the refresh cookie is set by the server. */
  async login(email: string, password: string): Promise<TokenResponse> {
    const tokens = await request<TokenResponse>("/auth/login", {
      method: "POST",
      body: { email, password },
    });
    accessToken = tokens.access_token;
    return tokens;
  },

  /** Clears the in-memory token even if the server call fails. */
  async logout(): Promise<void> {
    try {
      await request<void>("/auth/logout", { method: "POST" });
    } finally {
      accessToken = null;
    }
  },

  me(signal?: AbortSignal): Promise<UserResponse> {
    return request<UserResponse>("/auth/me", {
      auth: true,
      ...(signal !== undefined ? { signal } : {}),
    });
  },

  /**
   * All four are authenticated, so they inherit the single-flight refresh and
   * the one-shot retry above for free. `create` is the app's first
   * authenticated POST, making it the first production caller to exercise the
   * retry's body re-serialisation.
   *
   * There is no `userId` parameter anywhere here by design: the server reads
   * the owner from the access token, so the client cannot name one.
   */
  projects: {
    list(signal?: AbortSignal): Promise<ProjectResponse[]> {
      return request<ProjectResponse[]>("/projects", {
        auth: true,
        ...(signal !== undefined ? { signal } : {}),
      });
    },

    create(name: string, description: string | null): Promise<ProjectResponse> {
      return request<ProjectResponse>("/projects", {
        method: "POST",
        auth: true,
        body: { name, description },
      });
    },

    remove(projectId: string): Promise<void> {
      return request<void>(`/projects/${encodeURIComponent(projectId)}`, {
        method: "DELETE",
        auth: true,
      });
    },

    get(projectId: string, signal?: AbortSignal): Promise<ProjectResponse> {
      return request<ProjectResponse>(`/projects/${encodeURIComponent(projectId)}`, {
        auth: true,
        ...(signal !== undefined ? { signal } : {}),
      });
    },
  },

  documents: {
    /** 202: the rows exist, the parsing has only been queued. */
    upload(projectId: string, files: File[]): Promise<DocumentResponse[]> {
      const form = new FormData();
      for (const file of files) form.append("files", file);
      return request<DocumentResponse[]>(`/projects/${encodeURIComponent(projectId)}/documents`, {
        method: "POST",
        auth: true,
        body: form,
      });
    },

    list(projectId: string, signal?: AbortSignal): Promise<DocumentResponse[]> {
      return request<DocumentResponse[]>(`/projects/${encodeURIComponent(projectId)}/documents`, {
        auth: true,
        ...(signal !== undefined ? { signal } : {}),
      });
    },
  },

  chat: {
    sessions(projectId: string, signal?: AbortSignal): Promise<ChatSession[]> {
      return request<ChatSession[]>(`/projects/${encodeURIComponent(projectId)}/chat/sessions`, {
        auth: true,
        ...(signal !== undefined ? { signal } : {}),
      });
    },

    messages(projectId: string, sessionId: string, signal?: AbortSignal): Promise<ChatMessage[]> {
      return request<ChatMessage[]>(
        `/projects/${encodeURIComponent(projectId)}/chat/sessions/${encodeURIComponent(sessionId)}/messages`,
        { auth: true, ...(signal !== undefined ? { signal } : {}) },
      );
    },

    deleteSession(projectId: string, sessionId: string): Promise<void> {
      return request<void>(
        `/projects/${encodeURIComponent(projectId)}/chat/sessions/${encodeURIComponent(sessionId)}`,
        { method: "DELETE", auth: true },
      );
    },

    chunk(projectId: string, chunkId: string, signal?: AbortSignal): Promise<ChunkDetail> {
      return request<ChunkDetail>(
        `/projects/${encodeURIComponent(projectId)}/chunks/${encodeURIComponent(chunkId)}`,
        { auth: true, ...(signal !== undefined ? { signal } : {}) },
      );
    },
  },
};
