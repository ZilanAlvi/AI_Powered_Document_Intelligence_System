import { FileText } from "lucide-react";
import { Link } from "react-router";

import type { SourceInfo } from "../api/types";
import { formatMoney } from "../lib/format";
import { Highlight } from "./Highlight";
import { Badge, ValidationBadge } from "./ui";

export default function SourceCard({ number, source, content, query, score, match }: {
  number?: number;
  source: SourceInfo;
  content?: string;
  query: string;
  score?: number;
  match?: string;
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3">
      <div className="mb-1.5 flex flex-wrap items-center gap-2 text-xs">
        {number !== undefined && <span className="font-semibold text-indigo-600">[{number}]</span>}
        <Link to={`/documents/${source.document_id}`} className="inline-flex items-center gap-1 font-medium text-slate-800 hover:text-indigo-600 hover:underline">
          <FileText className="h-3.5 w-3.5" /> {source.filename}
        </Link>
        {source.page && <span className="text-slate-500">page {source.page}</span>}
        <Badge>{source.chunk_type.replace("_", " ")}</Badge>
        {source.invoice_number && <span className="text-slate-500">invoice {source.invoice_number}</span>}
        {(source.supplier || source.customer) && (
          <span className="text-slate-500">{source.supplier ?? "?"} → {source.customer ?? "?"}</span>
        )}
        {source.total !== null && <span className="text-slate-500">{formatMoney(source.total, source.currency)}</span>}
        <ValidationBadge status={source.status} />
        {match && <span className="ml-auto text-slate-400">{match}{score !== undefined ? ` · ${score}` : ""}</span>}
      </div>
      {content && (
        <p className="text-sm leading-relaxed text-slate-600">
          <Highlight text={content} query={query} />
        </p>
      )}
    </div>
  );
}
