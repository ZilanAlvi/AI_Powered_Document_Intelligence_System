import type {
  AskResponse,
  ConversationDetail,
  ConversationSummary,
  Correction,
  CorrectionRequest,
  CorrectionResponse,
  DocumentDetail,
  DocumentResult,
  DocumentRow,
  DuplicateResult,
  Health,
  InvoiceResult,
  InvoiceRow,
  JobsResponse,
  Page,
  PageText,
  SearchMode,
  SearchResponse,
  UploadResponse,
} from "./types";

export const API_BASE = "/api";

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, detail: unknown) {
    super(describe(detail) || `Request failed (HTTP ${status})`);
    this.status = status;
    this.detail = detail;
  }
}

function describe(detail: unknown): string {
  if (!detail) return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => (typeof item === "object" && item && "msg" in item ? String(item.msg) : String(item)))
      .join("; ");
  }
  if (typeof detail === "object") {
    const record = detail as Record<string, unknown>;
    return String(record.message ?? record.error ?? JSON.stringify(detail));
  }
  return String(detail);
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof TypeError) return "Cannot reach the API. Is the backend running (uvicorn app.apis.main:app)?";
  if (error instanceof Error) return error.message;
  return String(error);
}

type Query = Record<string, string | number | boolean | null | undefined>;

function withQuery(path: string, query?: Query): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `${path}?${text}` : path;
}

async function request<T>(method: string, path: string, options: { query?: Query; body?: unknown } = {}): Promise<T> {
  const init: RequestInit = { method };

  if (options.body instanceof FormData) {
    init.body = options.body;
  } else if (options.body !== undefined) {
    init.body = JSON.stringify(options.body);
    init.headers = { "Content-Type": "application/json" };
  }

  const response = await fetch(API_BASE + withQuery(path, options.query), init);
  const text = await response.text();
  let data: unknown = null;

  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }

  if (!response.ok) {
    const detail = data && typeof data === "object" && "detail" in data ? (data as { detail: unknown }).detail : data;
    throw new ApiError(response.status, detail);
  }

  return data as T;
}

export const api = {
  health: () => request<Health>("GET", "/health").catch((error) => {
    if (error instanceof ApiError && error.detail && typeof error.detail === "object") return error.detail as Health;
    throw error;
  }),

  listDocuments: (query: Query) => request<Page<DocumentRow>>("GET", "/documents", { query }),
  getDocument: (id: string) => request<DocumentDetail>("GET", `/documents/${id}`),
  getResult: (id: string) => request<DocumentResult | DuplicateResult>("GET", `/documents/${id}/result`),
  getText: (id: string) => request<{ pages: PageText[] }>("GET", `/documents/${id}/text`),
  fileUrl: (id: string) => `${API_BASE}/documents/${id}/file`,
  deleteDocument: (id: string) =>
    request<{ deleted: string; filename: string; deleted_duplicate_records: number }>("DELETE", `/documents/${id}`),
  reprocess: (id: string, discardCorrections = false) =>
    request<{ status: string }>("POST", `/documents/${id}/reprocess`, {
      query: { discard_corrections: discardCorrections },
    }),

  upload: async (files: File[], force = false): Promise<UploadResponse> => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    const response = await fetch(`${API_BASE}/documents${force ? "?force=true" : ""}`, { method: "POST", body: form });
    const data = await response.json().catch(() => null);
    if (data && Array.isArray(data.documents)) return data as UploadResponse;
    throw new ApiError(response.status, data?.detail ?? "Upload failed");
  },

  listInvoices: (query: Query) => request<Page<InvoiceRow>>("GET", "/invoices", { query }),
  getInvoice: (id: string) => request<InvoiceResult>("GET", `/invoices/${id}`),
  correct: (id: string, body: CorrectionRequest) => request<CorrectionResponse>("PATCH", `/invoices/${id}`, { body }),
  corrections: (id: string) => request<{ corrections: Correction[] }>("GET", `/invoices/${id}/corrections`),

  jobs: () => request<JobsResponse>("GET", "/jobs", { query: { limit: 1 } }),
  reprocessFailed: () => request<{ queued: number }>("POST", "/jobs/reprocess-failed"),

  search: (q: string, mode: SearchMode, filters: Query = {}) =>
    request<SearchResponse>("GET", "/search", { query: { q, mode, limit: 20, ...filters } }),
  ask: (body: { question: string; conversation_id?: string | null; focus_document_ids?: string[] }) =>
    request<AskResponse>("POST", "/ask", { body }),
  conversations: () => request<{ items: ConversationSummary[] }>("GET", "/conversations"),
  conversation: (id: string) => request<ConversationDetail>("GET", `/conversations/${id}`),
  deleteConversation: (id: string) => request<null>("DELETE", `/conversations/${id}`),
};

export function isDuplicateResult(result: DocumentResult | DuplicateResult): result is DuplicateResult {
  return result.status === "DUPLICATE";
}
