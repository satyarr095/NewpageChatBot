import type { ReactNode } from "react";

type Tone = "error" | "success" | "info";

export interface AlertProps {
  tone?: Tone;
  children: ReactNode;
  className?: string;
}

const TONES: Record<Tone, string> = {
  error: "border-danger/40 bg-danger-soft text-danger",
  success: "border-success/40 bg-success-soft text-success",
  info: "border-border bg-surface-muted text-text-muted",
};

export function Alert({ tone = "error", children, className = "" }: AlertProps) {
  return (
    <div
      // Errors interrupt; confirmations are polite.
      role={tone === "error" ? "alert" : "status"}
      className={["animate-fade-in rounded-xl border px-3.5 py-2.5 text-sm", TONES[tone], className]
        .filter(Boolean)
        .join(" ")}
    >
      {children}
    </div>
  );
}
