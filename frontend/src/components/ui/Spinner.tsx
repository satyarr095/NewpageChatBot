export interface SpinnerProps {
  className?: string;
  /** Screen-reader text. Omit when an adjacent label already says it. */
  label?: string;
}

export function Spinner({ className = "size-4", label }: SpinnerProps) {
  return (
    <>
      <svg
        className={`animate-spin ${className}`}
        viewBox="0 0 24 24"
        fill="none"
        aria-hidden="true"
      >
        <circle cx="12" cy="12" r="10" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
        <path
          d="M22 12a10 10 0 0 0-10-10"
          stroke="currentColor"
          strokeWidth="3"
          strokeLinecap="round"
        />
      </svg>
      {label !== undefined ? <span className="sr-only">{label}</span> : null}
    </>
  );
}
