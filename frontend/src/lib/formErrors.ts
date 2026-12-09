import { ApiError, NetworkError } from "./apiClient";

export interface FormErrorState {
  /** Form-level message for the alert region. */
  message: string | null;
  /** Field name → message, for inline display on the matching input. */
  fields: Record<string, string>;
}

const EMPTY: FormErrorState = { message: null, fields: {} };

/**
 * Turns anything thrown by the API client into something renderable.
 *
 * Branching is on `code`/`status`, never on the message text, and a plain
 * string `detail` is handled upstream in `apiClient` so nothing can ever
 * reach the DOM as "[object Object]".
 */
export function toFormError(error: unknown): FormErrorState {
  if (error instanceof NetworkError) {
    return { message: error.message, fields: {} };
  }

  if (error instanceof ApiError) {
    const fields: Record<string, string> = {};
    for (const fieldError of error.fieldErrors) {
      // Keep the first message per field: it is the most specific one.
      fields[fieldError.field] ??= fieldError.message;
    }

    // A validation error that maps entirely onto fields needs no banner.
    const onlyFieldProblems =
      error.status === 422 && Object.keys(fields).length > 0 && error.fieldErrors.length > 0;

    return {
      message: onlyFieldProblems ? null : error.message,
      fields,
    };
  }

  if (error instanceof Error && error.name === "AbortError") {
    return EMPTY;
  }

  return { message: "Something went wrong. Please try again.", fields: {} };
}
