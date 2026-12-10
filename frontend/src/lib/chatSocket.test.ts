import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChatSocket as ChatSocketClass } from "./chatSocket";

/**
 * Tests for the chat socket's reconnect policy.
 *
 * These exist because the failure modes are the kind you cannot reproduce by
 * clicking: an expired token that refreshes forever in a loop, or a reconnect
 * storm against a backend that is deliberately refusing the connection. Both
 * are invisible in a happy-path demo and obvious to the server's logs.
 */

const CLOSE_UNAUTHORIZED = 4401;
const CLOSE_NOT_FOUND = 4404;
const CLOSE_FORBIDDEN_ORIGIN = 4403;

/** A WebSocket stand-in that records instances and is driven by the test. */
class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  static readonly OPEN = 1;

  readonly OPEN = 1;
  readonly url: string;
  readyState = 1;
  sent: string[] = [];

  onopen: (() => void) | null = null;
  onmessage: ((event: MessageEvent<string>) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;

  constructor(url: string) {
    this.url = url;
    FakeWebSocket.instances.push(this);
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    this.readyState = 3;
  }

  /** Drive a server-side close from the test. */
  serverClose(code: number): void {
    this.readyState = 3;
    this.onclose?.({ code } as CloseEvent);
  }

  emit(frame: unknown): void {
    this.onmessage?.({ data: JSON.stringify(frame) } as MessageEvent<string>);
  }
}

const refreshOnce = vi.fn();
const getAccessToken = vi.fn();

vi.mock("./apiClient", () => ({
  refreshOnce: () => refreshOnce() as unknown,
  getAccessToken: () => getAccessToken() as unknown,
}));

// Imported dynamically after the globals are stubbed, so the module sees
// the fake WebSocket; the type comes from the static import above.
let ChatSocket: typeof ChatSocketClass;

beforeEach(async () => {
  vi.resetModules();
  FakeWebSocket.instances = [];
  refreshOnce.mockReset();
  getAccessToken.mockReset();
  getAccessToken.mockReturnValue("access-token");
  refreshOnce.mockResolvedValue({ access_token: "fresh" });

  vi.stubGlobal("WebSocket", FakeWebSocket);
  vi.stubGlobal("window", { location: { protocol: "http:", host: "localhost:5173" } });
  ({ ChatSocket } = await import("./chatSocket"));
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

async function connected(): Promise<FakeWebSocket> {
  const socket = new ChatSocket("p1", {});
  socket.connect();
  const ws = FakeWebSocket.instances[0];
  ws.onopen?.();
  await vi.waitFor(() => {
    expect(ws.sent.length).toBe(1);
  });
  return ws;
}

describe("chat socket", () => {
  it("sends the token in the first frame, never in the url", async () => {
    const ws = await connected();
    expect(ws.url).toBe("ws://localhost:5173/api/v1/projects/p1/chat/ws");
    // A token in the query string would land in access logs and proxies.
    expect(ws.url).not.toContain("access-token");
    expect(JSON.parse(ws.sent[0])).toEqual({ type: "auth", token: "access-token" });
  });

  it("refreshes exactly once on a 4401 and reconnects", async () => {
    const ws = await connected();
    ws.serverClose(CLOSE_UNAUTHORIZED);

    await vi.waitFor(() => {
      expect(FakeWebSocket.instances.length).toBe(2);
    });
    expect(refreshOnce).toHaveBeenCalledTimes(1);
  });

  it("does not refresh a second time for the same socket", async () => {
    const ws = await connected();
    ws.serverClose(CLOSE_UNAUTHORIZED);
    await vi.waitFor(() => {
      expect(FakeWebSocket.instances.length).toBe(2);
    });

    // The reconnected socket is refused again: without the one-shot guard
    // this is an endless refresh/reconnect loop against the backend.
    const second = FakeWebSocket.instances[1];
    second.serverClose(CLOSE_UNAUTHORIZED);
    await vi.waitFor(() => {
      expect(refreshOnce).toHaveBeenCalledTimes(1);
    });
    expect(FakeWebSocket.instances.length).toBe(2);
  });

  it("reports an expired session when the refresh fails", async () => {
    refreshOnce.mockResolvedValue(null);
    const expired = vi.fn();
    const socket = new ChatSocket("p1", { onSessionExpired: expired });
    socket.connect();
    const ws = FakeWebSocket.instances[0];
    ws.onopen?.();
    ws.serverClose(CLOSE_UNAUTHORIZED);

    await vi.waitFor(() => {
      expect(expired).toHaveBeenCalledTimes(1);
    });
    expect(FakeWebSocket.instances.length).toBe(1);
  });

  it("does not reconnect after a 4404", async () => {
    const onError = vi.fn();
    const socket = new ChatSocket("p1", { onError });
    socket.connect();
    const ws = FakeWebSocket.instances[0];
    ws.onopen?.();
    ws.serverClose(CLOSE_NOT_FOUND);

    await vi.waitFor(() => {
      expect(onError).toHaveBeenCalledWith("project_not_found", expect.any(String));
    });
    // Retrying would fail identically every time; that is a busy loop.
    expect(FakeWebSocket.instances.length).toBe(1);
    expect(refreshOnce).not.toHaveBeenCalled();
  });

  it("does not reconnect after a 4403", async () => {
    const socket = new ChatSocket("p1", { onError: vi.fn() });
    socket.connect();
    FakeWebSocket.instances[0].serverClose(CLOSE_FORBIDDEN_ORIGIN);
    await Promise.resolve();
    expect(FakeWebSocket.instances.length).toBe(1);
  });

  it("backs off on an abnormal close and gives up as offline", async () => {
    vi.useFakeTimers();
    const offline = vi.fn();
    const socket = new ChatSocket("p1", { onOffline: offline });
    socket.connect();

    for (let i = 0; i < 5; i += 1) {
      FakeWebSocket.instances[FakeWebSocket.instances.length - 1].serverClose(1006);
      await vi.advanceTimersByTimeAsync(20000);
    }
    expect(FakeWebSocket.instances.length).toBe(6);

    FakeWebSocket.instances[5].serverClose(1006);
    await vi.advanceTimersByTimeAsync(0);
    expect(offline).toHaveBeenCalledTimes(1);
  });

  it("close() stops reconnection", async () => {
    vi.useFakeTimers();
    const socket = new ChatSocket("p1", {});
    socket.connect();
    const ws = FakeWebSocket.instances[0];

    socket.close();
    ws.serverClose(1006);
    await vi.advanceTimersByTimeAsync(30000);

    // The StrictMode double-mount relies on this: the first socket must go
    // away cleanly instead of racing a second stream into the same thread.
    expect(FakeWebSocket.instances.length).toBe(1);
  });

  it("resets the backoff once a handshake completes", async () => {
    vi.useFakeTimers();
    const socket = new ChatSocket("p1", {});
    socket.connect();

    FakeWebSocket.instances[0].serverClose(1006);
    await vi.advanceTimersByTimeAsync(1000);
    expect(FakeWebSocket.instances.length).toBe(2);

    const second = FakeWebSocket.instances[1];
    second.onopen?.();
    second.emit({ type: "ready" });

    // Back to the first delay, not the second.
    second.serverClose(1006);
    await vi.advanceTimersByTimeAsync(1000);
    expect(FakeWebSocket.instances.length).toBe(3);
  });
});
