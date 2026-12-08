import { useQuery } from "@tanstack/react-query";

export type Ratio = number | null;

export interface Stats { count: number; mean: number; median: number; p95: number; min: number; max: number }

export interface Headline {
  documents: number | null;
  workers: number[];
  field_accuracy: Ratio;
  precision: Ratio;
  recall: Ratio;
  f1: Ratio;
  hallucination_rate: Ratio;
  success_rate: Ratio;
  failure_rate: Ratio;
  status_accuracy: Ratio;
  processing_median: number | null;
  throughput: number | null;
  context_precision: Ratio;
  context_recall: Ratio;
  faithfulness: Ratio;
  answer_correctness: Ratio;
}

export interface RunSummary { id: string; started: string; model: string | null; judge_model: string | null; metrics: Headline }

export interface Count { accuracy: Ratio; correct: number; scored: number }

export interface DocumentRow {
  file: string;
  kind: "generated" | "real" | "broken" | null;
  format: string | null;
  variant: string | null;
  scenario: string | null;
  expected_outcome: string | null;
  outcome: string;
  status?: string;
  attempts?: number | null;
  error?: string | null;
  failed_stage?: string | null;
  processing_seconds?: number | null;
  latency_seconds?: number | null;
  fields_correct?: string;
  wrong_fields?: string;
  line_items_correct?: string;
  [stage: `${string}_seconds`]: number | null | undefined;
}

export interface FieldScore { expected: unknown; predicted: unknown; correct: boolean }

export interface DocumentScore {
  file: string;
  format: string;
  kind: string;
  fields: Record<string, FieldScore>;
  fields_correct: number;
  fields_scored: number;
  all_fields_correct: boolean;
  line_items: { expected: number; predicted: number; correct_items: number; item_accuracy: Ratio; count_correct: boolean } | null;
}

export interface Extraction {
  documents: number;
  precision: { overall: { precision: Ratio; tp: number; fp: number; extracted: number };
               per_field: Record<string, { precision: Ratio; tp: number; fp: number; extracted: number }>;
               line_items: { precision: Ratio; tp: number; fp: number; extracted: number } };
  recall: { overall: { recall: Ratio; tp: number; fn: number; printed: number };
            per_field: Record<string, { recall: Ratio; tp: number; fn: number; printed: number }>;
            line_items: { recall: Ratio; tp: number; fn: number; printed: number } };
  f1: Ratio;
  f1_per_field: Record<string, Ratio>;
  line_items_f1: Ratio;
  faithfulness: {
    hallucination_rate: Ratio;
    faithfulness: Ratio;
    absent_fields: number;
    invented_fields: number;
    per_field: Record<string, { absent: number; invented: number; hallucination_rate: Ratio }>;
    line_items: { extracted: number; invented: number; invented_rate: Ratio };
    examples: { file: string; field: string; invented_value: unknown }[];
  };
}

export interface Round {
  workers: number;
  rows: DocumentRow[];
  scores: DocumentScore[];
  extraction?: Extraction;
  field_accuracy: Record<string, Count>;
  field_accuracy_generated: Record<string, Count>;
  field_accuracy_by_format: Record<string, Count>;
  line_items: { documents: number; count_correct: Ratio; items_expected: number; items_predicted: number;
                items_correct: number; item_accuracy: Ratio; field_accuracy: Record<string, Ratio> };
  status_accuracy: Ratio;
  status_confusion: Record<string, number>;
  outcomes: { uploaded: number; rejected_at_upload: number; accepted: number; processed: number; failed: number;
              unfinished: number; success_rate: Ratio; failure_rate: Ratio; valid_invoices: number;
              valid_invoice_success_rate: Ratio; expected_outcome_match: Ratio; retried_documents: number };
  timing: Record<string, Stats | null>;
  timing_by_format: Record<string, Stats | null>;
  throughput: { workers: number; documents: number; upload_seconds: number;
                processing_span_seconds: number | null; documents_per_minute: number | null };
  errors: Record<string, number>;
}

export interface Fact { type: "number" | "text" | "status" | "not_found"; value?: string | number; forbidden?: number[] }

export interface Claim { claim: string; supported: boolean; quote: string; reason: string }

export interface QuestionRow {
  id: string;
  type: string;
  question: string;
  answer: string;
  error: string | null;
  answer_source: string | null;
  model?: string | null;
  attempts?: number | null;
  seconds: number;
  expected?: Fact[];
  retrieved_files: (string | null)[];
  relevant_files: string[];
  context_precision: { average_precision: number; precision_at_k: number; k: number; relevant_retrieved: number; relevance: number[] } | null;
  context_recall: { context_recall: number; facts: number; found: number; detail: { fact: Fact; found: boolean; rank: number | null }[] } | null;
  correctness: { correct: boolean; score: number | null; kind: string; detail?: { fact: Fact; found: boolean }[];
                 said_not_found?: boolean; stated_forbidden_values?: number[] } | null;
  faithfulness: { faithfulness: Ratio; claims: Claim[]; supported: number; total: number; note?: string; error?: string;
                  judge_model?: string } | null;
}

