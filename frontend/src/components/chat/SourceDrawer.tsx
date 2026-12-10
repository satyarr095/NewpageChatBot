import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import DOMPurify from "dompurify";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api } from "../../lib/apiClient";
import type { ChunkDetail } from "../../types/api";
import { Spinner } from "../ui/Spinner";

export interface SourceDrawerProps {
  projectId: string;
  chunkId: string | null;
  label: string;
  onClose: () => void;
}

/**
 * Mounted with `key={chunkId}` by the caller, so opening a different source
 * remounts this with empty state. That is why the fetch effect does not reset
 * `chunk` and `error` itself -- a synchronous setState at the top of an effect
 * is exactly the cascading-render pattern the lint rule flags.
 */

/** Table styling, kept in step with AssistantMessage so a table looks the same
 * wherever it is shown. */
const TABLE_COMPONENTS = {
  table: ({ children }: { children?: ReactNode }) => (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-xs">{children}</table>
    </div>
  ),
  th: ({ children }: { children?: ReactNode }) => (
    <th className="border border-border bg-surface-muted px-2 py-1 text-left font-semibold">
      {children}
    </th>
  ),
  td: ({ children }: { children?: ReactNode }) => (
    <td className="border border-border px-2 py-1">{children}</td>
  ),
};

export function SourceDrawer({ projectId, chunkId, label, onClose }: SourceDrawerProps) {
  const [chunk, setChunk] = useState<ChunkDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (chunkId === null) return;
    const controller = new AbortController();
    api.chat
      .chunk(projectId, chunkId, controller.signal)
      .then(setChunk)
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError("This source could not be loaded.");
      });
    closeRef.current?.focus();
    return () => {
      controller.abort();
    };
  }, [projectId, chunkId]);

  useEffect(() => {
    if (chunkId === null) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [chunkId, onClose]);

  if (chunkId === null) return null;

  // Blank entries are dropped so an empty transcription never hides the
  // parsed fallback.
  const transcriptions = (chunk?.tables_markdown ?? []).filter((t) => t.trim() !== "");

  return (
    <aside
      role="dialog"
      aria-modal="false"
      aria-label={`Source ${label}`}
      className="flex w-full shrink-0 flex-col border-l border-border bg-surface md:w-96"
    >
      <header className="flex items-center justify-between border-b border-border px-4 py-3">
        <h2 className="truncate text-sm font-semibold text-text">
          {chunk?.filename ?? `Source ${label}`}
        </h2>
        <button
          ref={closeRef}
          type="button"
          onClick={onClose}
          aria-label="Close source"
          className="rounded px-2 text-text-muted transition hover:text-text focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none"
        >
          ✕
        </button>
      </header>

      <div className="flex-1 overflow-y-auto px-4 py-3">
        {error !== null ? <p className="text-sm text-danger">{error}</p> : null}
        {chunk === null && error === null ? <Spinner label="Loading source" /> : null}
        {chunk !== null ? (
          <>
            {chunk.page_numbers.length > 0 ? (
              <p className="mb-2 text-xs text-text-muted">
                p. {[...new Set(chunk.page_numbers)].sort((a, b) => a - b).join(", ")}
              </p>
            ) : null}
            <p className="text-sm whitespace-pre-wrap text-text">{chunk.content}</p>
            {transcriptions.length > 0
              ? // Preferred: the model read the table off the page image, so
                // this has the rows the parser lost. Markdown, not HTML, so
                // there is no markup to sanitise.
                transcriptions.map((markdown, i) => (
                  <div key={i} className="mt-3">
                    <p className="mb-1 text-xs text-text-muted">Table {i + 1}</p>
                    <Markdown remarkPlugins={[remarkGfm]} components={TABLE_COMPONENTS}>
                      {markdown}
                    </Markdown>
                  </div>
                ))
              : // Fallback for chunks ingested before transcription existed.
                chunk.tables_html.map((html, i) => (
                  <div
                    key={i}
                    className="mt-3 overflow-x-auto text-xs [&_table]:w-full [&_table]:border-collapse [&_td]:border [&_td]:border-border [&_td]:px-2 [&_td]:py-1 [&_th]:border [&_th]:border-border [&_th]:px-2 [&_th]:py-1"
                    // The HTML comes from a PDF parsed by a third-party library,
                    // so it is untrusted input. DOMPurify is what makes rendering
                    // it safe; without it this is a stored-XSS sink.
                    dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize(html) }}
                  />
                ))}
          </>
        ) : null}
      </div>
    </aside>
  );
}
