export interface CitationChipProps {
  n: number;
  onOpen: (n: number) => void;
}

/** The `[n]` marker, rendered as a button into the source drawer. */
export function CitationChip({ n, onOpen }: CitationChipProps) {
  return (
    <button
      type="button"
      onClick={() => {
        onOpen(n);
      }}
      aria-label={`Open source ${String(n)}`}
      className="mx-0.5 inline-flex min-w-4 translate-y-[-2px] items-center justify-center rounded border border-brand/40 bg-brand/10 px-1 align-baseline text-[0.65rem] font-semibold text-brand transition hover:bg-brand/20 focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none"
    >
      {n}
    </button>
  );
}
