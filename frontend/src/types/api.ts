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

// -- Chat --------------------------------------------------------------------

/** One cited source. Identical shape in the socket frame, the DB and REST. */
export interface Source {
  n: number;
  chunk_id: string;
  document_id: string;
  filename: string;
  page_numbers: number[];
  snippet: string;
  has_table: boolean;
  has_image: boolean;
  score: number | null;
  cited: boolean;
}

export type MessageStatus = "complete" | "partial" | "error";

export interface ChatSession {
  id: string;
  title: string;
  updated_at: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources: Source[];
  status: MessageStatus;
  created_at: string;
}

export interface ChunkDetail {
  chunk_id: string;
  filename: string;
  page_numbers: number[];
  content: string;
  tables_html: string[];
  /**
   * Vision transcriptions of this chunk's tables. Preferred over
   * `tables_html`, which is the parser's guess and often arrives as a header
   * with no rows. Optional so a chunk stored before transcription existed
   * still parses.
   */
  tables_markdown?: string[];
}

export type ChatStage = "condensing" | "searching" | "reranking" | "generating";

/** Frames the server sends. Discriminated on `type`. */
export type ServerFrame =
  | { type: "ready" }
  | { type: "session"; request_id?: string; session_id: string; title: string }
  | { type: "status"; request_id?: string; stage: ChatStage }
  | { type: "sources"; request_id?: string; sources: Source[] }
  | { type: "token"; request_id?: string; delta: string }
  | {
      type: "done";
      request_id?: string;
      message_id?: string;
      status: "complete" | "partial";
      cited: number[];
    }
  | { type: "error"; request_id?: string; code: string; message: string };

/** Frames the client sends. */
export type ClientFrame =
  | { type: "auth"; token: string }
  | { type: "ask"; request_id: string; session_id: string | null; content: string }
  | { type: "cancel"; request_id: string };
