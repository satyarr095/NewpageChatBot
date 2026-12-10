import { Fragment, type ReactNode } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Source } from "../../types/api";
import { CitationChip } from "./CitationChip";
import { SourcesPanel } from "./SourcesPanel";

export interface AssistantMessageProps {
  content: string;
  sources: Source[];
  status: "complete" | "partial" | "error";
  streaming?: boolean;
  onOpenSource: (n: number) => void;
}

const CITATION = /\[(\d+)\]/g;

/**
 * Turn `[n]` markers in a text node into chips.
 *
 * Applied per text node rather than to the raw markdown, which is what keeps
 * `[1]` inside a fenced code block as literal text: react-markdown hands code
 * content to the `code` renderer, never here.
 */
function withCitations(text: string, onOpen: (n: number) => void): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let match: RegExpExecArray | null;
  CITATION.lastIndex = 0;

  while ((match = CITATION.exec(text)) !== null) {
    if (match.index > last) out.push(text.slice(last, match.index));
    const n = Number(match[1]);
    out.push(<CitationChip key={`${String(match.index)}-${String(n)}`} n={n} onOpen={onOpen} />);
    last = match.index + match[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function renderChildren(children: ReactNode, onOpen: (n: number) => void): ReactNode {
  if (typeof children === "string") return withCitations(children, onOpen);
  if (Array.isArray(children)) {
    return children.map((child, i) => (
      <Fragment key={i}>
        {typeof child === "string" ? withCitations(child, onOpen) : child}
      </Fragment>
    ));
  }
  return children;
}

export function AssistantMessage({
  content,
  sources,
  status,
  streaming = false,
  onOpenSource,
}: AssistantMessageProps) {
  return (
    <div className="max-w-[85%] rounded-2xl rounded-tl-sm border border-border bg-surface px-4 py-3">
      <div className="prose-chat text-sm leading-relaxed text-text">
        <Markdown
          remarkPlugins={[remarkGfm]}
          components={{
            p: ({ children }) => (
              <p className="mb-2 last:mb-0">{renderChildren(children, onOpenSource)}</p>
            ),
            li: ({ children }) => (
              <li className="ml-4 list-disc">{renderChildren(children, onOpenSource)}</li>
            ),
            strong: ({ children }) => (
              <strong className="font-semibold">{renderChildren(children, onOpenSource)}</strong>
            ),
            table: ({ children }) => (
              <div className="my-2 overflow-x-auto">
                <table className="w-full border-collapse text-xs">{children}</table>
              </div>
            ),
            th: ({ children }) => (
              <th className="border border-border bg-surface-muted px-2 py-1 text-left font-semibold">
                {children}
              </th>
            ),
            td: ({ children }) => <td className="border border-border px-2 py-1">{children}</td>,
            code: ({ children }) => (
              <code className="rounded bg-surface-muted px-1 py-0.5 text-xs">{children}</code>
            ),
            a: ({ children, href }) => (
              <a href={href} className="text-brand underline" rel="noreferrer noopener">
                {children}
              </a>
            ),
          }}
        >
          {content}
        </Markdown>
        {streaming ? (
          <span
            className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-brand align-text-bottom"
            aria-hidden="true"
          />
        ) : null}
      </div>

      {status === "partial" ? (
        <p className="mt-2 inline-block rounded border border-warning/40 px-1.5 py-0.5 text-[0.65rem] text-warning">
          Stopped
        </p>
      ) : null}

      {!streaming ? <SourcesPanel sources={sources} onOpen={onOpenSource} /> : null}

      {!streaming && content ? (
        <div className="mt-2 flex justify-end">
          <button
            type="button"
            onClick={() => void navigator.clipboard.writeText(content)}
            aria-label="Copy answer"
            className="rounded px-2 py-0.5 text-xs text-text-muted transition hover:bg-surface-muted hover:text-text focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none"
          >
            Copy
          </button>
        </div>
      ) : null}
    </div>
  );
}
