import { useState } from "react";
import type { Source } from "../../types/api";

export interface SourcesPanelProps {
  sources: Source[];
  onOpen: (n: number) => void;
}

function pageLabel(pages: number[]): string {
  if (pages.length === 0) return "";
  const ordered = [...new Set(pages)].sort((a, b) => a - b);
  const first = ordered[0];
  const last = ordered[ordered.length - 1];
  return ordered.length === 1 ? `p. ${String(first)}` : `p. ${String(first)}–${String(last)}`;
}

function SourceCard({ source, onOpen }: { source: Source; onOpen: (n: number) => void }) {
  const pages = pageLabel(source.page_numbers);
  return (
    <button
      type="button"
      onClick={() => {
        onOpen(source.n);
      }}
      className="w-full rounded-lg border border-border bg-bg p-2.5 text-left transition hover:border-brand/40 focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none"
    >
      <span className="flex items-center justify-between gap-2">
        <span className="truncate text-xs font-medium text-text">
          [{source.n}] {source.filename}
        </span>
        <span className="flex shrink-0 items-center gap-1">
          {source.has_table ? (
            <span className="rounded border border-border px-1 text-[0.65rem] text-text-muted">
              Table
            </span>
          ) : null}
          {source.has_image ? (
            <span className="rounded border border-border px-1 text-[0.65rem] text-text-muted">
              Image
            </span>
          ) : null}
          {pages ? <span className="text-[0.65rem] text-text-muted">{pages}</span> : null}
        </span>
      </span>
      <span className="mt-1 line-clamp-2 block text-xs text-text-muted">{source.snippet}</span>
    </button>
  );
}

export function SourcesPanel({ sources, onOpen }: SourcesPanelProps) {
  const [showRest, setShowRest] = useState(false);
  if (sources.length === 0) return null;

  // Cited first: those are the ones the answer actually leaned on. The rest
  // are kept, collapsed, because "what else did it look at?" is a fair
  // question when an answer looks wrong.
  const cited = sources.filter((s) => s.cited);
  const rest = sources.filter((s) => !s.cited);

  return (
    <div className="mt-2 space-y-2">
      {cited.length > 0 ? (
        <div className="space-y-1.5">
          <p className="text-[0.65rem] font-semibold tracking-wide text-text-muted uppercase">
            Cited
          </p>
          {cited.map((source) => (
            <SourceCard key={source.chunk_id} source={source} onOpen={onOpen} />
          ))}
        </div>
      ) : null}

      {rest.length > 0 ? (
        <div className="space-y-1.5">
          <button
            type="button"
            onClick={() => {
              setShowRest((open) => !open);
            }}
            aria-expanded={showRest}
            className="text-[0.65rem] font-semibold tracking-wide text-text-muted uppercase transition hover:text-text focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none"
          >
            {showRest ? "▾" : "▸"} Also retrieved ({rest.length})
          </button>
          {showRest
            ? rest.map((source) => (
                <SourceCard key={source.chunk_id} source={source} onOpen={onOpen} />
              ))
            : null}
        </div>
      ) : null}
    </div>
  );
}
