/** Shapes returned by the FastAPI auth endpoints under `/api/v1`. */

export interface UserResponse {
  id: string | number;
  email: string;
  is_active: boolean;
  created_at: string;
}

/**
 * `POST /auth/login` and `POST /auth/refresh`.
 *
 * `user` is optional on purpose: some backend revisions embed the user with
 * the tokens, others expect a follow-up `GET /auth/me`. The client handles
 * both so it does not break when that detail changes.
 */
export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user?: UserResponse;
}

/** One field-level problem, mapped onto the matching input where possible. */
export interface FieldError {
  field: string;
  message: string;
  code?: string;
}

/**
 * `GET/POST /projects`. No `user_id`: the server never echoes the owner back,
 * so there is nothing here for client code to start trusting as an owner.
 */
export interface ProjectResponse {
  id: string;
  name: string;
  description: string | null;
  created_at: string;
}

/** Mirrors the `status` CHECK constraint on the documents table. */
export type DocumentStatus = "pending" | "processing" | "done" | "failed";

/** `GET/POST /projects/{id}/documents`. No `storage_path`: server-side detail. */
export interface DocumentResponse {
  id: string;
  filename: string;
  size_bytes: number;
  status: DocumentStatus;
  total_chunks: number;
  error: string | null;
  created_at: string;
}
