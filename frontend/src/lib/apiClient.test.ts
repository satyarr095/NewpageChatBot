import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type * as ApiClientModule from "./apiClient";

/**
 * Tests for the refresh pipeline in `apiClient.ts`.
 *
 * These exist because the failure modes here are intermittent and effectively
 * impossible to reproduce by hand: a second concurrent `/auth/refresh` presents
 * a token the first one just rotated away, the backend's reuse detection fires,
 * and the entire session family is revoked. Driving a browser proves the happy
 * path once; only a request-count assertion proves the invariant.
 *
 * The module keeps the access token and the in-flight refresh promise in
 * module scope, so every test re-imports it through `vi.resetModules()` to get
 * a clean store.
 */

const API_BASE = "/api/v1";

interface RecordedCall {
  url: string;
  method: string;
  authorization: string | null;
  body: string | null;
  /** Null when the caller let the browser set it, as FormData requires. */
  contentType: string | null;
  /** The exact FormData instance handed to fetch, when there was one. */
  formData: FormData | null;
}

/** A fetch stub that routes on path and records everything it was sent. */
class FetchHarness {
  readonly calls: RecordedCall[] = [];
  private readonly handlers = new Map<string, (call: RecordedCall) => Response>();

  on(path: string, handler: (call: RecordedCall) => Response): this {
    this.handlers.set(`${API_BASE}${path}`, handler);
    return this;
  }

  countOf(path: string): number {
    return this.calls.filter((call) => call.url === `${API_BASE}${path}`).length;
  }

  callsTo(path: string): RecordedCall[] {
    return this.calls.filter((call) => call.url === `${API_BASE}${path}`);
  }

