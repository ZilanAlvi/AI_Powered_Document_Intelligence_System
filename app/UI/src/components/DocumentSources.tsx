import { ChevronDown, ChevronRight, FileText } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import type { AnswerSource, SourceInfo } from "../api/types";
import { formatMoney } from "../lib/format";
import { ValidationBadge } from "./ui";

const KIND_ORDER = ["invoice_summary", "validation_result", "page_text"];
const KIND_LABELS: Record<string, string> = {
  invoice_summary: "Extracted values",
  validation_result: "Validation result",
  page_text: "Original page text",
};

interface Group {
  key: string;
  documentId?: string;
  filename: string;
  info?: SourceInfo;
  passages: AnswerSource[];
}

function kindOf(source: AnswerSource): string {
  return source.source?.chunk_type ?? source.chunk_type ?? "";
}

export function groupByDocument(sources: AnswerSource[]): Group[] {
  const groups = new Map<string, Group>();
  for (const source of sources) {
    const documentId = source.source?.document_id ?? source.document_id;
    const filename = source.source?.filename ?? source.filename ?? source.label;
    const key = documentId ?? filename;
    const group = groups.get(key) ?? { key, documentId, filename, passages: [] };
    if (source.source && (!group.info || kindOf(source) === "validation_result")) group.info = source.source;
    group.passages.push(source);
    groups.set(key, group);
  }
  for (const group of groups.values()) {
    group.passages.sort((a, b) =>
      (KIND_ORDER.indexOf(kindOf(a)) + 1 || 99) - (KIND_ORDER.indexOf(kindOf(b)) + 1 || 99) || a.number - b.number);
  }
  return [...groups.values()];
}

function Passage({ source }: { source: AnswerSource }) {
  const [open, setOpen] = useState(false);
  const kind = kindOf(source);
  const page = source.source?.page ?? source.page;
  const content = source.content?.trim();

  return (
    <div className="border-t border-slate-100 pt-1.5 first:border-t-0 first:pt-0">
      <button
        type="button"
        className="flex w-full items-center gap-1.5 text-left text-xs text-slate-600 hover:text-slate-900 disabled:cursor-default"
        onClick={() => setOpen(!open)}
        disabled={!content}
      >
        {content ? (open ? <ChevronDown className="h-3 w-3 shrink-0" /> : <ChevronRight className="h-3 w-3 shrink-0" />) : <span className="w-3 shrink-0" />}
        <span className="shrink-0 font-semibold text-indigo-600">[{source.number}]</span>
        <span className="shrink-0 whitespace-nowrap font-medium">{KIND_LABELS[kind] ?? kind.replace(/_/g, " ")}</span>
        {page && <span className="shrink-0 whitespace-nowrap text-slate-400">page {page}</span>}
        {!open && content && <span className="min-w-0 truncate text-slate-400">{content.replace(/\s+/g, " ")}</span>}
      </button>
      {open && content && (
        <p className="mt-1 whitespace-pre-line pl-5 text-sm leading-relaxed text-slate-600">{content}</p>
      )}
    </div>
  );
}

export default function DocumentSources({ sources }: { sources: AnswerSource[] }) {
  return (
    <div className="space-y-2">
      {groupByDocument(sources).map((group) => {
        const info = group.info;
        return (
          <div key={group.key} className="rounded-lg border border-slate-200 bg-white p-3">
            <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
              {group.documentId ? (
                <Link to={`/documents/${group.documentId}`} className="inline-flex items-center gap-1 font-medium text-slate-800 hover:text-indigo-600 hover:underline">
                  <FileText className="h-3.5 w-3.5" /> {group.filename}
                </Link>
              ) : (
                <span className="inline-flex items-center gap-1 font-medium text-slate-800"><FileText className="h-3.5 w-3.5" /> {group.filename}</span>
              )}
              {(info?.invoice_number ?? group.passages[0]?.invoice_number) && (
                <span className="text-slate-500">invoice {info?.invoice_number ?? group.passages[0]?.invoice_number}</span>
              )}
              {(info?.supplier || info?.customer) && (
                <span className="text-slate-500">{info.supplier ?? "?"} → {info.customer ?? "?"}</span>
              )}
              {info?.total != null && <span className="text-slate-500">{formatMoney(info.total, info.currency)}</span>}
              <ValidationBadge status={info?.status ?? group.passages[0]?.status} />
              <span className="ml-auto text-slate-400">{group.passages.length} passage{group.passages.length > 1 ? "s" : ""}</span>
            </div>
            <div className="space-y-1.5">
              {group.passages.map((source) => <Passage key={source.number} source={source} />)}
            </div>
          </div>
        );
      })}
    </div>
  );
}
