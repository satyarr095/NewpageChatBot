const SUGGESTIONS = [
  "What are the key findings?",
  "Summarise the main numbers.",
  "What does the table on page 1 show?",
];

export function EmptyState({ onPick }: { onPick: (text: string) => void }) {
  return (
    <div className="mx-auto max-w-md py-10 text-center">
      <h2 className="text-base font-semibold text-text">Ask about your documents</h2>
      <p className="mt-1 text-sm text-text-muted">
        Answers cite the pages they came from, so you can check them.
      </p>
      <div className="mt-5 flex flex-wrap justify-center gap-2">
        {SUGGESTIONS.map((text) => (
          <button
            key={text}
            type="button"
            onClick={() => {
              onPick(text);
            }}
            className="rounded-full border border-border bg-surface px-3 py-1.5 text-sm text-text-muted transition hover:border-brand/40 hover:text-text focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none"
          >
            {text}
          </button>
        ))}
      </div>
    </div>
  );
}
