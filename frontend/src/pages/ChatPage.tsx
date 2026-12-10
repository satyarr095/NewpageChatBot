import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AssistantMessage } from "../components/chat/AssistantMessage";
import { Composer } from "../components/chat/Composer";
import { EmptyState } from "../components/chat/EmptyState";
import { MessageList } from "../components/chat/MessageList";
import { SessionSidebar } from "../components/chat/SessionSidebar";
import { SourceDrawer } from "../components/chat/SourceDrawer";
import { StageIndicator } from "../components/chat/StageIndicator";
import { Alert } from "../components/ui/Alert";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { Spinner } from "../components/ui/Spinner";
import { ChatSocket } from "../lib/chatSocket";
import { api } from "../lib/apiClient";
import { toFormError } from "../lib/formErrors";
import { formatBytes } from "../lib/validation";
import type {
  ChatSession,
  ChatStage,
  DocumentResponse,
  DocumentStatus,
  ProjectResponse,
  Source,
} from "../types/api";

/** How often to re-check while anything is still being parsed. */
const POLL_INTERVAL_MS = 3000;
const MAX_QUESTION_CHARS = 4000;

interface Turn {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources: Source[];
  status: "complete" | "partial" | "error";
}

const STATUS_STYLE: Record<DocumentStatus, string> = {
  pending: "border-border bg-surface-muted text-text-muted",
  processing: "border-brand/40 bg-brand/10 text-brand",
  done: "border-emerald-500/40 bg-emerald-500/10 text-emerald-400",
  failed: "border-danger/40 bg-danger/10 text-danger",
};

const STATUS_LABEL: Record<DocumentStatus, string> = {
  pending: "Queued",
  processing: "Processing",
  done: "Ready",
  failed: "Failed",
};