  install(): void {
    const fetchStub = (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = new Headers(init?.headers);
      const call: RecordedCall = {
        url,
        method: init?.method ?? "GET",
        authorization: headers.get("Authorization"),
        body: typeof init?.body === "string" ? init.body : null,
        contentType: headers.get("Content-Type"),
        formData: init?.body instanceof FormData ? init.body : null,
      };
      this.calls.push(call);

      const handler = this.handlers.get(url);
      if (handler === undefined) {
        throw new Error(`Unexpected request to ${url}`);
      }
      return Promise.resolve(handler(call));
    };

    vi.stubGlobal("fetch", vi.fn(fetchStub));
  }
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const USER = {
  id: "11111111-2222-3333-4444-555555555555",
  email: "tester@example.com",
  is_active: true,
  created_at: "2026-12-09T12:30:00Z",
};

function tokens(accessToken: string, withUser = true): Record<string, unknown> {
  return {
    access_token: accessToken,
    token_type: "bearer",
    expires_in: 900,
    ...(withUser ? { user: USER } : {}),
  };
}

const unauthorized = (): Response =>
  json(401, {
    error: {
      code: "invalid_token",
      message: "Not authenticated.",
      details: null,
      request_id: "test-request-id",
    },
  });

let client: typeof ApiClientModule;
let http: FetchHarness;

beforeEach(async () => {
  vi.resetModules();
  http = new FetchHarness();
  http.install();
  client = await import("./apiClient");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("single-flight refresh", () => {
  it("collapses five concurrent 401s into exactly one /auth/refresh", async () => {
    http
      .on("/auth/me", (call) =>
        call.authorization === "Bearer fresh" ? json(200, USER) : unauthorized(),
      )
      .on("/auth/refresh", () => json(200, tokens("fresh")));

    client.setAccessToken("stale");

    const results = await Promise.all([
      client.api.me(),
      client.api.me(),
      client.api.me(),
      client.api.me(),
      client.api.me(),
    ]);

    // THE assertion. Two refreshes here would trip server-side reuse
    // detection and revoke the whole session family.
    expect(http.countOf("/auth/refresh")).toBe(1);

    expect(results).toHaveLength(5);
    for (const user of results) {
      expect(user.email).toBe(USER.email);
    }

    // Five first attempts with the stale token, five retries with the new one.
    const meCalls = http.callsTo("/auth/me");
    expect(meCalls).toHaveLength(10);
    expect(meCalls.filter((call) => call.authorization === "Bearer stale")).toHaveLength(5);
    expect(meCalls.filter((call) => call.authorization === "Bearer fresh")).toHaveLength(5);
  });

  it("shares one call between two refreshOnce() in the same tick (StrictMode shape)", async () => {
    http.on("/auth/refresh", () => json(200, tokens("fresh")));

    // This is literally what AuthContext's mount effect does twice under
    // React 19 StrictMode in development. Without the shared promise the
    // second call presents the refresh token the first one just rotated
    // away, reuse detection fires, and the user is logged out — in dev only,
    // which is a miserable thing to track down.
    const first = client.refreshOnce();
    const second = client.refreshOnce();

    // Same promise object: the second caller joined, it did not start work.
    expect(second).toBe(first);

    const [a, b] = await Promise.all([first, second]);

    expect(http.countOf("/auth/refresh")).toBe(1);
    expect(a).toBe(b);
    expect(a?.accessToken).toBe("fresh");
    expect(a?.user?.email).toBe(USER.email);
    expect(client.getAccessToken()).toBe("fresh");
  });

  it("resets the latch so a later 401 can refresh again", async () => {
    let currentToken = "first";
    http
      .on("/auth/me", (call) =>
        call.authorization === `Bearer ${currentToken}` ? json(200, USER) : unauthorized(),
      )
      .on("/auth/refresh", () => json(200, tokens(currentToken)));

    client.setAccessToken("stale");
    await client.api.me();
    expect(http.countOf("/auth/refresh")).toBe(1);

    // Simulate the new token expiring later in the session.
    currentToken = "second";
    await client.api.me();

    // A fresh refresh, not a wedged promise left over from the first one.
    expect(http.countOf("/auth/refresh")).toBe(2);
  });
});

describe("failed refresh", () => {
  it("clears the token and rejects every waiter with one refresh call", async () => {
    http.on("/auth/me", () => unauthorized()).on("/auth/refresh", () => unauthorized());

    client.setAccessToken("stale");

    const outcomes = await Promise.allSettled([client.api.me(), client.api.me(), client.api.me()]);

    expect(http.countOf("/auth/refresh")).toBe(1);
    expect(client.getAccessToken()).toBeNull();

    // The implementation has no session-expired callback; the observable
    // contract is that every waiter rejects with the same session_expired
    // ApiError, which is what AuthContext turns into a logout.
    expect(outcomes.every((outcome) => outcome.status === "rejected")).toBe(true);
    for (const outcome of outcomes) {
      expect(outcome.status).toBe("rejected");
      if (outcome.status !== "rejected") continue;
      expect(outcome.reason).toBeInstanceOf(client.ApiError);
      const error = outcome.reason as InstanceType<typeof client.ApiError>;
      expect(error.code).toBe("session_expired");
      expect(error.status).toBe(401);
    }
  });
});

describe("retry cap", () => {
  it("retries exactly once, then propagates the second 401", async () => {
    http
      .on("/auth/me", () => unauthorized()) // never accepts, even after refresh
      .on("/auth/refresh", () => json(200, tokens("fresh")));

    client.setAccessToken("stale");

    await expect(client.api.me()).rejects.toBeInstanceOf(client.ApiError);

    // One refresh, two attempts total — no loop.
    expect(http.countOf("/auth/refresh")).toBe(1);
    expect(http.countOf("/auth/me")).toBe(2);
  });
});

describe("retried request", () => {
  it("re-serialises the body instead of reusing a consumed stream", async () => {
    const payload = { question: "what is in the contract?", limit: 10 };

    http
      .on("/echo", (call) =>
        call.authorization === "Bearer fresh" ? json(200, { ok: true }) : unauthorized(),
      )
      .on("/auth/refresh", () => json(200, tokens("fresh")));

    client.setAccessToken("stale");

    await client.request("/echo", { method: "POST", body: payload, auth: true });

    const echoCalls = http.callsTo("/echo");
    expect(echoCalls).toHaveLength(2);

    // The classic hand-rolled-retry bug is reusing a Request object, whose
    // body stream is already consumed by the first attempt. Both attempts
    // must carry the identical serialised body.
    expect(echoCalls[0]?.body).toBe(JSON.stringify(payload));
    expect(echoCalls[1]?.body).toBe(JSON.stringify(payload));
    expect(echoCalls[1]?.method).toBe("POST");
    expect(echoCalls[1]?.authorization).toBe("Bearer fresh");
  });
});

describe("no recursion", () => {
  it("does not refresh again when /auth/refresh itself returns 401", async () => {
    http.on("/auth/me", () => json(200, USER)).on("/auth/refresh", () => unauthorized());

    // No access token in memory: the pre-flight refresh runs and fails.
    await expect(client.api.me()).rejects.toBeInstanceOf(client.ApiError);

    expect(http.countOf("/auth/refresh")).toBe(1);
    // The request is abandoned rather than sent with no credentials.
    expect(http.countOf("/auth/me")).toBe(0);
  });

  it("never refreshes for the auth handshake endpoints", async () => {
    http
      .on("/auth/login", () => unauthorized())
      .on("/auth/refresh", () => json(200, tokens("fresh")));

    client.setAccessToken("stale");

    await expect(
      client.request("/auth/login", {
        method: "POST",
        body: { email: USER.email, password: "irrelevant" },
        auth: true,
      }),
    ).rejects.toBeInstanceOf(client.ApiError);

    expect(http.countOf("/auth/refresh")).toBe(0);
    expect(http.countOf("/auth/login")).toBe(1);
  });
});

describe("FormData uploads", () => {
  const pdf = (name: string): File =>
    new File([new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x2d])], name, {
      type: "application/pdf",
    });

  it("sends FormData untouched and lets the browser set Content-Type", async () => {
    http.on("/projects/p1/documents", () => json(202, []));
    client.setAccessToken("fresh");

    await client.api.documents.upload("p1", [pdf("a.pdf"), pdf("b.pdf")]);

    const [call] = http.callsTo("/projects/p1/documents");
    // If we set Content-Type ourselves the multipart boundary is missing and
    // the server cannot parse the body, so its absence is the assertion.
    expect(call.contentType).toBeNull();
    expect(call.formData).toBeInstanceOf(FormData);
    expect(call.body).toBeNull();
    expect(call.formData?.getAll("files")).toHaveLength(2);
  });

  it("resends the same FormData after refreshing on a 401", async () => {
    http
      .on("/projects/p1/documents", (call) =>
        call.authorization === "Bearer fresh" ? json(202, []) : unauthorized(),
      )
      .on("/auth/refresh", () => json(200, tokens("fresh")));

    client.setAccessToken("stale");

    await client.api.documents.upload("p1", [pdf("a.pdf")]);

    const calls = http.callsTo("/projects/p1/documents");
    expect(calls).toHaveLength(2);
    expect(http.countOf("/auth/refresh")).toBe(1);

    // The retry must carry the files, not an empty or consumed body. A stream
    // body would be exhausted by the first attempt; FormData is re-readable,
    // which is why the retry can reuse the very same object.
    expect(calls[1].contentType).toBeNull();
    expect(calls[1].formData?.getAll("files")).toHaveLength(1);
    expect((calls[1].formData?.getAll("files")[0] as File).name).toBe("a.pdf");
    expect(calls[1].formData).toBe(calls[0].formData);
  });
});
