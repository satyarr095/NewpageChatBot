import type { ChatStage } from "../../types/api";

const LABEL: Record<ChatStage, string> = {
  condensing: "Understanding question…",
  searching: "Searching documents…",
  reranking: "Ranking sources…",
  generating: "Writing…",
};

export function StageIndicator({ stage }: { stage: ChatStage }) {
  return (
    <p className="flex items-center gap-2 text-sm text-text-muted">
      <span className="size-1.5 animate-pulse rounded-full bg-brand" aria-hidden="true" />
      {LABEL[stage]}
    </p>
  );
}
