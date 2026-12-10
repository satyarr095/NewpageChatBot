import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { Button } from "../ui/Button";

export interface ComposerProps {
  disabled: boolean;
  disabledReason?: string;
  streaming: boolean;
  maxChars: number;
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
}

export function Composer({
  disabled,
  disabledReason,
  streaming,
  maxChars,
  value,
  onChange,
  onSend,
  onStop,
}: ComposerProps) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const [rows, setRows] = useState(1);

  useEffect(() => {
    const el = ref.current;
    if (el === null) return;
    el.style.height = "auto";
    el.style.height = `${String(Math.min(el.scrollHeight, 160))}px`;
    setRows(value.includes("\n") ? 2 : 1);
  }, [value]);

  const handleKey = (event: KeyboardEvent<HTMLTextAreaElement>): void => {
    // Enter sends; Shift+Enter is a newline. Checking isComposing matters for
    // IME input, where Enter commits a candidate rather than finishing a line.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (!disabled && !streaming) onSend();
    }
  };

  const nearLimit = value.length > maxChars * 0.9;

  return (
    <div className="font-chat border-t border-border bg-bg px-4 py-3">
      {disabled && disabledReason !== undefined ? (
        <p className="mb-2 text-xs text-text-muted">{disabledReason}</p>
      ) : null}
      <div className="flex items-end gap-2">
        <textarea
          ref={ref}
          rows={rows}
          value={value}
          disabled={disabled}
          maxLength={maxChars}
          aria-label="Message"
          placeholder={disabled ? "Upload a document to start asking" : "Ask about your documents…"}
          onChange={(event) => {
            onChange(event.target.value);
          }}
          onKeyDown={handleKey}
          className="max-h-40 flex-1 resize-none rounded-xl border border-border bg-surface px-3.5 py-2.5 text-sm text-text outline-none transition placeholder:text-text-muted focus:border-brand focus:ring-2 focus:ring-brand/30 disabled:opacity-60"
        />
        {streaming ? (
          <Button type="button" variant="secondary" onClick={onStop}>
            Stop
          </Button>
        ) : (
          <Button type="button" onClick={onSend} disabled={disabled || value.trim() === ""}>
            Send
          </Button>
        )}
      </div>
      {nearLimit ? (
        <p className="mt-1 text-right text-xs text-text-muted">
          {value.length} / {maxChars}
        </p>
      ) : null}
    </div>
  );
}
