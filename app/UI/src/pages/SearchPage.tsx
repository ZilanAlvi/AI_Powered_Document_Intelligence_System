import { Search } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";

import { useSearch } from "../api/hooks";
import type { SearchMode } from "../api/types";
import SourceCard from "../components/SourceCard";
import { Button, Card, Empty, ErrorBox, PageHeader, Spinner, cx, inputClass } from "../components/ui";

const MODES: { id: SearchMode; label: string; help: string }[] = [
  { id: "hybrid", label: "Hybrid", help: "meaning + exact words (best overall)" },
  { id: "semantic", label: "Semantic", help: "by meaning, e.g. “branding work”" },
  { id: "keyword", label: "Keyword", help: "exact words; supports \"phrases\", OR, -exclude" },
];

export default function SearchPage() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const mode = (params.get("mode") as SearchMode) ?? "hybrid";
  const [draft, setDraft] = useState(q);
  const [status, setStatus] = useState("");
  const [supplier, setSupplier] = useState("");
  const [chunkType, setChunkType] = useState("");

  const filters = {
    status: status || undefined,
    supplier: supplier || undefined,
    chunk_type: chunkType || undefined,
  };
  const results = useSearch(q, mode, filters);

  function submit(event: FormEvent) {
    event.preventDefault();
    setParams({ q: draft.trim(), mode });
  }

  return (
    <div className="mx-auto max-w-5xl px-6 py-6">
      <PageHeader title="Search" description="Find passages across all processed documents, with their source." />

      <Card className="mb-5">
        <form onSubmit={submit} className="flex gap-2">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-4 w-4 text-slate-400" />
            <input
              className={`${inputClass} pl-8`}
              placeholder="e.g. website design, invoice 01234, Richard Sanchez…"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              autoFocus
            />
          </div>
          <Button variant="primary" type="submit" disabled={!draft.trim()}>Search</Button>
        </form>

        <div className="mt-3 flex flex-wrap items-center gap-3">
          <div className="inline-flex rounded-md border border-slate-300 p-0.5">
            {MODES.map((item) => (
              <button
                key={item.id}
                type="button"
                title={item.help}
                onClick={() => setParams({ q, mode: item.id })}
                className={cx(
                  "rounded px-3 py-1 text-xs font-medium",
                  mode === item.id ? "bg-indigo-600 text-white" : "text-slate-600 hover:bg-slate-100",
                )}
              >
                {item.label}
              </button>
            ))}
          </div>
          <span className="text-xs text-slate-500">{MODES.find((item) => item.id === mode)?.help}</span>

          <div className="ml-auto flex gap-2">
            <select className={`${inputClass} w-40`} value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">Any status</option>
              <option value="passed">Passed</option>
              <option value="needs_review">Needs review</option>
              <option value="failed">Failed</option>
            </select>
            <select className={`${inputClass} w-40`} value={chunkType} onChange={(e) => setChunkType(e.target.value)}>
              <option value="">Summaries + text</option>
              <option value="invoice_summary">Invoice summaries</option>
              <option value="page_text">Page text</option>
            </select>
            <input className={`${inputClass} w-40`} placeholder="Supplier…" value={supplier} onChange={(e) => setSupplier(e.target.value)} />
          </div>
        </div>
      </Card>

      {!q ? (
        <Empty>Type something to search.</Empty>
      ) : results.isLoading ? (
        <Spinner label="Searching…" />
      ) : results.isError ? (
        <ErrorBox error={results.error} />
      ) : !results.data?.results.length ? (
        <Empty>No passages match “{q}”.</Empty>
      ) : (
        <div className="space-y-3">
          <div className="text-sm text-slate-500">{results.data.count} passage(s) for “{q}”</div>
          {results.data.results.map((hit, index) => (
            <SourceCard
              key={`${hit.source.chunk_id}-${index}`}
              number={index + 1}
              source={hit.source}
              content={hit.content}
              query={q}
              score={hit.score}
              match={hit.match}
            />
          ))}
        </div>
      )}
    </div>
  );
}
