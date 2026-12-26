/**
 * Shared TS types — Sprint 0 stub.
 * Sprint 1+ mirrors Pydantic models in `packages/shared_types/python/`.
 */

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

export type DocumentSourceType = "local" | "github" | "drive" | "jira" | "slack" | "confluence";

export type MessageRole = "user" | "assistant" | "system" | "tool_call" | "tool_result";

export type ConversationVisibility = "private" | "workspace";

export type OrgPlan = "free" | "pro" | "team" | "business" | "enterprise";

export type OrgStatus = "active" | "suspended" | "deleted";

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