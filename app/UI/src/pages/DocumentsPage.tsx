import { RefreshCw, RotateCcw } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { errorMessage } from "../api/client";
import { useDocuments, useJobs, useReprocess, useReprocessFailed } from "../api/hooks";
import type { DocumentRow } from "../api/types";
import DeleteDocumentButton from "../components/DeleteDocumentButton";
import UploadArea from "../components/UploadArea";
import {
  Badge,
  Button,
  Card,
  DocumentStatusBadge,
  Empty,
  ErrorBox,
  PageHeader,
  Spinner,
  ValidationBadge,
  inputClass,
} from "../components/ui";
import { formatBytes, formatMoney, timeAgo } from "../lib/format";

const PAGE_SIZE = 25;

function Stat({ label, value, tone }: { label: string; value: number | undefined; tone: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className={`mt-1 text-2xl font-semibold ${tone}`}>{value ?? "—"}</div>
    </div>
  );
}

function Row({ doc }: { doc: DocumentRow }) {
  const reprocess = useReprocess();
  const busy = doc.status === "queued" || doc.status === "processing";

  return (
    <tr className="border-t border-slate-100 hover:bg-slate-50">
      <td className="px-4 py-2.5">
        <Link to={`/documents/${doc.id}`} className="font-medium text-slate-800 hover:text-indigo-600 hover:underline">
          {doc.filename}
        </Link>
        <div className="text-xs text-slate-400">
          {doc.file_type.toUpperCase()} · {formatBytes(doc.file_size_bytes)}
          {doc.page_count ? ` · ${doc.page_count} page${doc.page_count > 1 ? "s" : ""}` : ""}
        </div>
      </td>
      <td className="px-4 py-2.5">
        {doc.duplicate_of_document_id ? (
          <Link to={`/documents/${doc.duplicate_of_document_id}`}>
            <Badge tone="violet">duplicate</Badge>
          </Link>
        ) : (
          <DocumentStatusBadge status={doc.status} />
        )}
        {doc.status === "failed" && doc.error_message && (
          <div className="mt-1 max-w-xs truncate text-xs text-red-600" title={doc.error_message}>
            {doc.error_message}
          </div>
        )}
      </td>
      <td className="px-4 py-2.5 text-sm">{doc.invoice?.invoice_number ?? "—"}</td>
      <td className="px-4 py-2.5 text-sm">{doc.invoice?.supplier_name ?? "—"}</td>
      <td className="px-4 py-2.5 text-right text-sm tabular-nums">
        {doc.invoice ? formatMoney(doc.invoice.total, doc.invoice.currency) : "—"}
      </td>
      <td className="px-4 py-2.5"><ValidationBadge status={doc.invoice?.validation_status} /></td>
      <td className="px-4 py-2.5 text-xs text-slate-500">{timeAgo(doc.created_at)}</td>
      <td className="whitespace-nowrap px-4 py-2.5 text-right">
        {!busy && !doc.duplicate_of_document_id && (
          <Button
            variant="ghost"
            title="Process this document again"
            loading={reprocess.isPending}
            onClick={() => {
              reprocess.mutate({ id: doc.id }, {
                onError: (error) => {
                  const message = errorMessage(error);
                  if (message.includes("discard_corrections")
                      && window.confirm(`${message}\n\nReprocess anyway and discard the corrections?`)) {
                    reprocess.mutate({ id: doc.id, discard: true });
                  } else if (!message.includes("discard_corrections")) {
                    window.alert(message);
                  }
                },
              });
            }}
          >
            <RotateCcw className="h-3.5 w-3.5" />
          </Button>
        )}
        <DeleteDocumentButton id={doc.id} filename={doc.filename} disabled={doc.status === "processing"} compact />
      </td>
    </tr>
  );
}

export default function DocumentsPage() {
  const [status, setStatus] = useState("");
  const [filename, setFilename] = useState("");
  const [offset, setOffset] = useState(0);

  const documents = useDocuments({ status: status || undefined, filename: filename || undefined, limit: PAGE_SIZE, offset });
  const jobs = useJobs();
  const reprocessFailed = useReprocessFailed();
  const counts = jobs.data?.counts;

  return (
    <div className="mx-auto max-w-7xl px-6 py-6">
      <PageHeader
        title="Documents"
        description="Upload invoices and follow their processing: OCR → AI extraction → validation → search indexing."
        actions={
          <Button
            onClick={() => reprocessFailed.mutate()}
            loading={reprocessFailed.isPending}
            disabled={!counts?.failed && !documents.data?.items.some((d) => d.status === "failed")}
            title="Queue every failed document again"
          >
            <RefreshCw className="h-4 w-4" /> Reprocess failed
          </Button>
        }
      />

      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Queued" value={counts?.queued} tone="text-slate-700" />
        <Stat label="Processing" value={counts?.running} tone="text-sky-600" />
        <Stat label="Succeeded" value={counts?.succeeded} tone="text-emerald-600" />
        <Stat label="Failed" value={counts?.failed} tone="text-red-600" />
      </div>

      <div className="mb-6">
        <UploadArea />
      </div>

      {reprocessFailed.data && (
        <div className="mb-3 text-sm text-slate-600">Queued {reprocessFailed.data.queued} failed document(s) again.</div>
      )}

      <Card
        title={`All documents${documents.data ? ` (${documents.data.total})` : ""}`}
        actions={
          <>
            <input
              className={`${inputClass} w-48`}
              placeholder="Filter by filename…"
              value={filename}
              onChange={(event) => { setFilename(event.target.value); setOffset(0); }}
            />
            <select
              className={`${inputClass} w-36`}
              value={status}
              onChange={(event) => { setStatus(event.target.value); setOffset(0); }}
            >
              <option value="">All statuses</option>
              <option value="queued">Queued</option>
              <option value="processing">Processing</option>
              <option value="completed">Completed</option>
              <option value="failed">Failed</option>
            </select>
          </>
        }
      >
        {documents.isLoading ? (
          <Spinner />
        ) : documents.isError ? (
          <ErrorBox error={documents.error} />
        ) : !documents.data?.items.length ? (
          <Empty>No documents yet. Upload an invoice above to get started.</Empty>
        ) : (
          <div className="-m-4 overflow-x-auto">
            <table className="w-full text-left">
              <thead className="bg-slate-50 text-xs font-medium uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-4 py-2">File</th>
                  <th className="px-4 py-2">Processing</th>
                  <th className="px-4 py-2">Invoice no.</th>
                  <th className="px-4 py-2">Supplier</th>
                  <th className="px-4 py-2 text-right">Total</th>
                  <th className="px-4 py-2">Validation</th>
                  <th className="px-4 py-2">Uploaded</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody>
                {documents.data.items.map((doc) => <Row key={doc.id} doc={doc} />)}
              </tbody>
            </table>
          </div>
        )}

        {documents.data && documents.data.total > PAGE_SIZE && (
          <div className="mt-4 flex items-center justify-end gap-2 text-sm text-slate-500">
            {offset + 1}–{Math.min(offset + PAGE_SIZE, documents.data.total)} of {documents.data.total}
            <Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</Button>
            <Button disabled={offset + PAGE_SIZE >= documents.data.total} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</Button>
          </div>
        )}
      </Card>
    </div>
  );
}
