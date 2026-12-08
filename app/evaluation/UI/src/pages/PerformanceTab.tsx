import type { Round, Run } from "../api";
import { Card, Empty, StatusBadge, outcomeTone } from "../components/ui";
import { Columns, MeterList, PairedMeters } from "../components/viz";
import { FORMAT_LABELS, STAGES, pct, secs } from "../lib/format";

function agreement(first: Round, other: Round): number | null {
  const base = new Map(first.scores.map((score) => [score.file, score]));
  let same = 0, total = 0;
  for (const score of other.scores) {
    const reference = base.get(score.file);
    if (!reference) continue;
    for (const [name, field] of Object.entries(score.fields)) {
      if (!reference.fields[name]) continue;
      total += 1;
      if (reference.fields[name].correct === field.correct) same += 1;
    }
  }
  return total ? same / total : null;
}

const STAGE_LABELS: Record<string, string> = {
  ingestion: "Reading / OCR", extraction: "AI extraction", validation: "Validation", storage: "Saving",
  indexing: "Search indexing", processing: "Whole pipeline", latency_upload_to_done: "Upload → done",
};

export default function PerformanceTab({ run }: { run: Run }) {
  const first = run.rounds[0];
  const stages = [...STAGES, "processing", "latency_upload_to_done"].filter((stage) => first.timing[stage]);
  const slowest = Math.max(...stages.map((stage) => first.timing[stage]?.p95 ?? 0), 1);
  const formatMax = Math.max(...Object.values(first.timing_by_format).map((stats) => stats?.median ?? 0), 1);
  const problems = first.rows.filter((row) => row.outcome !== "processed"
    || (row.expected_outcome && row.outcome !== row.expected_outcome));

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Time per stage" subtitle={`Successful documents, first round (${first.workers} worker). Bars share one scale.`}>
          <PairedMeters a="Median" b="95th percentile" labelWidth="9.5rem"
            items={stages.map((stage) => {
              const stats = first.timing[stage]!;
              return {
                key: stage, label: STAGE_LABELS[stage] ?? stage,
                a: { value: stats.median / slowest, text: secs(stats.median), detail: `Median ${secs(stats.median)} · mean ${secs(stats.mean)}` },
                b: { value: stats.p95 / slowest, text: secs(stats.p95), detail: `p95 ${secs(stats.p95)} · max ${secs(stats.max)} · ${stats.count} documents` },
              };
            })} />
        </Card>

        <Card title="Throughput under bulk upload" subtitle="All files uploaded in one request; documents per minute by number of worker processes.">
          <Columns unit="worker processes" items={run.rounds.map((item) => ({
            key: String(item.workers), label: `${item.workers}`,
            value: item.throughput.documents_per_minute, text: `${item.throughput.documents_per_minute ?? "–"}/min`,
            detail: `${item.workers} worker(s): ${item.throughput.documents} documents in ${secs(item.throughput.processing_span_seconds)}`,
          }))} />
        </Card>
      </div>

      <Card title="Rounds compared" subtitle="Agreement: how often a field was right/wrong in the same way as in round 1 (the AI is not fully deterministic).">
        <div className="-mx-4 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs font-medium uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-2">Workers</th><th className="px-4 py-2 text-right">Documents</th>
                <th className="px-4 py-2 text-right">Upload request</th><th className="px-4 py-2 text-right">Processing span</th>
                <th className="px-4 py-2 text-right">Docs / min</th><th className="px-4 py-2 text-right">Median latency</th>
                <th className="px-4 py-2 text-right">p95 latency</th><th className="px-4 py-2 text-right">Failed</th>
                <th className="px-4 py-2 text-right">Field accuracy</th><th className="px-4 py-2 text-right">Agreement</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {run.rounds.map((item, index) => (
                <tr key={item.workers} className="border-t border-slate-100">
                  <td className="px-4 py-2 font-medium">{item.workers}</td>
                  <td className="px-4 py-2 text-right">{item.throughput.documents}</td>
                  <td className="px-4 py-2 text-right">{secs(item.throughput.upload_seconds)}</td>
                  <td className="px-4 py-2 text-right">{secs(item.throughput.processing_span_seconds)}</td>
                  <td className="px-4 py-2 text-right font-medium">{item.throughput.documents_per_minute ?? "–"}</td>
                  <td className="px-4 py-2 text-right">{secs(item.timing.latency_upload_to_done?.median)}</td>
                  <td className="px-4 py-2 text-right">{secs(item.timing.latency_upload_to_done?.p95)}</td>
                  <td className="px-4 py-2 text-right">{item.outcomes.failed}</td>
                  <td className="px-4 py-2 text-right">{pct(item.field_accuracy._overall?.accuracy)}</td>
                  <td className="px-4 py-2 text-right">{index === 0 ? "–" : pct(agreement(first, item))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-xs text-slate-500">
          Upload → done latency includes waiting in the queue. If it grows much faster than the processing time when files
          pile up, the queue is the bottleneck; if processing time dominates, more workers or a higher AI quota help.
        </p>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Processing time by format" subtitle="Median per document, first round.">
          <MeterList items={Object.entries(first.timing_by_format).filter(([, stats]) => stats).map(([format, stats]) => ({
            key: format, label: FORMAT_LABELS[format] ?? format, value: stats!.median / formatMax, text: secs(stats!.median),
            detail: `Median ${secs(stats!.median)} · p95 ${secs(stats!.p95)} · ${stats!.count} documents`,
          }))} />
        </Card>

        <Card title="Failures and rejections" subtitle="Broken files are expected to fail or be rejected.">
          {problems.length === 0 ? <Empty>Every file was processed.</Empty> : (
            <ul className="space-y-2">
              {problems.map((row) => (
                <li key={row.file} className="text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-slate-800">{row.file.replace("evaltest_", "")}</span>
                    <StatusBadge tone={outcomeTone(row.outcome, row.expected_outcome)}>{row.outcome}</StatusBadge>
                    {!row.expected_outcome ? null : row.outcome === row.expected_outcome
                      ? <span className="text-xs text-slate-500">as expected</span>
                      : <span className="text-xs text-red-700">expected {row.expected_outcome}</span>}
                    {row.failed_stage && <span className="text-xs text-slate-500">at {row.failed_stage}</span>}
                    {row.attempts && row.attempts > 1 && <span className="text-xs text-slate-500">{row.attempts} attempts</span>}
                  </div>
                  {row.error && <div className="mt-0.5 truncate text-xs text-slate-500" title={row.error}>{row.error}</div>}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
