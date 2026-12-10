import type { ComponentPropsWithoutRef } from "react";
import { Spinner } from "./Spinner";

type Variant = "primary" | "secondary" | "ghost" | "danger";

export interface ButtonProps extends ComponentPropsWithoutRef<"button"> {
  variant?: Variant;
  loading?: boolean;
  fullWidth?: boolean;
}

const BASE =
  "inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold " +
  "transition duration-200 disabled:cursor-not-allowed disabled:opacity-60";

const VARIANTS: Record<Variant, string> = {
  primary:
    "bg-linear-to-r from-brand to-brand-strong text-on-brand shadow-sm " +
    "hover:brightness-110 active:brightness-95 disabled:hover:brightness-100",
  secondary: "border border-border bg-surface text-text hover:bg-surface-muted",
  ghost: "text-text-muted hover:bg-surface-muted hover:text-text",
  danger:
    "bg-danger-fill text-on-danger shadow-sm " +
    "hover:brightness-110 active:brightness-95 disabled:hover:brightness-100",
};

export function Button({
  variant = "primary",
  loading = false,
  fullWidth = false,
  className = "",
  disabled,
  children,
  ...rest
}: ButtonProps) {
  return (
    <button
      type="button"
      {...rest}
      disabled={disabled === true || loading}
      aria-busy={loading}
      className={[BASE, VARIANTS[variant], fullWidth ? "w-full" : "", className]
        .filter(Boolean)
        .join(" ")}
    >
      {loading ? <Spinner className="size-4" /> : null}
      {children}
    </button>
  );
}
