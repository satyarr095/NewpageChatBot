import { scorePassword } from "../../lib/validation";
import type { StrengthScore } from "../../lib/validation";

const BAR_TONES: Record<StrengthScore, string> = {
  0: "bg-border",
  1: "bg-danger",
  2: "bg-warning",
  3: "bg-brand",
  4: "bg-success",
};

const TEXT_TONES: Record<StrengthScore, string> = {
  0: "text-text-muted",
  1: "text-danger",
  2: "text-warning",
  3: "text-brand",
  4: "text-success",
};

export interface PasswordStrengthProps {
  value: string;
  /** Wired into the password field through aria-describedby. */
  id: string;
}

/** Live, advisory feedback while typing a new password. */
export function PasswordStrength({ value, id }: PasswordStrengthProps) {
  const { score, label, suggestion } = scorePassword(value);

  return (
    <div className="-mt-1">
      <div className="flex gap-1.5" aria-hidden="true">
        {[1, 2, 3, 4].map((segment) => (
          <span
            key={segment}
            className={[
              "h-1 flex-1 rounded-full transition-colors duration-300",
              segment <= score ? BAR_TONES[score] : "bg-border",
            ].join(" ")}
          />
        ))}
      </div>
      {/* Polite so it does not fight the typing itself. */}
      <p id={id} aria-live="polite" className="min-h-5 pt-1.5 text-xs">
        {value === "" ? (
          <span className="text-text-muted">At least 12 characters.</span>
        ) : (
          <>
            <span className={`font-medium ${TEXT_TONES[score]}`}>{label}</span>
            {suggestion !== null ? <span className="text-text-muted"> — {suggestion}</span> : null}
          </>
        )}
      </p>
    </div>
  );
}
