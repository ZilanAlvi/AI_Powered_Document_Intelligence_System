import { AlertTriangle, CheckCircle2 } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import type { Headline, Run, RunSummary } from "../api";
import { Card } from "../components/ui";
import { SegmentedBar, StatTile } from "../components/viz";
import { pct, secs } from "../lib/format";

const points = (delta: number) => `${delta > 0 ? "+" : ""}${(delta * 100).toFixed(1)} pts`;
const seconds = (delta: number) => `${delta > 0 ? "+" : ""}${delta.toFixed(1)}s`;
const perMinute = (delta: number) => `${delta > 0 ? "+" : ""}${delta.toFixed(1)}/min`;

function diff(current: Headline, previous: Headline | undefined, key: keyof Headline) {
  const a = current[key], b = previous?.[key];
  return typeof a === "number" && typeof b === "number" ? a - b : null;
}

function NotMeasured({ title, needs }: { title: string; needs: string }) {
  return (
    <div className="rounded-lg border border-dashed border-slate-300 bg-white px-4 py-3 text-sm text-slate-500">
      <span className="font-medium text-slate-700">{title}</span>: not measured in this run. Upload {needs} with the
      files on the <Link to="/new" className="text-indigo-600 hover:underline">New evaluation</Link> page.
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</h2>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-5">{children}</div>
    </div>
  );
}

