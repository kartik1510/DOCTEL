/**
 * Cross-cutting TS types — Sprint 0.
 *
 * Sprint 1+ types will be auto-generated from OpenAPI via the SDK generator
 * (MTS §7.3). For now, hand-write the small set we need.
 */

/** RFC 7807 Problem Details. */
export interface Problem {
  type: string;
  title: string;
  status: number;
  detail?: string;
  instance?: string;
  code: string;
  trace_id?: string;
  retryable?: boolean;
  retry_after_seconds?: number;
  errors?: Array<{ field: string; code: string; message: string }>;
}

/** Pagination response (Phase 7 §2.17). */
export interface CursorPage<T> {
  items: T[];
  next_cursor: string | null;
}

/** Minimal Organization (Phase 7 §7.2 components). */
export interface Organization {
  id: string;
  name: string;
  slug: string;
  plan: "free" | "pro" | "team" | "business" | "enterprise";
  region: string;
  status: "active" | "suspended" | "deleted";
  created_at: string;
}

/** Document status enum. */
export type DocumentStatus =
  | "pending_upload"
  | "queued"
  | "parsing"
  | "ocr"
  | "chunking"
  | "embedding"
  | "indexing"
  | "ready"
  | "failed"
  | "quarantined";

/** Minimal Document type. */
export interface Document {
  id: string;
  workspace_id: string | null;
  folder_id: string | null;
  source_type: "local" | "github" | "drive" | "jira" | "slack" | "confluence";
  title: string | null;
  mime_type: string | null;
  size_bytes: number | null;
  status: DocumentStatus;
  current_version_id: string | null;
  last_indexed_at: string | null;
  error_reason: string | null;
  created_at: string;
  updated_at: string;
}

/** Search result chunk (Phase 7 §4.8). */
export interface SearchResult {
  query_hash: string;
  results: Array<{
    chunk_id: string;
    document_id: string;
    title: string;
    snippet: string;
    score: number;
    retrieval_score: number;
    rerank_score: number | null;
    page?: number | null;
    start_line?: number | null;
    end_line?: number | null;
    source_url: string;
  }>;
  latency_ms: number;
}

/** Minimal Conversation. */
export interface Conversation {
  id: string;
  user_id: string;
  workspace_id: string | null;
  title: string | null;
  visibility: "private" | "workspace";
  message_count: number;
  created_at: string;
  updated_at: string;
}

/** Message role. */
export type MessageRole = "user" | "assistant" | "system" | "tool_call" | "tool_result";

/** Minimal Message. */
export interface Message {
  id: string;
  conversation_id: string;
  role: MessageRole;
  content: unknown;
  model: string | null;
  token_in: number | null;
  token_out: number | null;
  cost_cents: number | null;
  confidence: number | null;
  faithfulness_score: number | null;
  status: "pending" | "streaming" | "completed" | "failed";
  created_at: string;
}