import type { ComponentPropsWithRef } from "react";

export interface InputProps extends ComponentPropsWithRef<"input"> {
  invalid?: boolean;
}

/**
 * The tall top padding leaves room for the floating label that `FormField`
 * positions over it.
 */
export function Input({ invalid = false, className = "", ...rest }: InputProps) {
  return (
    <input
      {...rest}
      className={[
        "w-full rounded-xl border bg-surface px-3.5 pt-6 pb-2 text-sm text-text",
        "transition-colors duration-200 placeholder:text-transparent",
        invalid ? "border-danger" : "border-border hover:border-border-strong",
        className,
      ]
        .filter(Boolean)
        .join(" ")}
    />
  );
}
