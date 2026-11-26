export interface Source {
  source_id: string;
  subscription_id: string;
  platform: string;
  name: string;
  alias: string | null;
  group_name: string;
  enabled: boolean;
  canonical_url: string;
  unread_count: number;
  last_error: string | null;
  last_synced_at: string | null;
}

export interface Evidence {
  id: string;
  evidence_key: string;
  transcript_segment_id: string | null;
  paragraph_index: number | null;
  start_ms: number | null;
  end_ms: number | null;
  quote: string;
  source_url: string;
}

export type ViewpointType = "interpretation" | "prediction";

export interface Viewpoint {
  id: string;
  analysis_id: string;
  content_id: string;
  type: ViewpointType;
  topic_key: string;
  topic_label: string;
  statement: string;
  rationale: string | null;
  subject: string[];
  direction: string | null;
  time_range_start: string | null;
  time_range_end: string | null;
  conditions: string[];
  uncertainty: string | null;
  position: number;
  edited_by_user: boolean;
  updated_at: string;
  evidence: Evidence[];
}

export interface Content {
  id: string;
  source_id: string;
  source_name: string;
  platform: string;
  title: string;
  content_type: "video" | "article" | string;
  published_at: string | null;
  published_at_estimated: boolean;
  canonical_url: string;
  availability: string;
  availability_reason: string | null;
  summary: string | null;
  viewpoints: Viewpoint[];
  unread: boolean;
  added_at: string;
  read_at: string | null;
}

export interface ContentPage {
  items: Content[];
  next_cursor: string | null;
}

export interface TranscriptSegment {
  id: string;
  index: number;
  start_ms: number;
  end_ms: number;
  text: string;
}

export interface ContentDetail extends Content {
  body_text: string | null;
  paragraphs: string[];
  language: string | null;
  duration_ms: number | null;
  transcript: {
    id: string;
    text: string;
    provider: string;
    model: string;
    language: string | null;
    segments: TranscriptSegment[];
  } | null;
  analysis: {
    id: string;
    summary: string;
    provider: string;
    model: string;
    prompt_version: string;
    schema_version: string;
    input_hash: string;
    updated_at: string;
  } | null;
}

export interface ContentFilters {
  sourceId?: string;
  q?: string;
  unreadOnly?: boolean;
  contentType?: string;
  cursor?: string;
  limit?: number;
}

export interface Brief {
  id: string | null;
  brief_date: string;
  status: "missing" | "ready" | "stale";
  summary: string;
  highlights: Array<{ text: string; viewpoint_id: string; content_id: string }>;
  content_ids: string[];
  content_count: number;
  interpretation_count: number;
  prediction_count: number;
  is_stale: boolean;
  generated_at: string | null;
}

export type JobStatus = "queued" | "running" | "failed" | "succeeded";

export interface Job {
  id: string;
  kind: string;
  status: JobStatus;
  content_id: string | null;
  subscription_id: string | null;
  payload: Record<string, unknown>;
  attempt: number;
  run_after: string;
  last_error: string | null;
  last_failed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ImportedContent {
  id: string;
  source_id: string;
  title: string;
  canonical_url: string;
  visibility: string;
}

export interface VideoImportedContent extends Omit<ImportedContent, "visibility"> {
  external_id: string;
  availability: string;
}

export interface WechatImportResult {
  url: string;
  content: ImportedContent | null;
  error: string | null;
}

export interface ViewpointComparison {
  current: Viewpoint;
  previous: Viewpoint;
}

export type ViewpointUpdate = Pick<Viewpoint,
  "type" | "topic_label" | "statement" | "rationale" | "subject" | "direction" |
  "time_range_start" | "time_range_end" | "conditions" | "uncertainty"
> & { evidence: Array<{ evidence_id: string; quote: string }> };
