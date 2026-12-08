import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Clock, Loader2, Square, XCircle } from "lucide-react";
import { useEffect } from "react";
import { Link, useParams } from "react-router";

import { evaluationApi, useJob, type Job } from "../api";
import { Card, ErrorBox, Spinner, StatusBadge, cx } from "../components/ui";
import { SegmentedBar } from "../components/viz";

const PHASES = [
  ["starting", "Starting"], ["uploading", "Uploading"], ["processing", "Processing"],
  ["chat", "Chat questions"], ["judging", "Judging"], ["writing the report", "Report"], ["done", "Done"],
] as const;

const COLORS = { completed: "#0aac23", failed: "#dc3c3d", processing: "#257de0", queued: "#cbd5e1", rejected: "#94a3b8" };

function clock(seconds: number) {
  const m = Math.floor(seconds / 60), s = Math.round(seconds % 60);
  return m ? `${m} min ${s.toString().padStart(2, "0")} s` : `${s} s`;
}

function Counter({ label, value, color, total }: { label: string; value: number; color?: string; total?: number }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-4 py-3">
      <div className="flex items-center gap-1.5 text-xs text-slate-500">
        {color && <span className="h-2.5 w-2.5 rounded-sm" style={{ background: color }} aria-hidden />}{label}
      </div>
      <div className="mt-1 text-2xl font-semibold text-slate-900">
        {value}{total !== undefined && <span className="text-base font-normal text-slate-400"> / {total}</span>}
      </div>
    </div>
  );
}

function Bar({ value, label }: { value: number; label: string }) {
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs text-slate-500"><span>{label}</span><span className="tabular-nums">{Math.round(value)}%</span></div>
      <div className="h-3 w-full rounded-full bg-[#cce3fd]" role="progressbar" aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-3 rounded-full bg-[#257de0] transition-[width] duration-700" style={{ width: `${Math.min(100, value)}%` }} />
      </div>
    </div>
  );
}

function Steps({ job }: { job: Job }) {
  const hasChat = job.chat.total > 0;
  const steps = PHASES.filter(([id]) => hasChat || (id !== "chat" && id !== "judging"));
  const index = steps.findIndex(([id]) => id === job.phase);
  return (
    <ol className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
      {steps.map(([id, label], i) => {
        const done = job.status === "done" || (index >= 0 && i < index);
        const active = job.status === "running" && i === index;
        return (
          <li key={id} className="flex items-center gap-2">
            <span className={cx("inline-flex items-center gap-1 rounded-full px-2 py-0.5 ring-1 ring-inset",
                                done ? "bg-emerald-50 text-emerald-700 ring-emerald-200"
                                  : active ? "bg-sky-50 text-sky-700 ring-sky-200" : "bg-white text-slate-400 ring-slate-200")}>
              {done ? <CheckCircle2 className="h-3 w-3" /> : active ? <Loader2 className="h-3 w-3 animate-spin" /> : null}{label}
            </span>
            {i < steps.length - 1 && <span className="text-slate-300">›</span>}
          </li>
        );
      })}
    </ol>
  );
}

