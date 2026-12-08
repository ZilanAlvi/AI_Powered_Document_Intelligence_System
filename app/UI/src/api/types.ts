export type DocumentStatus = "queued" | "processing" | "completed" | "failed";
export type ValidationLabel = "PASSED" | "NEEDS REVIEW" | "FAILED";
export type ValidationStatus = "passed" | "needs_review" | "failed";
export type JobStatus = "queued" | "running" | "succeeded" | "failed";

export interface JobSummary {
  job_id: string;
  status: JobStatus;
  stage: string | null;
  attempt: number;
  max_attempts: number;
  error: string | null;
  queued_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface DocumentRow {
  id: string;
  filename: string;
  file_type: string;
  file_size_bytes: number | null;
  page_count: number | null;
  status: DocumentStatus;
  duplicate_of_document_id: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  invoice: {
    invoice_id: string;
    invoice_number: string | null;
    supplier_name: string | null;
    total: number | null;
    currency: string | null;
    validation_status: ValidationLabel;
  } | null;
}

export interface Page<T> {
  total: number;
  limit: number;
  offset: number;
  items: T[];
}

export interface ProcessingEvent {
  stage: string;
  status: "started" | "succeeded" | "failed" | "skipped";
  duration_ms: number | null;
  details: Record<string, unknown>;
  job_id: string | null;
  at: string;
}

export interface DocumentDetail extends Omit<DocumentRow, "invoice"> {
  job: JobSummary | null;
  invoice: {
    invoice_id: string;
    invoice_number: string | null;
    validation_status: ValidationLabel;
    requires_review: boolean;
  } | null;
  events: ProcessingEvent[];
}

export interface FieldEntry {
  value: string | number | null;
  status: "found" | "uncertain" | "missing" | "corrected" | "confirmed" | string;
  evidence?: string;
  note?: string;
  identified_from?: string;
  corrected_by?: string | null;
  confirmed_by?: string | null;
  uncertainty_note?: string | null;
  original_value?: string | number | null;
}

export interface LineItem {
  line_item_id: number;
  no: number;
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  amount: number | null;
  uncertain?: string[];
  evidence?: string;
}

export interface Issue {
  code: string;
  field: string | null;
  severity: "error" | "warning";
  message: string;
}

export interface InvoiceResult {
  invoice_id: string;
  document_id: string;
  status: ValidationLabel;
  invoice: Record<string, FieldEntry>;
  line_items: LineItem[];
  line_items_summary: { count: number; sum_of_amounts: number | null };
  validation: {
    result: ValidationLabel;
    error_count: number;
    warning_count: number;
    errors: Issue[];
    warnings: Issue[];
  };
  review: {
    requires_review: boolean;
    reasons: string[];
    reviewed_at: string | null;
    reviewed_by: string | null;
  };
  duplicate_of_invoice_id: string | null;
  corrections: number;
  extraction_model: string | null;
  indexed_at: string | null;
  updated_at: string;
}

export interface DocumentResult extends InvoiceResult {
  filename: string;
  file_type: string;
  pages: number | null;
}

export interface DuplicateResult {
  document_id: string;
  filename: string;
  status: "DUPLICATE";
  duplicate_of_document_id: string;
  message: string;
  original_result: InvoiceResult | null;
}

export interface PageText {
  page_number: number;
  source: string;
  ocr_engine: string | null;
  mean_confidence: number | null;
  text: string;
}

export interface UploadOutcome {
  filename: string;
  status: "queued" | "duplicate" | "rejected";
  document_id?: string;
  job_id?: string;
  size_bytes?: number;
  error?: string;
  message?: string;
  duplicate_of?: { document_id: string; filename: string; status: string; uploaded_at: string };
}

export interface UploadResponse {
  queued: number;
  duplicates: number;
  rejected: number;
  documents: UploadOutcome[];
}

export interface InvoiceRow {
  invoice_id: string;
  document_id: string;
  filename: string;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: number | null;
  tax: number | null;
  total: number | null;
  currency: string | null;
  status: ValidationLabel;
  requires_review: boolean;
  created_at: string;
}

export interface Correction {
  id: number;
  field: string;
  line_item_id: number | null;
  old_value: unknown;
  new_value: unknown;
  corrected_by: string | null;
  reason: string | null;
  at: string;
}

export interface LineItemChange {
  line_no?: number;
  delete?: boolean;
  confirm?: string[];
  description?: string | null;
  quantity?: string | number | null;
  unit_price?: string | number | null;
  amount?: string | number | null;
}

export interface CorrectionRequest {
  fields: Record<string, string | number | null>;
  line_items: LineItemChange[];
  confirm_fields?: string[];
  corrected_by?: string | null;
  reason?: string | null;
}

export interface CorrectionResponse {
  changed: number;
  changes?: { field: string; old_value: unknown; new_value: unknown; action?: "corrected" | "confirmed" }[];
  status?: ValidationLabel;
  search_reindexed?: boolean;
  message?: string;
  result: InvoiceResult;
}

export interface SourceInfo {
  chunk_id: number | string;
  chunk_type: string;
  page: number | null;
  document_id: string;
  filename: string;
  invoice_id: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier: string | null;
  customer: string | null;
  total: number | null;
  currency: string | null;
  status: ValidationStatus | null;
}

export interface SearchHit {
  score: number;
  match: string;
  content: string;
  source: SourceInfo;
}

export interface SearchResponse {
  query: string;
  mode: SearchMode;
  count: number;
  results: SearchHit[];
}

export type SearchMode = "hybrid" | "semantic" | "keyword";

export interface AnswerSource {
  number: number;
  label: string;
  cited: boolean;
  score?: number;
  source?: SourceInfo;
  content?: string;
  document_id?: string;
  filename?: string;
  invoice_number?: string | null;
  chunk_type?: string;
  page?: number | null;
  status?: ValidationStatus | null;
}

export interface AskResponse {
  conversation_id: string;
  question: string;
  standalone_question: string;
  understood_as_follow_up: boolean;
  searched: boolean;
  focused_on: string[];
  answer: string;
  answer_source: "generated" | "cache" | "memory";
  cache: { matched_question: string; matched_by: string; similarity: number } | null;
  model: string | null;
  sources: AnswerSource[];
  timing_seconds: Record<string, number>;
}

export interface ConversationSummary {
  id: string;
  title: string | null;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationMessage {
  seq: number;
  role: "user" | "assistant";
  content: string;
  standalone_question: string | null;
  sources: AnswerSource[];
  answer_source: "generated" | "cache" | "memory" | null;
  created_at: string;
}

export interface ConversationDetail {
  id: string;
  title: string | null;
  summary: string | null;
  summarized_messages: number;
  focus_documents: { document_id: string; filename: string; invoice_number: string | null; status: string | null }[];
  messages: ConversationMessage[];
}

export interface JobsResponse {
  counts: Record<JobStatus, number>;
  items: unknown[];
}

export interface Health {
  status: "ok" | "degraded";
  database: string;
  worker: { mode: string; alive?: boolean; running?: { filename?: string; stage?: string }[] };
  jobs: Record<JobStatus, number> | null;
}