export interface Rag {
  questions: number;
  errors: number;
  answered_by_fallback?: number;
  retried?: number;
  judge_model: string | null;
  answer_model: string | null;
  context_precision: { questions: number; context_precision: Ratio; precision_at_k: Ratio; no_relevant_passage?: number };
  context_recall: { questions: number; context_recall: Ratio; complete?: number; facts?: number; facts_found?: number };
  faithfulness: { answers: number; faithfulness: Ratio; fully_faithful?: number; claims?: number; unsupported_claims?: number;
                  not_scored_no_claims?: number };
  correctness: { questions: number; accuracy: Ratio; mean_score?: number; not_found_questions?: number;
                 refusal_accuracy?: number; by_type?: Record<string, number> };
  by_type: Record<string, { questions: number; context_precision: Ratio; context_recall: Ratio; faithfulness: Ratio; correctness: Ratio }>;
  answer_seconds: Stats | null;
  rows: QuestionRow[];
}

export interface RunInputs {
  source?: string;
  files?: number;
  golden_dataset?: boolean;
  labeled_files?: number;
  questions?: number;
}

export interface Run { id: string; started: string; model: string | null; inputs?: RunInputs; rounds: Round[]; rag: Rag | null }


export interface InputsSummary {
  files: number;
  golden_dataset: boolean;
  labeled_files: number;
  expected_status: number;
  questions: number;
  questions_with_relevant_files: number;
  questions_with_context_facts: number;
  questions_with_expected: number;
  metrics: Record<"processing" | "extraction" | "validation_status" | "faithfulness" | "context_precision"
    | "context_recall" | "answer_correctness", boolean>;
  warnings: string[];
}

export interface Job {
  id: string;
  status: "running" | "done" | "failed" | "cancelled";
  phase: string;
  source: string;
  created_at: string;
  elapsed_seconds: number;
  percent: number;
  files: number;
  workers: number;
  inputs: InputsSummary;
  round: { round: number; rounds: number };
  upload: { uploaded: number; total: number; rejected: number };
  processing: { total: number; queued: number; processing: number; completed: number; failed: number };
  chat: { asked: number; judged: number; total: number };
  run_id: string | null;
  error: string | null;
  problems: string[];
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function get<T>(path: string): Promise<T> {
  const response = await fetch(`/api${path}`);
  if (!response.ok) {
    let detail = response.statusText;
    try {
      detail = (await response.json()).detail ?? detail;
    } catch {
    }
    throw new ApiError(response.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return response.json() as Promise<T>;
}

async function send<T>(path: string, body?: FormData): Promise<T> {
  const response = await fetch(`/api${path}`, { method: "POST", body });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      detail = (await response.json()).detail ?? detail;
    } catch {
    }
    throw new ApiError(response.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return response.json() as Promise<T>;
}

export const evaluationApi = {
  check: (form: FormData) => send<InputsSummary>("/evaluation/check", form),
  start: (form: FormData) => send<Job>("/evaluation/jobs", form),
  cancel: (id: string) => send<Job>(`/evaluation/jobs/${id}/cancel`),
};

export function useMetricsInfo() {
  return useQuery({
    queryKey: ["metrics-info"],
    queryFn: () => get<{ metrics: Record<"files" | "golden_dataset" | "questions", string[]> }>("/evaluation/metrics-info"),
    staleTime: Infinity,
  });
}

export function useJob(id: string | undefined) {
  return useQuery({
    queryKey: ["job", id],
    queryFn: () => get<Job>(`/evaluation/jobs/${id}`),
    enabled: Boolean(id),
    refetchInterval: (query) => (query.state.data?.status === "running" || !query.state.data ? 1000 : false),
  });
}

export function useCurrentJob() {
  return useQuery({
    queryKey: ["job", "current"],
    queryFn: () => get<Job | null>("/evaluation/jobs/current"),
    refetchInterval: (query) => (query.state.data?.status === "running" ? 1500 : 10_000),
  });
}

export function useRuns() {
  return useQuery({
    queryKey: ["runs"],
    queryFn: () => get<{ runs: RunSummary[]; command: string }>("/evaluation/runs"),
    refetchInterval: 30_000,
  });
}

export function useRun(id: string | undefined) {
  return useQuery({
    queryKey: ["run", id],
    queryFn: () => get<Run>(`/evaluation/runs/${id}`),
    enabled: Boolean(id),
    staleTime: Infinity,
  });
}
