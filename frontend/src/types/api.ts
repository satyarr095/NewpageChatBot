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
