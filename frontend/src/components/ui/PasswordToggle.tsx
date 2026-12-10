export interface PasswordToggleProps {
  visible: boolean;
  onToggle: () => void;
  /** Which password this controls, for the accessible name. */
  describes?: string;
  controls: string;
}

/** Eye / eye-off button that reveals a password field. */
export function PasswordToggle({
  visible,
  onToggle,
  describes = "password",
  controls,
}: PasswordToggleProps) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-pressed={visible}
      aria-controls={controls}
      aria-label={`${visible ? "Hide" : "Show"} ${describes}`}
      title={`${visible ? "Hide" : "Show"} ${describes}`}
      className="rounded-lg p-2 text-text-muted transition-colors hover:bg-surface-muted hover:text-text"
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="size-5"
        aria-hidden="true"
      >
        {visible ? (
          <>
            <path d="M3 3l18 18" />
            <path d="M10.6 5.2A9.9 9.9 0 0112 5c5 0 9 4.5 9 7 0 .9-.5 2-1.4 3.1" />
            <path d="M6.3 7.3C3.9 8.8 3 10.9 3 12c0 2.5 4 7 9 7 1.6 0 3-.4 4.2-1" />
            <path d="M9.9 9.9a3 3 0 004.2 4.2" />
          </>
        ) : (
          <>
            <path d="M3 12c0-2.5 4-7 9-7s9 4.5 9 7-4 7-9 7-9-4.5-9-7z" />
            <circle cx="12" cy="12" r="3" />
          </>
        )}
      </svg>
    </button>
  );
}
