import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Alert } from "../components/ui/Alert";
import { Spinner } from "../components/ui/Spinner";
import { api } from "../lib/apiClient";
import { toFormError } from "../lib/formErrors";
import { formatBytes } from "../lib/validation";
import type { DocumentResponse, DocumentStatus, ProjectResponse } from "../types/api";

/** How often to re-check while anything is still being parsed. */
const POLL_INTERVAL_MS = 3000;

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
    <section className="mb-6 rounded-xl border border-border bg-surface p-4">
      <h2 className="text-xs font-semibold tracking-wide text-text-muted uppercase">
        Documents ({documents.length})
      </h2>
      <ul className="mt-3 space-y-2">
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

/**
 * A placeholder conversation, hardcoded.
 *
 * Phase 2 establishes the route and the layout only. Nothing here talks to a
 * backend, there is no message state and the composer is inert — see the
 * notice rendered below, which keeps that obvious to anyone clicking around.
 */
const SAMPLE_MESSAGES: { from: "user" | "bot"; text: string }[] = [
  { from: "user", text: "What does this project contain?" },
  {
    from: "bot",
    text: "Nothing yet — this is a sample conversation. Once retrieval is wired up, answers here will cite the documents you upload to this project.",
  },
  { from: "user", text: "When can I upload documents?" },
  { from: "bot", text: "Your PDFs are parsed and indexed already — retrieval is what comes next." },
];

export function ChatPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const [project, setProject] = useState<ProjectResponse | null>(null);
  const [documents, setDocuments] = useState<DocumentResponse[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (projectId === undefined) return;
    // Fetched rather than passed through router state: state does not survive
    // a reload or a pasted link, and this way a project belonging to someone
    // else correctly 404s instead of rendering with a name from nowhere.
    // Initial state is already loading/no-error, and the abort below discards
    // a response for a project the user has navigated away from, so there is
    // nothing to reset synchronously here.
    const controller = new AbortController();

    api.projects
      .get(projectId, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setProject(result);
        setLoading(false);
      })
      .catch((unknownError: unknown) => {
        if (controller.signal.aborted) return;
        setError(toFormError(unknownError).message ?? "Project not found.");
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

    // A self-rescheduling timeout rather than setInterval: with an interval a
    // slow response would let requests pile up on top of each other.
    const tick = async (): Promise<void> => {
      try {
        const rows = await api.documents.list(projectId, controller.signal);
        if (stopped) return;
        setDocuments(rows);
        // Stop as soon as nothing is in flight; a new upload remounts this.
        const working = rows.some((row) => row.status === "pending" || row.status === "processing");
        if (working) timer = setTimeout(() => void tick(), POLL_INTERVAL_MS);
      } catch {
        // A failed poll is not worth surfacing: the next upload or visit
        // retries, and the page's main content is unaffected.
      }
    };

    void tick();

    return () => {
      stopped = true;
      if (timer !== undefined) clearTimeout(timer);
      controller.abort();
    };
  }, [projectId]);

  return (
    <div className="flex min-h-screen flex-col bg-bg">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex max-w-3xl items-center gap-3 px-5 py-4 sm:px-8">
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

      <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col px-5 py-8 sm:px-8">
        {loading ? (
          <div className="flex items-center gap-2.5 text-sm text-text-muted">
            <Spinner />
            Loading project…
          </div>
        ) : null}

        {error !== null ? (
          <div>
            <Alert>{error}</Alert>
            <Link
              to="/dashboard"
              className="mt-4 inline-block text-sm font-semibold text-brand hover:underline"
            >
              Back to your projects
            </Link>
          </div>
        ) : null}

        {!loading && error === null ? (
          <>
            <DocumentList documents={documents} />

            <Alert tone="info">
              Sample conversation — chat is not connected yet. Replies below are placeholders.
            </Alert>

            <ul className="mt-6 flex-1 space-y-4">
              {SAMPLE_MESSAGES.map((message, index) => (
                <li
                  key={index}
                  className={message.from === "user" ? "flex justify-end" : "flex justify-start"}
                >
                  <div
                    className={[
                      "max-w-[85%] rounded-2xl px-4 py-2.5 text-sm",
                      message.from === "user"
                        ? "bg-linear-to-r from-brand to-brand-strong text-on-brand"
                        : "border border-border bg-surface text-text",
                    ].join(" ")}
                  >
                    {message.text}
                  </div>
                </li>
              ))}
            </ul>

            <form
              className="mt-6 flex items-center gap-2"
              onSubmit={(event) => {
                event.preventDefault();
              }}
            >
              <input
                disabled
                aria-label="Message"
                placeholder="Chat arrives in the next phase"
                className="w-full cursor-not-allowed rounded-xl border border-border bg-surface-muted px-3.5 py-2.5 text-sm text-text-muted"
              />
            </form>
          </>
        ) : null}
      </main>
    </div>
  );
}