export default function OverviewTab({ run, previous }: { run: Run; previous?: RunSummary }) {
  const { runId } = useParams();
  const first = run.rounds[0];
  const rag = run.rag;
  const ex = first.extraction;
  const prev = previous?.metrics;

  const current: Headline = {
    documents: first.outcomes.uploaded,
    workers: run.rounds.map((item) => item.workers),
    field_accuracy: first.field_accuracy._overall?.accuracy ?? null,
    precision: ex?.precision.overall.precision ?? null,
    recall: ex?.recall.overall.recall ?? null,
    f1: ex?.f1 ?? null,
    hallucination_rate: ex?.faithfulness.hallucination_rate ?? null,
    success_rate: first.outcomes.success_rate,
    failure_rate: first.outcomes.failure_rate,
    status_accuracy: first.status_accuracy,
    processing_median: first.timing.processing?.median ?? null,
    throughput: Math.max(...run.rounds.map((item) => item.throughput.documents_per_minute ?? 0)),
    context_precision: rag?.context_precision.context_precision ?? null,
    context_recall: rag?.context_recall.context_recall ?? null,
    faithfulness: rag?.faithfulness.faithfulness ?? null,
    answer_correctness: rag?.correctness.accuracy ?? null,
  };

  const hasLabels = run.inputs?.golden_dataset ?? first.scores.length > 0;

  const tile = (label: string, key: keyof Headline, opts: { upIsGood?: boolean; hint?: string } = {}) => (
    <StatTile label={label} value={pct(current[key] as number | null)} delta={diff(current, prev, key)}
              deltaFormat={points} upIsGood={opts.upIsGood ?? true} hint={opts.hint} />
  );

  const unexpected = first.rows.filter((row) => row.expected_outcome && row.outcome !== row.expected_outcome);
  const wrongDocs = first.rows.filter((row) => row.wrong_fields);
  const invented = ex?.faithfulness.examples ?? [];
  const wrongAnswers = rag?.rows.filter((row) => row.correctness && !row.correctness.correct) ?? [];
  const unfaithful = rag?.rows.filter((row) => (row.faithfulness?.faithfulness ?? 1) < 1) ?? [];

  const findings: { ok: boolean; text: ReactNode; to: string }[] = [
    { ok: unexpected.length === 0, to: "performance",
      text: unexpected.length ? `${unexpected.length} file(s) did not end as expected (${unexpected.map((row) => row.file.replace("evaltest_", "")).slice(0, 3).join(", ")}${unexpected.length > 3 ? "…" : ""})`
                              : "Every file ended as expected (processed, failed or rejected)" },
    { ok: wrongDocs.length === 0, to: "documents",
      text: wrongDocs.length ? `${wrongDocs.length} document(s) have at least one wrong field` : "No document has a wrong field" },
    { ok: invented.length === 0, to: "extraction",
      text: invented.length ? `${invented.length} invented value(s): ${invented.slice(0, 3).map((item) => `${item.field} on ${item.file.replace("evaltest_", "")}`).join(", ")}`
                            : "No invented values (fields the documents do not have stayed empty)" },
  ];
  if (rag) {
    findings.push(
      { ok: wrongAnswers.length === 0, to: "chat",
        text: wrongAnswers.length ? `${wrongAnswers.length} of ${rag.questions} chat answers are wrong` : `All ${rag.questions} chat answers are correct` },
      { ok: unfaithful.length === 0, to: "chat",
        text: unfaithful.length ? `${unfaithful.length} chat answer(s) contain claims the passages do not support` : "Every chat claim is supported by the retrieved passages" },
    );
  }

  const o = first.outcomes;

  return (
    <div className="space-y-6">
      {hasLabels ? (
        <Section title="Extraction">
          {tile("Field accuracy", "field_accuracy", { hint: "Scored fields extracted correctly" })}
          {tile("Precision", "precision", { hint: "Extracted values that are correct" })}
          {tile("Recall", "recall", { hint: "Printed values that were extracted correctly" })}
          {tile("F1", "f1")}
          {tile("Hallucination rate", "hallucination_rate", { upIsGood: false, hint: "Values returned for fields the document does not have" })}
        </Section>
      ) : (
        <NotMeasured title="Extraction accuracy, precision, recall, F1, hallucinations"
                     needs="a golden dataset (labels.json) with the correct values of the files" />
      )}

      <Section title="Processing">
        {tile("Success rate", "success_rate", { hint: "Accepted files processed to a result" })}
        {tile("Failure rate", "failure_rate", { upIsGood: false })}
        {tile("Validation status correct", "status_accuracy", { hint: "PASSED / NEEDS REVIEW / FAILED as labeled" })}
        <StatTile label="Processing time (median)" value={secs(current.processing_median)}
                  delta={diff(current, prev, "processing_median")} deltaFormat={seconds} upIsGood={false} />
        <StatTile label="Best throughput" value={`${current.throughput?.toFixed(1) ?? "–"}/min`}
                  delta={diff(current, prev, "throughput")} deltaFormat={perMinute} hint="Documents per minute, best worker count" />
      </Section>

      {!rag && (
        <NotMeasured title="Chat faithfulness, context precision / recall, answer correctness"
                     needs="a questions file (questions.json)" />
      )}
      {rag && (
        <Section title={`Chat (RAG) · ${rag.questions} questions`}>
          {tile("Context precision", "context_precision", { hint: "Retrieved passages from the right document, rank-weighted" })}
          {tile("Context recall", "context_recall", { hint: "Needed facts present in the retrieved passages" })}
          {tile("Faithfulness", "faithfulness", { hint: "Answer claims supported by the passages (LLM judge)" })}
          {tile("Answer correctness", "answer_correctness", { hint: "Expected value present in the answer" })}
          <StatTile label="Refusal accuracy" value={pct(rag.correctness.refusal_accuracy)}
                    hint="Says 'not found' instead of inventing an answer" />
        </Section>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="What needs attention">
          <ul className="space-y-2.5">
            {findings.map((finding, index) => (
              <li key={index} className="flex items-start gap-2 text-sm">
                {finding.ok
                  ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" aria-label="OK" />
                  : <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" aria-label="Needs attention" />}
                <span className="text-slate-700">
                  {finding.text}{" "}
                  {!finding.ok && <Link to={`/runs/${runId}/${finding.to}`} className="text-indigo-600 hover:underline">details</Link>}
                </span>
              </li>
            ))}
          </ul>
        </Card>

        <Card title="Files in this run" subtitle={`${o.uploaded} uploaded`}>
          <SegmentedBar parts={[
            { key: "processed", value: o.processed, color: "#257de0", label: "Processed" },
            { key: "failed", value: o.failed, color: "#f47230", label: "Failed" },
            { key: "rejected", value: o.rejected_at_upload, color: "#94a3b8", label: "Rejected at upload" },
          ]} />
          <dl className="mt-4 grid grid-cols-3 gap-3 text-sm">
            {[["#257de0", "Processed", o.processed], ["#f47230", "Failed", o.failed], ["#94a3b8", "Rejected at upload", o.rejected_at_upload]].map(([color, label, value]) => (
              <div key={label as string}>
                <dt className="flex items-center gap-1.5 text-xs text-slate-500">
                  <span className="h-2.5 w-2.5 rounded-sm" style={{ background: color as string }} aria-hidden />{label}
                </dt>
                <dd className="mt-0.5 text-lg font-semibold text-slate-900">{value}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-3 text-xs text-slate-500">
            {o.valid_invoices} valid invoices, {pct(o.valid_invoice_success_rate)} processed · {o.retried_documents} needed a retry ·
            outcome as expected for {pct(o.expected_outcome_match)} (broken files should fail or be rejected).
          </p>
        </Card>
      </div>
    </div>
  );
}
