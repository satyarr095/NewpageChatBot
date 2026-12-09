/** Validation rules shared by the login and signup forms. */

/** The backend rejects anything shorter with a 422, so mirror it here. */
export const PASSWORD_MIN_LENGTH = 12;

/**
 * Deliberately permissive. The server is the authority on whether an address
 * is real; the client only catches obvious typos before a round trip.
 */
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

export function validateEmail(value: string): string | null {
  const email = value.trim();
  if (email === "") return "Email is required.";
  if (email.length > 254) return "That email address is too long.";
  if (!EMAIL_PATTERN.test(email)) return "Enter a valid email address.";
  return null;
}

/** Login only needs a non-empty password; the server decides if it is right. */
export function validateCurrentPassword(value: string): string | null {
  if (value === "") return "Password is required.";
  return null;
}

export function validateNewPassword(value: string): string | null {
  if (value === "") return "Password is required.";
  if (value.length < PASSWORD_MIN_LENGTH) {
    return `Use at least ${String(PASSWORD_MIN_LENGTH)} characters.`;
  }
  if (value.length > 128) return "Use 128 characters or fewer.";
  return null;
}

export function validatePasswordConfirmation(
  password: string,
  confirmation: string,
): string | null {
  if (confirmation === "") return "Confirm your password.";
  if (confirmation !== password) return "Passwords do not match.";
  return null;
}

export type StrengthScore = 0 | 1 | 2 | 3 | 4;

export interface PasswordStrength {
  score: StrengthScore;
  label: string;
  /** The single most useful next improvement, or null when there is none. */
  suggestion: string | null;
}

const STRENGTH_LABELS: Record<StrengthScore, string> = {
  0: "Too short",
  1: "Weak",
  2: "Fair",
  3: "Good",
  4: "Strong",
};

/**
 * A rough, local-only strength estimate for feedback while typing. It is a
 * nudge towards better passwords, never a gate — the length rule is.
 */
export function scorePassword(value: string): PasswordStrength {
  if (value === "") {
    return { score: 0, label: "", suggestion: null };
  }

  const hasLower = /[a-z]/.test(value);
  const hasUpper = /[A-Z]/.test(value);
  const hasDigit = /\d/.test(value);
  const hasSymbol = /[^A-Za-z0-9]/.test(value);
  const classes = [hasLower, hasUpper, hasDigit, hasSymbol].filter(Boolean).length;

  let points = 0;
  if (value.length >= PASSWORD_MIN_LENGTH) points += 1;
  if (value.length >= 16) points += 1;
  if (classes >= 2) points += 1;
  if (classes >= 3) points += 1;

  let score: StrengthScore = 0;
  if (value.length >= PASSWORD_MIN_LENGTH) {
    score = Math.min(4, Math.max(1, points)) as StrengthScore;
  }

  let suggestion: string | null = null;
  if (value.length < PASSWORD_MIN_LENGTH) {
    const missing = PASSWORD_MIN_LENGTH - value.length;
    suggestion = `${String(missing)} more character${missing === 1 ? "" : "s"} to go.`;
  } else if (value.length < 16) {
    suggestion = "Longer is stronger — try a short phrase.";
  } else if (classes < 3) {
    suggestion = "Mix in numbers or symbols.";
  }

  return { score, label: STRENGTH_LABELS[score], suggestion };
}

/** Mirrors the server's `projects.name` column and schema validator. */
export const PROJECT_NAME_MAX_LENGTH = 120;
export const PROJECT_DESCRIPTION_MAX_LENGTH = 2000;

/**
 * Trims before measuring, exactly as the server does — otherwise a name of
 * spaces passes here and comes back as a 422, which reads as a bug to the user.
 */
export function validateProjectName(value: string): string | null {
  const name = value.trim();
  if (name === "") return "Enter a project name.";
  if (name.length > PROJECT_NAME_MAX_LENGTH) {
    return `Use ${String(PROJECT_NAME_MAX_LENGTH)} characters or fewer.`;
  }
  return null;
}

export function validateProjectDescription(value: string): string | null {
  if (value.trim().length > PROJECT_DESCRIPTION_MAX_LENGTH) {
    return `Use ${String(PROJECT_DESCRIPTION_MAX_LENGTH)} characters or fewer.`;
  }
  return null;
}

/** Mirrors INGEST_MAX_FILES / INGEST_MAX_TOTAL_MB on the server. */
export const PDF_MAX_FILES = 5;
export const PDF_MAX_TOTAL_MB = 20;

/**
 * Catches the three rejections the server would return, before spending an
 * upload on them. The server re-checks all of it -- including the magic bytes,
 * which a browser cannot see -- so this is courtesy, not enforcement.
 */
export function validatePdfFiles(files: File[]): string | null {
  if (files.length === 0) return "Select at least one PDF.";
  if (files.length > PDF_MAX_FILES) {
    return `Select at most ${String(PDF_MAX_FILES)} PDFs.`;
  }
  const notPdf = files.find(
    (file) => file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf"),
  );
  if (notPdf !== undefined) return `${notPdf.name} is not a PDF.`;

  const totalBytes = files.reduce((sum, file) => sum + file.size, 0);
  if (totalBytes > PDF_MAX_TOTAL_MB * 1024 * 1024) {
    return `Keep the combined size under ${String(PDF_MAX_TOTAL_MB)} MB.`;
  }
  return null;
}

/** Human-readable file size for the picker list. */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${String(bytes)} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
