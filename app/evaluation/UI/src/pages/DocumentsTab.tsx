import { ChevronDown, ChevronRight } from "lucide-react";
import { Fragment, useMemo, useState } from "react";

import type { DocumentRow, DocumentScore, Run } from "../api";
import { Card, Check, Empty, FilterRow, StatusBadge, inputClass, outcomeTone, validationTone } from "../components/ui";
import { FIELD_LABELS, FIELDS, FORMAT_LABELS, STAGES, secs, show } from "../lib/format";

function Detail({ row, score }: { row: DocumentRow; score?: DocumentScore }) {
  return (
    <div className="grid gap-4 bg-slate-50 px-4 py-3 lg:grid-cols-3">
      <div className="lg:col-span-2">
        {score ? (
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-slate-500">
              <tr><th className="pb-1.5 font-medium">Field</th><th className="pb-1.5 font-medium">Expected (printed)</th>
                  <th className="pb-1.5 font-medium">Extracted</th><th className="pb-1.5" /></tr>
            </thead>
            <tbody>
              {FIELDS.filter((name) => score.fields[name]).map((name) => {
                const field = score.fields[name];
                return (
                  <tr key={name} className={field.correct ? "" : "bg-red-50"}>
                    <td className="py-1 pr-3 text-slate-600">{FIELD_LABELS[name]}</td>
                    <td className="py-1 pr-3">{show(field.expected)}</td>
                    <td className="py-1 pr-3 font-medium">{show(field.predicted)}</td>
                    <td className="py-1"><Check ok={field.correct} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <p className="text-sm text-slate-600">
            {row.outcome === "processed" ? "Not scored (no labeled values)." : "No result: the file was not processed."}
          </p>
        )}
        {score?.line_items && (
          <p className="mt-2 text-xs text-slate-600">
            Line items: {score.line_items.correct_items} of {score.line_items.expected} correct
            ({score.line_items.predicted} extracted).
          </p>
        )}
      </div>
      <div className="space-y-2 text-xs text-slate-600">
        {row.error && <div className="rounded-md bg-red-50 p-2 text-red-800 break-words">{row.error}</div>}
        <div>Scenario: <span className="font-medium">{row.scenario?.replace("_", " ")}</span></div>
        <div>Attempts: {row.attempts ?? "–"}{row.failed_stage && ` · failed at ${row.failed_stage}`}</div>
        <div>
          {STAGES.map((stage) => row[`${stage}_seconds`] !== undefined && (
            <span key={stage} className="mr-3 inline-block">{stage} {secs(row[`${stage}_seconds`] as number)}</span>
          ))}
        </div>
        <div>Upload → done: {secs(row.latency_seconds)}</div>
      </div>
    </div>
  );
}

export default function DocumentsTab({ run }: { run: Run }) {
  const first = run.rounds[0];
  const scores = useMemo(() => new Map(first.scores.map((score) => [score.file, score])), [first]);
  const [format, setFormat] = useState("");
  const [only, setOnly] = useState("");
  const [open, setOpen] = useState<string | null>(null);

  const formats = [...new Set(first.rows.map((row) => row.format).filter(Boolean))] as string[];
  const rows = first.rows.filter((row) =>
    (!format || row.format === format)
    && (!only
        || (only === "problems" && ((row.expected_outcome ? row.outcome !== row.expected_outcome : row.outcome !== "processed")
                                    || row.wrong_fields))
        || (only === "failed" && row.outcome !== "processed")
        || (only === "wrong" && row.wrong_fields)),
  );

  return (
    <Card title={`Documents (${rows.length} of ${first.rows.length})`} subtitle="First round. Click a row for expected vs extracted values.">
      <FilterRow>
        <select className={inputClass} value={format} onChange={(event) => setFormat(event.target.value)} aria-label="Format">
          <option value="">All formats</option>
          {formats.map((item) => <option key={item} value={item}>{FORMAT_LABELS[item] ?? item}</option>)}
        </select>
        <select className={inputClass} value={only} onChange={(event) => setOnly(event.target.value)} aria-label="Show">
          <option value="">All files</option>
          <option value="problems">Only problems</option>
          <option value="wrong">Wrong fields</option>
          <option value="failed">Not processed</option>
        </select>
      </FilterRow>

      {rows.length === 0 ? <Empty>No files match.</Empty> : (
        <div className="-mx-4 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs font-medium uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-2">File</th><th className="px-4 py-2">Outcome</th><th className="px-4 py-2">Validation</th>
                <th className="px-4 py-2 text-right">Fields</th><th className="px-4 py-2">Wrong</th>
                <th className="px-4 py-2 text-right">Line items</th><th className="px-4 py-2 text-right">Time</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const isOpen = open === row.file;
                return (
                  <Fragment key={row.file}>
                    <tr className="cursor-pointer border-t border-slate-100 hover:bg-slate-50" onClick={() => setOpen(isOpen ? null : row.file)}
                        tabIndex={0} onKeyDown={(event) => event.key === "Enter" && setOpen(isOpen ? null : row.file)}>
                      <td className="px-4 py-2">
                        <div className="flex items-center gap-1.5">
                          {isOpen ? <ChevronDown className="h-3.5 w-3.5 text-slate-400" /> : <ChevronRight className="h-3.5 w-3.5 text-slate-400" />}
                          <span className="font-medium text-slate-800">{row.file.replace("evaltest_", "")}</span>
                        </div>
                        <div className="ml-5 text-xs text-slate-400">{FORMAT_LABELS[row.format ?? ""] ?? row.format} · {row.variant?.replace("_", " ")}</div>
                      </td>
                      <td className="px-4 py-2">
                        <StatusBadge tone={outcomeTone(row.outcome, row.expected_outcome)}>{row.outcome}</StatusBadge>
                        {row.expected_outcome && row.outcome !== row.expected_outcome && <div className="mt-0.5 text-xs text-slate-500">expected {row.expected_outcome}</div>}
                        {!row.expected_outcome && <div className="mt-0.5 text-xs text-slate-400">no golden values</div>}
                      </td>
                      <td className="px-4 py-2">{row.status ? <StatusBadge tone={validationTone(row.status)}>{row.status}</StatusBadge> : "–"}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{row.fields_correct ?? "–"}</td>
                      <td className="max-w-[14rem] truncate px-4 py-2 text-xs text-red-700" title={row.wrong_fields}>
                        {row.wrong_fields ? row.wrong_fields.split(", ").map((name) => FIELD_LABELS[name] ?? name).join(", ") : ""}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums">{row.line_items_correct ?? "–"}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{secs(row.processing_seconds)}</td>
                    </tr>
                    {isOpen && <tr><td colSpan={7}><Detail row={row} score={scores.get(row.file)} /></td></tr>}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
