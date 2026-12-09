import type { ChatSession } from "../../types/api";

export interface SessionSidebarProps {
  sessions: ChatSession[];
  activeId: string | null;
  open: boolean;
  onSelect: (sessionId: string) => void;
  onNew: () => void;
  onDelete: (sessionId: string) => void;
  onClose: () => void;
}

function relativeTime(iso: string): string {
  const seconds = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${String(Math.floor(seconds / 60))}m ago`;
  if (seconds < 86400) return `${String(Math.floor(seconds / 3600))}h ago`;
  return `${String(Math.floor(seconds / 86400))}d ago`;
}

export function SessionSidebar({
  sessions,
  activeId,
  open,
  onSelect,
  onNew,
  onDelete,
  onClose,
}: SessionSidebarProps) {
  return (
    <nav
      aria-label="Chat sessions"
      className={[
        "flex w-64 shrink-0 flex-col border-r border-border bg-surface",
        // Below md it is a drawer over the conversation rather than a column.
        "max-md:fixed max-md:inset-y-0 max-md:left-0 max-md:z-20 max-md:transition-transform",
        open ? "max-md:translate-x-0" : "max-md:-translate-x-full",
      ].join(" ")}
    >
      <div className="flex items-center gap-2 border-b border-border px-3 py-3">
        <button
          type="button"
          onClick={onNew}
          className="flex-1 rounded-lg border border-border bg-bg px-3 py-2 text-sm font-medium text-text transition hover:border-brand/40 focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none"
        >
          + New chat
        </button>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close sessions"
          className="rounded px-2 text-text-muted md:hidden"
        >
          ✕
        </button>
      </div>

      <ul className="flex-1 space-y-0.5 overflow-y-auto p-2">
        {sessions.map((session) => (
          <li key={session.id} className="group relative">
            <button
              type="button"
              onClick={() => {
                onSelect(session.id);
              }}
              aria-current={session.id === activeId ? "true" : undefined}
              className={[
                "w-full rounded-lg px-2.5 py-2 pr-7 text-left transition",
                session.id === activeId
                  ? "bg-brand/10 text-text"
                  : "text-text-muted hover:bg-surface-muted hover:text-text",
              ].join(" ")}
            >
              <span className="block truncate text-sm">{session.title}</span>
              <span className="block text-[0.65rem] text-text-muted">
                {relativeTime(session.updated_at)}
              </span>
            </button>
            <button
              type="button"
              onClick={() => {
                if (
                  window.confirm(
                    `Delete "${session.title}"?\n\nThis removes the chat and its messages. This cannot be undone.`,
                  )
                ) {
                  onDelete(session.id);
                }
              }}
              aria-label={`Delete chat: ${session.title}`}
              title="Delete chat"
              // Visible at rest rather than only on hover. Hidden until
              // hover, this read as "there is no way to delete a chat" --
              // and it is unreachable that way on a touch screen.
              className="absolute top-2 right-1 rounded px-1 text-text-muted opacity-60 transition hover:text-danger hover:opacity-100 focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none"
            >
              ✕
            </button>
          </li>
        ))}
        {sessions.length === 0 ? (
          <li className="px-2.5 py-2 text-xs text-text-muted">No chats yet.</li>
        ) : null}
      </ul>
    </nav>
  );
}