export default function JobPage() {
  const { jobId } = useParams();
  const job = useJob(jobId);
  const client = useQueryClient();
  const data = job.data;

  useEffect(() => {
    if (data && data.status !== "running") {
      client.invalidateQueries({ queryKey: ["runs"] });
      client.invalidateQueries({ queryKey: ["job", "current"] });
    }
  }, [data?.status, client, data]);

  if (job.isLoading) return <Spinner label="Loading the evaluation…" />;
  if (job.isError || !data) return <div className="p-6"><ErrorBox>{(job.error as Error)?.message ?? "Evaluation not found."}</ErrorBox></div>;

  const p = data.processing;
  const done = p.completed + p.failed;
  const tone = data.status === "done" ? "good" : data.status === "running" ? "neutral" : data.status === "cancelled" ? "warning" : "critical";

  return (
    <div className="mx-auto max-w-5xl space-y-5 px-6 py-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Evaluation in progress</h1>
          <p className="mt-1 flex items-center gap-2 text-sm text-slate-500">
            <StatusBadge tone={tone}>{data.status}</StatusBadge>
            {data.files} file(s) · {data.source} · {data.workers} worker process(es) ·
            <Clock className="h-3.5 w-3.5" /> {clock(data.elapsed_seconds)}
          </p>
        </div>
        {data.status === "running" ? (
          <button type="button" onClick={() => evaluationApi.cancel(data.id).then(() => job.refetch())}
                  disabled={data.phase === "cancelling"}
                  className="inline-flex items-center gap-2 rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50">
            <Square className="h-3.5 w-3.5" /> {data.phase === "cancelling" ? "Cancelling…" : "Cancel"}
          </button>
        ) : data.run_id ? (
          <Link to={`/runs/${data.run_id}`} className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700">
            View results
          </Link>
        ) : null}
      </header>

      {data.status === "failed" && (
        <ErrorBox>
          <div className="flex items-start gap-2"><XCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <div>
              {data.problems.length ? (
                <>
                  <div className="font-medium">The evaluation could not start:</div>
                  <ul className="mt-1 list-disc pl-5">{data.problems.map((problem) => <li key={problem}>{problem}</li>)}</ul>
                </>
              ) : data.error}
            </div>
          </div>
        </ErrorBox>
      )}
      {data.status === "cancelled" && (
        <div className="flex items-center gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          <AlertTriangle className="h-4 w-4" /> Cancelled. The test documents were removed; no results were saved.
        </div>
      )}

      <Card title="Progress">
        <div className="space-y-4">
          <Steps job={data} />
          <Bar value={data.percent} label="Overall" />
        </div>
      </Card>

      <Card title="Files" subtitle="Uploaded to the evaluation's own API, then processed by the workers.">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Counter label="Uploaded" value={data.upload.uploaded} total={data.upload.total} />
          <Counter label="Rejected at upload" value={data.upload.rejected} color={COLORS.rejected} />
          <Counter label="Queued" value={p.queued} color={COLORS.queued} />
          <Counter label="Processing" value={p.processing} color={COLORS.processing} />
          <Counter label="Completed" value={p.completed} color={COLORS.completed} />
          <Counter label="Failed" value={p.failed} color={COLORS.failed} />
          <Counter label="Done" value={done} total={p.total || data.upload.total - data.upload.rejected} />
        </div>
        {p.total > 0 && (
          <div className="mt-4">
            <SegmentedBar parts={[
              { key: "completed", value: p.completed, color: COLORS.completed, label: "Completed" },
              { key: "failed", value: p.failed, color: COLORS.failed, label: "Failed" },
              { key: "processing", value: p.processing, color: COLORS.processing, label: "Processing" },
              { key: "queued", value: p.queued, color: COLORS.queued, label: "Queued" },
            ]} />
          </div>
        )}
      </Card>

      {data.chat.total > 0 && (
        <Card title="Chat questions" subtitle="Asked through the chat API, then checked by the judge model.">
          <div className="grid gap-4 md:grid-cols-2">
            <Bar value={(100 * data.chat.asked) / data.chat.total} label={`Answered ${data.chat.asked} / ${data.chat.total}`} />
            <Bar value={(100 * data.chat.judged) / data.chat.total} label={`Judged ${data.chat.judged} / ${data.chat.total}`} />
          </div>
        </Card>
      )}

      <Card title="What this run measures">
        <ul className="grid gap-1 text-sm text-slate-600 md:grid-cols-2">
          <li>✓ Processing: success / failure, time, throughput</li>
          <li>{data.inputs.metrics.extraction ? "✓" : "–"} Extraction accuracy, precision, recall ({data.inputs.labeled_files} labeled)</li>
          <li>{data.inputs.metrics.faithfulness ? "✓" : "–"} Chat faithfulness ({data.inputs.questions} questions)</li>
          <li>{data.inputs.metrics.answer_correctness ? "✓" : "–"} Answer correctness ({data.inputs.questions_with_expected} with expected)</li>
        </ul>
      </Card>
    </div>
  );
}
