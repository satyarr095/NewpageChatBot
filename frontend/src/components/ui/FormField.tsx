import { useId, useState } from "react";
import type { ComponentPropsWithRef, FocusEvent, ReactNode } from "react";
import { Input } from "./Input";

export interface FormFieldProps extends Omit<
  ComponentPropsWithRef<"input">,
  "id" | "className" | "placeholder" | "value"
> {
  id: string;
  label: string;
  value: string;
  error?: string | null;
  hint?: ReactNode;
  /** Rendered inside the field on the right — e.g. a visibility toggle. */
  trailing?: ReactNode;
}

/**
 * Label + input + message, with the aria wiring that makes the message
 * reachable from the input.
 *
 * The floating label is driven from React state rather than CSS `:placeholder-
 * shown` tricks, so its behaviour does not depend on Tailwind variant
 * ordering and stays correct when the browser autofills the field.
 *
 * The message row has a reserved minimum height: validation errors appear and
 * disappear without the form jumping.
 */
export function FormField({
  id,
  label,
  value,
  error = null,
  hint,
  trailing,
  onFocus,
  onBlur,
  "aria-describedby": describedByProp,
  ...rest
}: FormFieldProps) {
  const [focused, setFocused] = useState(false);
  const generatedId = useId();
  const messageId = `${id}-${generatedId}-message`;
  const floated = focused || value !== "";
  const invalid = error !== null && error !== "";
  const hasMessage = invalid || (hint !== undefined && hint !== null);

  // Merge rather than replace: a caller may already point the input at extra
  // description (the password-strength readout, for instance).
  const describedBy = [describedByProp, hasMessage ? messageId : null]
    .filter((value): value is string => typeof value === "string" && value !== "")
    .join(" ");

  const handleFocus = (event: FocusEvent<HTMLInputElement>): void => {
    setFocused(true);
    onFocus?.(event);
  };

  const handleBlur = (event: FocusEvent<HTMLInputElement>): void => {
    setFocused(false);
    onBlur?.(event);
  };

  return (
    <div>
      <div className="relative">
        <Input
          {...rest}
          id={id}
          value={value}
          placeholder=" "
          invalid={invalid}
          aria-invalid={invalid}
          {...(describedBy !== "" ? { "aria-describedby": describedBy } : {})}
          className={trailing !== undefined ? "pr-12" : ""}
          onFocus={handleFocus}
          onBlur={handleBlur}
        />
        <label
          htmlFor={id}
          className={[
            "pointer-events-none absolute left-3.5 origin-left transition-all duration-200 ease-out",
            floated ? "top-2 text-xs" : "top-1/2 -translate-y-1/2 text-sm",
            invalid ? "text-danger" : focused ? "text-brand" : "text-text-muted",
          ].join(" ")}
        >
          {label}
        </label>
        {trailing !== undefined ? (
          <span className="absolute top-1/2 right-2 -translate-y-1/2">{trailing}</span>
        ) : null}
      </div>

      <div className="min-h-5 pt-1">
        {invalid ? (
          <p id={messageId} className="text-xs text-danger">
            {error}
          </p>
        ) : hint !== undefined && hint !== null ? (
          <p id={messageId} className="text-xs text-text-muted">
            {hint}
          </p>
        ) : null}
      </div>
    </div>
  );
}