function DocumentList({ documents }: { documents: DocumentResponse[] }) {
  if (documents.length === 0) return null;
  return (
    // The heading lives on the collapse toggle in ChatPage, so this renders
    // the list alone rather than repeating the label.
    <section className="pb-1">
      <ul className="mt-2 space-y-2">
        {documents.map((document) => (
          <li key={document.id} className="text-sm">
            <div className="flex items-center justify-between gap-3">
              <span className="truncate text-text">{document.filename}</span>
              <span className="flex shrink-0 items-center gap-2">
                <span className="text-xs text-text-muted">
                  {formatBytes(document.size_bytes)}
                  {document.status === "done" && document.total_chunks > 0
                    ? ` · ${String(document.total_chunks)} ${document.total_chunks === 1 ? "chunk" : "chunks"}`
                    : ""}
                </span>
                <span
                  className={`rounded-full border px-2 py-0.5 text-xs font-medium ${STATUS_STYLE[document.status]}`}
                >
                  {STATUS_LABEL[document.status]}
                </span>
              </span>
            </div>
            {document.status === "failed" && document.error !== null ? (
              <p className="mt-1 text-xs break-words text-danger">{document.error}</p>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function ChatPage() {
  const { projectId } = useParams<{ projectId: string }>();

  const [project, setProject] = useState<ProjectResponse | null>(null);
  const [documents, setDocuments] = useState<DocumentResponse[]>([]);
  const [docsOpen, setDocsOpen] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [activeSession, setActiveSession] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [stage, setStage] = useState<ChatStage | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [pendingSession, setPendingSession] = useState<ChatSession | null>(null);
  const [deletingSession, setDeletingSession] = useState(false);
  const [openSource, setOpenSource] = useState<{ n: number; chunkId: string } | null>(null);
  const [tick, setTick] = useState(0);

  const socketRef = useRef<ChatSocket | null>(null);
  const requestRef = useRef<string>("");
  // Token deltas are buffered and flushed once per frame: setState per token
  // would re-render the whole thread on every few characters.
  const bufferRef = useRef<string>("");
  const frameRef = useRef<number | undefined>(undefined);

  const flush = useCallback(() => {
    frameRef.current = undefined;
    const pending = bufferRef.current;
    if (pending === "") return;
    bufferRef.current = "";
    setTurns((prev) => {
      const next = [...prev];
      const last = next[next.length - 1];
      if (last?.role === "assistant") {
        next[next.length - 1] = { ...last, content: last.content + pending };
      }
      return next;
    });
    setTick((t) => t + 1);
  }, []);

  useEffect(() => {
    if (projectId === undefined) return;
    const controller = new AbortController();
    api.projects
      .get(projectId, controller.signal)
      .then((found) => {
        setProject(found);
        setLoading(false);
      })
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError(toFormError(cause).message);
        setLoading(false);
      });
    return () => {
      controller.abort();
    };
  }, [projectId]);

  useEffect(() => {
    if (projectId === undefined) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;

    const pollDocuments = async (): Promise<void> => {
      try {
        const rows = await api.documents.list(projectId, controller.signal);
        if (stopped) return;
        setDocuments(rows);
        const working = rows.some((row) => row.status === "pending" || row.status === "processing");
        if (working) timer = setTimeout(() => void pollDocuments(), POLL_INTERVAL_MS);
      } catch {
        // A failed poll is not worth surfacing; the next visit retries.
      }
    };
    void pollDocuments();

    api.chat
      .sessions(projectId, controller.signal)
      .then(setSessions)
      .catch(() => {
        // The thread still works without the sidebar populated.
      });

    return () => {
      stopped = true;
      if (timer !== undefined) clearTimeout(timer);
      controller.abort();
    };
  }, [projectId]);

  // One socket per project, owned by this effect. StrictMode mounts twice in
  // dev; close() in cleanup is what stops the first socket cleanly rather
  // than leaving two streams racing into the same thread.
  useEffect(() => {
    if (projectId === undefined) return;

    const socket = new ChatSocket(projectId, {
      onSession: (sessionId, title) => {
        setActiveSession(sessionId);
        setSessions((prev) => [
          { id: sessionId, title, updated_at: new Date().toISOString() },
          ...prev,
        ]);
      },
      onStage: setStage,
      onSources: (sources) => {
        setTurns((prev) => {
          const next = [...prev];
          const last = next[next.length - 1];
          if (last?.role === "assistant") next[next.length - 1] = { ...last, sources };
          return next;
        });
        setTick((t) => t + 1);
      },
      onToken: (delta) => {
        bufferRef.current += delta;
        frameRef.current ??= requestAnimationFrame(flush);
      },
      onDone: (status, cited) => {
        if (frameRef.current !== undefined) cancelAnimationFrame(frameRef.current);
        flush();
        setStreaming(false);
        setStage(null);
        setTurns((prev) => {
          const next = [...prev];
          const last = next[next.length - 1];
          if (last?.role === "assistant") {
            next[next.length - 1] = {
              ...last,
              status,
              sources: last.sources.map((s) => ({ ...s, cited: cited.includes(s.n) })),
            };
          }
          return next;
        });
        setTick((t) => t + 1);
      },
      onError: (_code, message) => {
        setStreaming(false);
        setStage(null);
        setChatError(message);
      },
      onSessionExpired: () => {
        setStreaming(false);
        setChatError("Your session expired. Sign in again to keep chatting.");
      },
      onOffline: () => {
        setStreaming(false);
        setChatError("Lost connection to the server.");
      },
    });

    socket.connect();
    socketRef.current = socket;

    return () => {
      if (frameRef.current !== undefined) cancelAnimationFrame(frameRef.current);
      socket.close();
      socketRef.current = null;
    };
  }, [projectId, flush]);

  const ready = documents.some((d) => d.status === "done");

  const send = (): void => {
    const text = draft.trim();
    if (text === "" || streaming) return;

    const requestId = crypto.randomUUID();
    requestRef.current = requestId;
    const sent = socketRef.current?.ask(requestId, activeSession, text) ?? false;
    if (!sent) {
      setChatError("Not connected. Try again in a moment.");
      return;
    }

    setChatError(null);
    setDraft("");
    setStreaming(true);
    setTurns((prev) => [
      ...prev,
      { id: requestId, role: "user", content: text, sources: [], status: "complete" },
      { id: `${requestId}-a`, role: "assistant", content: "", sources: [], status: "complete" },
    ]);
    setTick((t) => t + 1);
  };

  const selectSession = (sessionId: string): void => {
    if (projectId === undefined) return;
    setActiveSession(sessionId);
    setSidebarOpen(false);
    setChatError(null);
    api.chat
      .messages(projectId, sessionId)
      .then((rows) => {
        setTurns(
          rows.map((row) => ({
            id: row.id,
            role: row.role,
            content: row.content,
            sources: row.sources,
            status: row.status,
          })),
        );
        setTick((t) => t + 1);
      })
      .catch(() => {
        setChatError("That conversation could not be loaded.");
      });
  };

  const newChat = (): void => {
    setActiveSession(null);
    setTurns([]);
    setChatError(null);
    setSidebarOpen(false);
  };

  const requestDeleteSession = (sessionId: string): void => {
    const session = sessions.find((item) => item.id === sessionId);
    if (session === undefined) return;
    setPendingSession(session);
  };

  const confirmDeleteSession = (): void => {
    if (pendingSession === null || projectId === undefined || deletingSession) return;
    const sessionId = pendingSession.id;
    setDeletingSession(true);
    void api.chat
      .deleteSession(projectId, sessionId)
      .then(() => {
        setSessions((prev) => prev.filter((s) => s.id !== sessionId));
        if (sessionId === activeSession) newChat();
        setPendingSession(null);
      })
      .finally(() => {
        setDeletingSession(false);
      });
  };

  const openSourceByNumber = (n: number): void => {
    const last = [...turns].reverse().find((t) => t.role === "assistant");
    const source = last?.sources.find((s) => s.n === n);
    if (source !== undefined) setOpenSource({ n, chunkId: source.chunk_id });
  };

  return (
    <div className="flex h-screen flex-col bg-bg">
      <header className="shrink-0 border-b border-border bg-surface">
        <div className="flex items-center gap-3 px-5 py-3">
          <button
            type="button"
            onClick={() => {
              setSidebarOpen(true);
            }}
            aria-label="Open chats"
            className="rounded px-2 py-1 text-text-muted md:hidden"
          >
            ☰
          </button>
          <Link
            to="/dashboard"
            className="rounded-lg px-2 py-1 text-sm text-text-muted transition hover:bg-surface-muted hover:text-text focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none"
          >
            ← Projects
          </Link>
          <span className="truncate font-semibold tracking-tight text-text">
            {project?.name ?? ""}
          </span>
        </div>
      </header>

      {loading ? (
        <div className="flex flex-1 items-center justify-center gap-2.5 text-sm text-text-muted">
          <Spinner />
          Loading project…
        </div>
      ) : error !== null ? (
        <div className="mx-auto w-full max-w-3xl px-5 py-8">
          <Alert>{error}</Alert>
          <Link to="/dashboard" className="mt-4 inline-block text-sm text-brand underline">
            Back to projects
          </Link>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1">
          <SessionSidebar
            sessions={sessions}
            activeId={activeSession}
            open={sidebarOpen}
            onSelect={selectSession}
            onNew={newChat}
            onDelete={requestDeleteSession}
            onClose={() => {
              setSidebarOpen(false);
            }}
          />

          <div className="flex min-w-0 flex-1 flex-col">
            {documents.length > 0 ? (
              <div className="shrink-0 border-b border-border px-4 py-2">
                <button
                  type="button"
                  onClick={() => {
                    setDocsOpen((open) => !open);
                  }}
                  aria-expanded={docsOpen}
                  className="text-xs font-semibold tracking-wide text-text-muted uppercase transition hover:text-text focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none"
                >
                  {docsOpen ? "▾" : "▸"} Documents ({documents.length})
                </button>
                {docsOpen ? <DocumentList documents={documents} /> : null}
              </div>
            ) : null}

            <MessageList tick={tick}>
              {turns.length === 0 ? (
                <EmptyState
                  onPick={(text) => {
                    setDraft(text);
                  }}
                />
              ) : null}

              {turns.map((turn, index) =>
                turn.role === "user" ? (
                  <div key={turn.id} className="flex justify-end">
                    <p className="max-w-[85%] rounded-2xl rounded-tr-sm bg-brand px-4 py-2.5 text-sm whitespace-pre-wrap text-on-brand">
                      {turn.content}
                    </p>
                  </div>
                ) : (
                  <div key={turn.id} className="flex justify-start">
                    <AssistantMessage
                      content={turn.content}
                      sources={turn.sources}
                      status={turn.status}
                      streaming={streaming && index === turns.length - 1}
                      onOpenSource={openSourceByNumber}
                    />
                  </div>
                ),
              )}

              <div aria-live="polite" className="min-h-5">
                {stage !== null ? <StageIndicator stage={stage} /> : null}
              </div>

              {chatError !== null ? <Alert>{chatError}</Alert> : null}
            </MessageList>

            <Composer
              disabled={!ready}
              disabledReason={
                documents.length === 0
                  ? "Upload a PDF to this project before asking questions."
                  : "Your documents are still being processed."
              }
              streaming={streaming}
              maxChars={MAX_QUESTION_CHARS}
              value={draft}
              onChange={setDraft}
              onSend={send}
              onStop={() => {
                socketRef.current?.cancel(requestRef.current);
              }}
            />
          </div>

          {projectId !== undefined ? (
            <SourceDrawer
              key={openSource?.chunkId ?? "none"}
              projectId={projectId}
              chunkId={openSource?.chunkId ?? null}
              label={String(openSource?.n ?? "")}
              onClose={() => {
                setOpenSource(null);
              }}
            />
          ) : null}
        </div>
      )}

      <ConfirmDialog
        open={pendingSession !== null}
        title={pendingSession !== null ? `Delete "${pendingSession.title}"?` : "Delete this chat?"}
        description="This removes the chat and its messages. This cannot be undone."
        confirmLabel="Delete"
        loading={deletingSession}
        onCancel={() => {
          if (!deletingSession) setPendingSession(null);
        }}
        onConfirm={confirmDeleteSession}
      />
    </div>
  );
}
