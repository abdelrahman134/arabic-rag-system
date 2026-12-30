// Shapes of API responses (mirrors backend/app/api/*.py response models).

export interface Me {
  id: string;
  username: string;
  display_name: string;
  roles: string[];
  permissions: string[];
  ui_language: "ar" | "en" | null;
  must_change_password: boolean;
}

export interface Source {
  n: number;
  kind: string;
  file_name: string;
  version_id: string;
  document_id: string;
  page: number | null;
  slide: number | null;
  sheet: string | null;
  heading_path: string | null;
  excerpt: string;
  cited: boolean;
  chunk_ids?: string[];
  /** Table, speed, gaps and track of a vessel answer. */
  data?: VesselData | null;
}

export interface VesselData {
  table?: { columns: string[]; rows: (string | number | null)[][]; more: number };
  vessel?: string;
  /** Positions in the data (the track may show fewer). */
  of?: number;
  speed?: [string, number][];
  track?: [number, number, string][];
  gaps?: [string, string, number][];
}

export interface QualityRow {
  message_id: string;
  at: string;
  language: string | null;
  route: string | null;
  seconds: number | null;
  why: string;
  question: string | null;
}

export interface LanguageQuality {
  questions: number;
  not_found: number | null;
  errors: number | null;
  disliked: number | null;
  p50_s: number | null;
  p95_s: number | null;
}

export interface QualityReport {
  days: number;
  languages: { ar: LanguageQuality; en: LanguageQuality };
  failed: QualityRow[];
  slowest: QualityRow[];
  scanned_pages: number;
  low_confidence_total: number;
  low_confidence_pages: { file_name: string; document_id: string; page: number | null; score: number | null; needs_review: boolean; uncertain_numbers: string[] }[];
}

export interface ReviewRow {
  message_id: string;
  at: string;
  question: string;
  answer: string;
  comment: string;
  language: string | null;
}

export interface Feedback {
  rating: number;
  comment: string;
}

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  language: string | null;
  route: string | null;
  not_found: boolean;
  sources: Source[];
  error: string | null;
  created_at: string;
  latency_ms: number | null;
  feedback: Feedback | null;
  /** How the question was understood (new answers only: not stored). */
  understood?: string | null;
  /** Complete questions the user can click to clarify. */
  choices?: string[];
}

export interface Conversation {
  id: string;
  title: string;
  language: string | null;
  created_at: string;
  updated_at: string;
  deleted: boolean;
  user_id: string | null;
  username: string | null;
  messages_count: number | null;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
}

export interface Page<T> {
  items: T[];
  total: number;
}

export interface Version {
  id: string;
  version_no: number;
  file_name: string;
  file_type: string;
  size_bytes: number;
  status: string;
  status_reason: string | null;
  is_latest: boolean;
  unit_count: number | null;
  needs_review_units: number;
  languages: string[];
  created_at: string;
  processed_at: string | null;
  stage: string | null;
  error: string | null;
}

export interface DocumentSummary {
  id: string;
  title: string;
  roles: string[];
  created_at: string;
  updated_at: string;
  versions_count: number;
  latest: Version | null;
  newest: Version | null;
}

export interface DocumentDetail extends DocumentSummary {
  versions: Version[];
}

export interface Block {
  kind: string | null;
  text: string;
  bbox: number[] | null;
}

export interface Unit {
  id: string;
  ordinal: number;
  unit_type: string;
  page: number | null;
  slide: number | null;
  sheet: string | null;
  heading_path: string | null;
  extraction_path: string;
  quality_score: number | null;
  quality_flags: Record<string, unknown>;
  needs_review: boolean;
  has_image: boolean;
  markdown: string;
  blocks: Block[];
  page_w_pt: number | null;
  page_h_pt: number | null;
  /** rendered Office page: where its image is, and the lines of the cited chunk(s) */
  image_url?: string | null;
  highlight?: number[] | null;
}

