import { ArrowLeft, CheckCircle2, Circle, Copy, Loader2, RotateCcw, XCircle } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { ApiError, errorMessage, isDuplicateResult } from "../api/client";
import { useCorrections, useDocument, useReprocess, useResult, useText } from "../api/hooks";
import type { Correction, DocumentDetail, InvoiceResult } from "../api/types";
import DeleteDocumentButton from "../components/DeleteDocumentButton";
import FilePreview from "../components/FilePreview";
import ResultView from "../components/ResultView";
import {
  Badge,
  Button,
  Card,
  DocumentStatusBadge,
  Empty,
  ErrorBox,
  Spinner,
  ValidationBadge,
  cx,
} from "../components/ui";
import { formatBytes, formatDate, show, STAGES } from "../lib/format";

type Tab = "result" | "review" | "text" | "history";


function Progress({ doc }: { doc: DocumentDetail }) {
  const job = doc.job;
  const current = job?.stage ?? null;
  const currentIndex = current ? STAGES.indexOf(current) : -1;

  return (
    <Card title="Processing">
      <ol className="space-y-2">
        {STAGES.map((stage, index) => {
          const done = currentIndex > index;
          const active = currentIndex === index;
          return (
            <li key={stage} className="flex items-center gap-2 text-sm">
              {done ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              ) : active ? (
                <Loader2 className="h-4 w-4 animate-spin text-sky-600" />
              ) : (
                <Circle className="h-4 w-4 text-slate-300" />
              )}
              <span className={cx(active ? "font-medium text-slate-900" : done ? "text-slate-600" : "text-slate-400")}>
                {stage}
              </span>
            </li>
          );
        })}
      </ol>
      <div className="mt-4 text-xs text-slate-500">
        {doc.status === "queued"
          ? job?.attempt
            ? `Waiting to retry (attempt ${job.attempt + 1} of ${job.max_attempts}). Last error: ${job.error ?? "—"}`
            : "Waiting for the worker…"
          : `Attempt ${job?.attempt ?? 1} of ${job?.max_attempts ?? 3}. This page updates automatically.`}
      </div>
    </Card>
  );
}

function ReprocessButton({ documentId }: { documentId: string }) {
  const reprocess = useReprocess();
  const [error, setError] = useState<string | null>(null);

  return (
    <div className="space-y-2">
      <Button
        loading={reprocess.isPending}
        onClick={() => {
          setError(null);
          reprocess.mutate({ id: documentId }, {
            onError: (err) => {
              const message = errorMessage(err);
              if (message.includes("discard_corrections")
                  && window.confirm(`${message}\n\nReprocess anyway and discard the corrections?`)) {
                reprocess.mutate({ id: documentId, discard: true });
              } else {
                setError(message);
              }
            },
          });
        }}
      >
        <RotateCcw className="h-4 w-4" /> Reprocess
      </Button>
      {error && <ErrorBox>{error}</ErrorBox>}
    </div>
  );
}


