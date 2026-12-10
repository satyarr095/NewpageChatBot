import { getAccessToken, refreshOnce } from "./apiClient";
import type { ChatStage, ClientFrame, ServerFrame, Source } from "../types/api";

export interface ChatSocketHandlers {
  onReady?: () => void;
  onSession?: (sessionId: string, title: string) => void;
  onStage?: (stage: ChatStage) => void;
  onSources?: (sources: Source[]) => void;
  onToken?: (delta: string) => void;
  onDone?: (status: "complete" | "partial", cited: number[], messageId?: string) => void;
  onError?: (code: string, message: string) => void;
  /** The refresh could not recover the connection; the user must sign in. */
  onSessionExpired?: () => void;
  /** Repeated abnormal closes: the backend is unreachable. */
  onOffline?: () => void;
}

/** Application close codes, mirroring app/retrieval/ws.py. */
const CLOSE_UNAUTHORIZED = 4401;
const CLOSE_FORBIDDEN_ORIGIN = 4403;
const CLOSE_NOT_FOUND = 4404;
const CLOSE_AUTH_TIMEOUT = 4408;

const BACKOFF_MS = [1000, 2000, 4000, 8000, 16000];

function socketUrl(projectId: string): string {
  // Derived from the page, never hardcoded: the dev server proxies /api, and
  // a page served over https must use wss or the browser blocks it.
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${window.location.host}/api/v1/projects/${encodeURIComponent(
    projectId,
  )}/chat/ws`;
}

export class ChatSocket {
  private ws: WebSocket | null = null;
  private closedByUs = false;
  private attempt = 0;
  private refreshedForThisSocket = false;
  private reconnectTimer: ReturnType<typeof setTimeout> | undefined;

  private readonly projectId: string;
  private readonly handlers: ChatSocketHandlers;

  constructor(projectId: string, handlers: ChatSocketHandlers) {
    this.projectId = projectId;
    this.handlers = handlers;
  }

  connect(): void {
    this.closedByUs = false;
    this.open();
  }

  private open(): void {
    const ws = new WebSocket(socketUrl(this.projectId));
    this.ws = ws;

    ws.onopen = () => {
      void this.authenticate(ws);
    };

    ws.onmessage = (event: MessageEvent<string>) => {
      let frame: ServerFrame;
      try {
        frame = JSON.parse(event.data) as ServerFrame;
      } catch {
        return; // A frame we cannot parse is not worth tearing the socket down.
      }
      this.dispatch(frame);
    };

    ws.onclose = (event: CloseEvent) => {
      if (this.closedByUs) return;
      void this.handleClose(event.code);
    };
  }

  private async authenticate(ws: WebSocket): Promise<void> {
    // The token travels in the first frame, never the URL: query strings end
    // up in access logs, proxies and browser history.
    let token = getAccessToken();
    if (token === null) {
      await refreshOnce();
      token = getAccessToken();
    }
    if (token === null) {
      this.closedByUs = true;
      ws.close();
      this.handlers.onSessionExpired?.();
      return;
    }
    if (ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "auth", token } satisfies ClientFrame));
    }
  }

  private async handleClose(code: number): Promise<void> {
    // The origin was rejected or the project is not ours. Reconnecting would
    // fail identically every time, so it would only be a busy loop.
    if (code === CLOSE_FORBIDDEN_ORIGIN || code === CLOSE_NOT_FOUND) {
      this.handlers.onError?.(
        code === CLOSE_NOT_FOUND ? "project_not_found" : "forbidden",
        "This project is not available.",
      );
      return;
    }

    if (code === CLOSE_UNAUTHORIZED) {
      // Exactly one refresh per socket. Without this guard an expired session
      // produces an endless refresh/reconnect loop against the backend.
      if (this.refreshedForThisSocket) {
        this.handlers.onSessionExpired?.();
        return;
      }
      this.refreshedForThisSocket = true;
      const refreshed = await refreshOnce();
      if (refreshed === null) {
        this.handlers.onSessionExpired?.();
        return;
      }
      this.open();
      return;
    }

    if (code === CLOSE_AUTH_TIMEOUT) {
      this.handlers.onSessionExpired?.();
      return;
    }

    const delay = BACKOFF_MS[this.attempt];
    if (delay === undefined) {
      this.handlers.onOffline?.();
      return;
    }
    this.attempt += 1;
    this.reconnectTimer = setTimeout(() => {
      if (!this.closedByUs) this.open();
    }, delay);
  }

  private dispatch(frame: ServerFrame): void {
    switch (frame.type) {
      case "ready":
        // A completed handshake is what proves the connection healthy, so the
        // backoff and the one-shot refresh both reset here.
        this.attempt = 0;
        this.refreshedForThisSocket = false;
        this.handlers.onReady?.();
        break;
      case "session":
        this.handlers.onSession?.(frame.session_id, frame.title);
        break;
      case "status":
        this.handlers.onStage?.(frame.stage);
        break;
      case "sources":
        this.handlers.onSources?.(frame.sources);
        break;
      case "token":
        this.handlers.onToken?.(frame.delta);
        break;
      case "done":
        this.handlers.onDone?.(frame.status, frame.cited, frame.message_id);
        break;
      case "error":
        this.handlers.onError?.(frame.code, frame.message);
        break;
    }
  }

  private send(frame: ClientFrame): boolean {
    if (this.ws === null || this.ws.readyState !== WebSocket.OPEN) return false;
    this.ws.send(JSON.stringify(frame));
    return true;
  }

  ask(requestId: string, sessionId: string | null, content: string): boolean {
    return this.send({ type: "ask", request_id: requestId, session_id: sessionId, content });
  }

  cancel(requestId: string): boolean {
    return this.send({ type: "cancel", request_id: requestId });
  }

  close(): void {
    this.closedByUs = true;
    if (this.reconnectTimer !== undefined) clearTimeout(this.reconnectTimer);
    this.ws?.close();
    this.ws = null;
  }
}
