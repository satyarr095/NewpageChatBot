import { useEffect, useId, useRef } from "react";
import type { MouseEvent, ReactNode, SyntheticEvent } from "react";

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  children: ReactNode;
  /**
   * False while a request is in flight, so a half-submitted form cannot be
   * dismissed out from under the user.
   */
  dismissible?: boolean;
}

/**
 * A modal built on the native `<dialog>` element.
 *
 * `showModal()` gives focus trapping, Escape-to-close, the top layer and an
 * inert background from the platform. Hand-rolling those is where modals
 * usually fail accessibility — a focus trap that misses Shift+Tab, or
 * background content that stays reachable by screen readers — so this is both
 * less code and more correct than a div-based overlay.
 *
 * Focus restoration on close is also the platform's: `<dialog>` returns focus
 * to whatever was focused when it opened.
 */
export function Modal({
  open,
  onClose,
  title,
  description,
  children,
  dismissible = true,
}: ModalProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descriptionId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (dialog === null) return;
    // Guarded both ways: calling showModal() on an open dialog throws.
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  // Escape fires `cancel` and would close the dialog natively, leaving React
  // state saying it is open. Prevent the default and route through onClose so
  // the two cannot drift apart.
  const handleCancel = (event: SyntheticEvent<HTMLDialogElement>): void => {
    event.preventDefault();
    if (dismissible) onClose();
  };

  // A click on the backdrop targets the dialog element itself; a click on the
  // panel targets a descendant. That distinction is what makes this safe.
  const handleClick = (event: MouseEvent<HTMLDialogElement>): void => {
    if (event.target === ref.current && dismissible) onClose();
  };

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      {...(description !== undefined ? { "aria-describedby": descriptionId } : {})}
      onCancel={handleCancel}
      onClick={handleClick}
      className={[
        "m-auto w-[min(32rem,calc(100vw-2rem))] rounded-2xl border border-border",
        "bg-surface p-0 text-text shadow-xl",
        "backdrop:bg-black/50 backdrop:backdrop-blur-sm",
        "open:animate-fade-up",
      ].join(" ")}
    >
      <div className="p-6">
        <h2 id={titleId} className="text-lg font-semibold tracking-tight">
          {title}
        </h2>
        {description !== undefined ? (
          <p id={descriptionId} className="mt-1 text-sm text-text-muted">
            {description}
          </p>
        ) : null}
        <div className="mt-5">{children}</div>
      </div>
    </dialog>
  );
}