export interface UploadResult {
  file_name: string;
  outcome: string;
  document_id: string | null;
  version_id: string | null;
  version_no: number | null;
  error: string | null;
}

export interface UserRow {
  id: string;
  username: string;
  display_name: string;
  roles: string[];
  is_active: boolean;
  locked_until: string | null;
  must_change_password: boolean;
  created_at: string;
  last_login_at: string | null;
}

export interface RoleRow {
  id: number;
  name: string;
  description: string;
  permissions: string[];
  users: number;
  documents: number;
  seeded: boolean;
}

export interface PermissionRow {
  name: string;
  description: string;
}

export interface AuditRow {
  id: number;
  at: string;
  username: string;
  action: string;
  target_type: string | null;
  target_id: string | null;
  details: Record<string, unknown>;
  ip: string | null;
}

export interface FeedbackRow {
  id: number;
  at: string;
  username: string;
  rating: number;
  comment: string;
  question: string;
  answer: string;
  conversation_id: string;
  message_id: string;
}

export interface Usage {
  days: number;
  questions: number;
  active_users: number;
  not_found_rate: number | null;
  error_rate: number | null;
  latency_s: { p50: number | null; p95: number | null };
  languages: Record<string, number>;
  feedback: { up: number; down: number };
  per_day: { date: string; questions: number; not_found: number; errors: number; users: number }[];
  documents: { total: number; versions_by_status: Record<string, number> };
  users: { total: number; active: number };
}

export interface EvalItem {
  id?: number;
  question: string;
  expected_answer: string;
  must_contain: string[];
  expected_files: string[];
  expect_not_found: boolean;
  role_names: string[];
}

export interface EvalRun {
  id: string;
  set_id: string;
  status: string;
  model: string | null;
  started_at: string;
  finished_at: string | null;
  summary: Record<string, number | null>;
  error: string | null;
  progress: number;
  total: number;
}

export interface EvalRunDetail extends EvalRun {
  rows: Record<string, unknown>[];
}

export interface EvalSet {
  id: string;
  name: string;
  description: string;
  created_at: string;
  items_count: number;
  last_run: EvalRun | null;
}

export interface EvalSetDetail extends EvalSet {
  items: EvalItem[];
}

export interface SettingsPage {
  editable: {
    default_document_roles: string[];
    ui_default_language: "ar" | "en";
    digit_style: "western" | "arabic_indic";
    history_turns: number;
    admin_can_view_deleted_history: boolean;
  };
  effective: Record<string, unknown>;
}

export interface TrashedDocument extends DocumentSummary {
  deleted_at: string;
  purge_at: string;
  deleted_by: string | null;
}

/** Scheduled SSB import (admin page). */
export interface SsbRun {
  id: string;
  started_at: string;
  finished_at: string | null;
  kind: "manual" | "schedule" | "retry";
  by: string;
  dry_run: boolean;
  state: "running" | "done" | "failed" | "cancelled";
  step: string;
  table: string;
  fetched: number;
  error: string;
  detail: string;
  seconds: number;
  tables: Record<string, Partial<Record<"received" | "added" | "corrected" | "repeated" | "rejected" | "closed" | "rows", number>>>;
  reasons: Record<string, Record<string, number>>;
  until: string;
}

export interface SsbImportStatus {
  schedule: { on: boolean; paused: boolean; kind: "every" | "at"; every_minutes: number; times: string[]; zone: string };
  next_planned: string | null;
  retry_at: string | null;
  scheduler_alive: boolean;
  running: boolean;
  requested: boolean;
  runs: SsbRun[];
  warnings: ("late" | "failed" | "scheduler_off" | "disk")[];
  data_until: string | null;
  rows: Record<string, number>;
  data_bytes: number;
  free_bytes: number;
  can_undo: boolean;
  usual_seconds: number;
  retention_months: number | null;
}

export interface SsbSourceTest {
  ok: boolean;
  error: string;
  detail: string;
  tables: { table: string; columns: string[]; mapping: Record<string, string>; missing: string[]; rows: string[][] }[];
}
