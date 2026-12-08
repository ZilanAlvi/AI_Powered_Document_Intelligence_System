import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type { CorrectionRequest, DocumentStatus, SearchMode } from "./types";

const POLL_MS = 2000;
const isActive = (status?: DocumentStatus) => status === "queued" || status === "processing";

export const keys = {
  documents: ["documents"] as const,
  document: (id: string) => ["document", id] as const,
  result: (id: string) => ["result", id] as const,
  text: (id: string) => ["text", id] as const,
  invoices: ["invoices"] as const,
  corrections: (id: string) => ["corrections", id] as const,
  jobs: ["jobs"] as const,
  conversations: ["conversations"] as const,
  conversation: (id: string) => ["conversation", id] as const,
};

export function useHealth() {
  return useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15000, retry: false });
}

export function useJobs() {
  return useQuery({ queryKey: keys.jobs, queryFn: api.jobs, refetchInterval: 5000 });
}

export function useDocuments(filters: Record<string, string | number | undefined>) {
  return useQuery({
    queryKey: [...keys.documents, filters],
    queryFn: () => api.listDocuments(filters),
    refetchInterval: (query) =>
      query.state.data?.items.some((item) => isActive(item.status)) ? POLL_MS : false,
  });
}

export function useDocument(id: string) {
  return useQuery({
    queryKey: keys.document(id),
    queryFn: () => api.getDocument(id),
    refetchInterval: (query) => (isActive(query.state.data?.status) ? POLL_MS : false),
  });
}

export function useResult(id: string, enabled: boolean) {
  return useQuery({ queryKey: keys.result(id), queryFn: () => api.getResult(id), enabled, retry: false });
}

export function useText(id: string, enabled: boolean) {
  return useQuery({ queryKey: keys.text(id), queryFn: () => api.getText(id), enabled });
}

export function useInvoices(filters: Record<string, string | number | boolean | undefined>) {
  return useQuery({ queryKey: [...keys.invoices, filters], queryFn: () => api.listInvoices(filters) });
}

export function useCorrections(invoiceId?: string) {
  return useQuery({
    queryKey: keys.corrections(invoiceId ?? ""),
    queryFn: () => api.corrections(invoiceId!),
    enabled: Boolean(invoiceId),
  });
}

export function useSearch(q: string, mode: SearchMode, filters: Record<string, string | undefined>) {
  return useQuery({
    queryKey: ["search", q, mode, filters],
    queryFn: () => api.search(q, mode, filters),
    enabled: q.trim().length > 0,
    staleTime: 60_000,
  });
}

export function useConversations() {
  return useQuery({ queryKey: keys.conversations, queryFn: api.conversations });
}

export function useConversation(id: string | null) {
  return useQuery({
    queryKey: keys.conversation(id ?? ""),
    queryFn: () => api.conversation(id!),
    enabled: Boolean(id),
  });
}


export function useUpload() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ files, force }: { files: File[]; force?: boolean }) => api.upload(files, force),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: keys.documents });
      client.invalidateQueries({ queryKey: keys.jobs });
    },
  });
}

export function useReprocess() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, discard }: { id: string; discard?: boolean }) => api.reprocess(id, discard),
    onSuccess: (_data, { id }) => {
      client.invalidateQueries({ queryKey: keys.documents });
      client.invalidateQueries({ queryKey: keys.document(id) });
      client.removeQueries({ queryKey: keys.result(id) });
      client.invalidateQueries({ queryKey: keys.jobs });
    },
  });
}

export function useDeleteDocument() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.deleteDocument(id),
    onSuccess: (_data, id) => {
      client.removeQueries({ queryKey: keys.document(id) });
      client.removeQueries({ queryKey: keys.result(id) });
      client.removeQueries({ queryKey: keys.text(id) });
      client.invalidateQueries({ queryKey: keys.documents });
      client.invalidateQueries({ queryKey: keys.invoices });
      client.invalidateQueries({ queryKey: keys.jobs });
    },
  });
}

export function useReprocessFailed() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: api.reprocessFailed,
    onSuccess: () => {
      client.invalidateQueries({ queryKey: keys.documents });
      client.invalidateQueries({ queryKey: keys.jobs });
    },
  });
}

export function useCorrect(documentId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ invoiceId, body }: { invoiceId: string; body: CorrectionRequest }) =>
      api.correct(invoiceId, body),
    onSuccess: (_data, { invoiceId }) => {
      client.invalidateQueries({ queryKey: keys.result(documentId) });
      client.invalidateQueries({ queryKey: keys.document(documentId) });
      client.invalidateQueries({ queryKey: keys.corrections(invoiceId) });
      client.invalidateQueries({ queryKey: keys.documents });
      client.invalidateQueries({ queryKey: keys.invoices });
    },
  });
}

export function useDeleteConversation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: api.deleteConversation,
    onSuccess: () => client.invalidateQueries({ queryKey: keys.conversations }),
  });
}