function ReviewPanel({ result }: { result: InvoiceResult }) {
  const { errors, warnings } = result.validation;

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-3">
        <ValidationBadge status={result.status} />
        <span className="text-sm text-slate-600">
          {result.validation.error_count} error(s), {result.validation.warning_count} warning(s)
        </span>
      </div>

      {result.review.reviewed_by && (
        <div className="text-xs text-slate-500">
          Last corrected by {result.review.reviewed_by} on {formatDate(result.review.reviewed_at)}
        </div>
      )}

      <div>
        <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-500">Review reasons</h3>
        {result.review.reasons.length ? (
          <ol className="list-decimal space-y-1.5 pl-5 text-sm text-slate-700">
            {result.review.reasons.map((reason, index) => <li key={index}>{reason}</li>)}
          </ol>
        ) : (
          <div className="text-sm text-emerald-700">No review needed: the invoice passed validation.</div>
        )}
      </div>

      {(errors.length > 0 || warnings.length > 0) && (
        <div>
          <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-500">Validation checks</h3>
          <ul className="space-y-1.5">
            {[...errors, ...warnings].map((issue, index) => (
              <li key={index} className="flex items-start gap-2 text-sm">
                <Badge tone={issue.severity === "error" ? "red" : "amber"}>{issue.severity}</Badge>
                <span className="text-slate-700">{issue.message}</span>
                <span className="ml-auto shrink-0 font-mono text-[11px] text-slate-400">{issue.code}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {result.duplicate_of_invoice_id && (
        <div className="text-sm text-violet-700">This invoice may duplicate an earlier one (same supplier and invoice number).</div>
      )}
    </div>
  );
}

function TextPanel({ documentId }: { documentId: string }) {
  const text = useText(documentId, true);

  if (text.isLoading) return <Spinner />;
  if (text.isError) return <ErrorBox error={text.error} />;
  if (!text.data?.pages.length) return <Empty>No text was extracted.</Empty>;

  return (
    <div className="space-y-4">
      {text.data.pages.map((page) => (
        <div key={page.page_number}>
          <div className="mb-1 flex items-center gap-2 text-xs text-slate-500">
            <span className="font-medium text-slate-700">Page {page.page_number}</span>
            <Badge>{page.source}</Badge>
            {page.ocr_engine && <span>{page.ocr_engine}</span>}
            {page.mean_confidence !== null && <span>confidence {(page.mean_confidence * 100).toFixed(0)}%</span>}
          </div>
          <pre className="ocr-text max-h-[28rem] overflow-y-auto rounded-md bg-slate-50 p-3 font-mono text-xs text-slate-700">
            {page.text || "(empty)"}
          </pre>
        </div>
      ))}
    </div>
  );
}

const isConfirmation = (item: Correction) =>
  item.old_value !== null && JSON.stringify(item.old_value) === JSON.stringify(item.new_value);

function HistoryPanel({ doc, invoiceId }: { doc: DocumentDetail; invoiceId?: string }) {
  const corrections = useCorrections(invoiceId);

  return (
    <div className="space-y-6">
      {invoiceId && (
        <div>
          <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-500">Corrections</h3>
          {corrections.data?.corrections.length ? (
            <ul className="space-y-1.5 text-sm">
              {corrections.data.corrections.map((item) => (
                <li key={item.id} className={`rounded-md px-3 py-2 ${isConfirmation(item) ? "bg-emerald-50" : "bg-violet-50"}`}>
                  {isConfirmation(item) ? (
                    <>
                      <span className="font-medium">{item.field}</span>: {show(JSON.stringify(item.new_value))}{" "}
                      <span className="font-medium text-emerald-700">confirmed as correct</span>
                    </>
                  ) : (
                    <>
                      <span className="font-medium">{item.field}</span>: {show(JSON.stringify(item.old_value))} →{" "}
                      <span className="font-medium">{show(JSON.stringify(item.new_value))}</span>
                    </>
                  )}
                  <div className="text-xs text-slate-500">
                    {item.corrected_by ?? "unknown"} · {formatDate(item.at)}{item.reason ? ` · ${item.reason}` : ""}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <div className="text-sm text-slate-500">No manual corrections.</div>
          )}
        </div>
      )}

      <div>
        <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-500">Processing history</h3>
        <ul className="space-y-1">
          {doc.events.map((event, index) => (
            <li key={index} className="flex items-center gap-2 text-sm">
              {event.status === "succeeded" ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              ) : event.status === "failed" ? (
                <XCircle className="h-4 w-4 shrink-0 text-red-600" />
              ) : (
                <Circle className="h-4 w-4 shrink-0 text-slate-300" />
              )}
              <span className="w-28 shrink-0 font-medium text-slate-700">{event.stage}</span>
              <span className="w-20 shrink-0 text-slate-500">{event.status}</span>
              <span className="w-16 shrink-0 text-right tabular-nums text-slate-500">
                {event.duration_ms !== null ? `${(event.duration_ms / 1000).toFixed(1)}s` : ""}
              </span>
              <span className="truncate text-xs text-slate-400" title={JSON.stringify(event.details)}>
                {typeof event.details?.error === "string" ? event.details.error : ""}
              </span>
              <span className="ml-auto shrink-0 text-xs text-slate-400">{formatDate(event.at)}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}


export default function DocumentDetailPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [tab, setTab] = useState<Tab>(params.get("tab") === "review" ? "review" : "result");

  const doc = useDocument(id);
  const completed = doc.data?.status === "completed";
  const result = useResult(id, completed);

  if (doc.isLoading) return <div className="px-6"><Spinner /></div>;
  if (doc.isError) {
    return (
      <div className="mx-auto max-w-3xl px-6 py-6">
        <ErrorBox error={doc.error} />
      </div>
    );
  }

  const data = doc.data!;
  const resultData = result.data;
  const duplicate = resultData && isDuplicateResult(resultData) ? resultData : null;
  const invoiceResult: InvoiceResult | null = duplicate ? duplicate.original_result : (resultData as InvoiceResult | undefined) ?? null;
  const notExtracted = result.error instanceof ApiError && result.error.status === 404;

  const tabs: { id: Tab; label: string }[] = [
    { id: "result", label: "Result" },
    { id: "review", label: invoiceResult ? `Review (${invoiceResult.review.reasons.length})` : "Review" },
    { id: "text", label: "Text" },
    { id: "history", label: "History" },
  ];

  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-slate-200 bg-white px-6 py-4">
        <Link to="/" className="mb-2 inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-700">
          <ArrowLeft className="h-3 w-3" /> Documents
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-lg font-semibold text-slate-900">{data.filename}</h1>
          <DocumentStatusBadge status={data.status} stage={data.job?.stage} />
          {invoiceResult && <ValidationBadge status={invoiceResult.status} />}
          <span className="text-xs text-slate-500">
            {data.file_type.toUpperCase()} · {formatBytes(data.file_size_bytes)}
            {data.page_count ? ` · ${data.page_count} page(s)` : ""} · uploaded {formatDate(data.created_at)}
          </span>
          <div className="ml-auto flex items-start gap-2">
            {(data.status === "completed" || data.status === "failed") && <ReprocessButton documentId={id} />}
            <DeleteDocumentButton
              id={id}
              filename={data.filename}
              disabled={data.status === "processing"}
              onDeleted={() => navigate("/", { replace: true })}
            />
          </div>
        </div>
      </div>

      <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-2">
        <div className="min-h-[24rem] border-r border-slate-200 bg-white">
          <FilePreview documentId={id} fileType={data.file_type} />
        </div>

        <div className="min-h-0 overflow-y-auto p-6">
          {data.status === "queued" || data.status === "processing" ? (
            <Progress doc={data} />
          ) : data.status === "failed" ? (
            <Card title="Processing failed">
              <ErrorBox>{data.error_message ?? "Unknown error"}</ErrorBox>
              <p className="mt-3 text-sm text-slate-600">
                Fix the file and upload it again, or reprocess if the error was temporary (e.g. the AI service was unavailable).
              </p>
            </Card>
          ) : (
            <>
              {duplicate && (
                <div className="mb-4 flex items-start gap-2 rounded-md border border-violet-200 bg-violet-50 px-3 py-2 text-sm text-violet-800">
                  <Copy className="mt-0.5 h-4 w-4 shrink-0" />
                  <div>
                    This file is an exact duplicate of an earlier upload; it was not processed again.{" "}
                    <Link to={`/documents/${duplicate.duplicate_of_document_id}`} className="font-medium underline">
                      Open the original
                    </Link>
                    . Showing the original's result.
                  </div>
                </div>
              )}

              <div className="mb-4 flex gap-1 border-b border-slate-200">
                {tabs.map((item) => (
                  <button
                    key={item.id}
                    onClick={() => setTab(item.id)}
                    className={cx(
                      "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
                      tab === item.id ? "border-indigo-600 text-indigo-700" : "border-transparent text-slate-500 hover:text-slate-700",
                    )}
                  >
                    {item.label}
                  </button>
                ))}
              </div>

              {tab === "text" ? (
                <TextPanel documentId={id} />
              ) : tab === "history" ? (
                <HistoryPanel doc={data} invoiceId={invoiceResult?.invoice_id} />
              ) : result.isLoading ? (
                <Spinner />
              ) : notExtracted ? (
                <Empty>No invoice was extracted from this document.</Empty>
              ) : result.isError ? (
                <ErrorBox error={result.error} />
              ) : !invoiceResult ? (
                <Empty>No result available.</Empty>
              ) : tab === "review" ? (
                <ReviewPanel result={invoiceResult} />
              ) : (
                <ResultView
                  result={invoiceResult}
                  documentId={id}
                  readOnly={Boolean(duplicate)}
                  initiallyEditing={params.get("edit") === "1"}
                />
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
