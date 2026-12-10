import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

export interface MessageListProps {
  children: ReactNode;
  /** Changes whenever new content arrives, including each token. */
  tick: number;
}

const AT_BOTTOM_SLOP_PX = 80;

export function MessageList({ children, tick }: MessageListProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [pinned, setPinned] = useState(true);

  useEffect(() => {
    const el = ref.current;
    // Only follow the stream if the user is already at the bottom. Yanking
    // them down while they are reading earlier text is the thing that makes
    // streaming UIs unusable.
    if (el !== null && pinned) el.scrollTop = el.scrollHeight;
  }, [tick, pinned]);

  const handleScroll = (): void => {
    const el = ref.current;
    if (el === null) return;
    setPinned(el.scrollHeight - el.scrollTop - el.clientHeight < AT_BOTTOM_SLOP_PX);
  };

  return (
    <div className="font-chat relative min-h-0 flex-1">
      <div ref={ref} onScroll={handleScroll} className="h-full overflow-y-auto px-4 py-4">
        <div className="mx-auto flex max-w-3xl flex-col gap-4">{children}</div>
      </div>
      {!pinned ? (
        <button
          type="button"
          onClick={() => {
            const el = ref.current;
            if (el !== null) el.scrollTop = el.scrollHeight;
            setPinned(true);
          }}
          className="absolute bottom-3 left-1/2 -translate-x-1/2 rounded-full border border-border bg-surface px-3 py-1 text-xs text-text-muted shadow transition hover:text-text focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none"
        >
          Jump to latest
        </button>
      ) : null}
    </div>
  );
}
