import { BarChart3, Loader2, Plus, Terminal } from "lucide-react";
import { Navigate, NavLink, Outlet, useParams } from "react-router";

import { useCurrentJob, useRuns } from "../api";
import { ErrorBox, Spinner, cx } from "../components/ui";
import { pct, runDate } from "../lib/format";

const COMMAND = "python -m app.evaluation.server";

function RunCommand() {
  return (
    <div className="rounded-md bg-slate-800/60 px-3 py-2 text-xs text-slate-300">
      <div className="mb-1 flex items-center gap-1.5 text-slate-400"><Terminal className="h-3.5 w-3.5" /> Evaluation backend</div>
      <code className="block break-all text-[11px] text-slate-200">{COMMAND}</code>
      <div className="mt-1 text-[11px] text-slate-400">Must be running for this UI (port 8100).</div>
    </div>
  );
}

function RunningJob() {
  const job = useCurrentJob();
  if (job.data?.status !== "running") return null;
  return (
    <NavLink to={`/jobs/${job.data.id}`} className="mb-3 block rounded-md bg-sky-900/50 px-3 py-2 text-xs text-sky-100 hover:bg-sky-900">
      <div className="flex items-center gap-1.5 font-medium"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Evaluation running</div>
      <div className="mt-1 h-1.5 rounded-full bg-sky-950"><div className="h-1.5 rounded-full bg-sky-400" style={{ width: `${job.data.percent}%` }} /></div>
      <div className="mt-1 text-sky-200">{Math.round(job.data.percent)}% · {job.data.phase}</div>
    </NavLink>
  );
}

export default function Layout() {
  const runs = useRuns();
  const { runId } = useParams();

  return (
    <div className="flex h-full">
      <aside className="flex w-64 shrink-0 flex-col bg-slate-900 px-3 py-4 text-slate-200">
        <div className="mb-5 flex items-center gap-2 px-2">
          <BarChart3 className="h-5 w-5 text-indigo-300" />
          <div>
            <div className="text-sm font-semibold text-white">Evaluation</div>
            <div className="text-xs text-slate-400">Document Intelligence</div>
          </div>
        </div>

        <NavLink to="/new" className={({ isActive }) => cx(
          "mb-3 flex items-center justify-center gap-1.5 rounded-md px-3 py-2 text-sm font-medium",
          isActive ? "bg-indigo-500 text-white" : "bg-indigo-600 text-white hover:bg-indigo-500")}>
          <Plus className="h-4 w-4" /> New evaluation
        </NavLink>
        <RunningJob />

        <div className="mb-2 px-2 text-[11px] font-medium uppercase tracking-wide text-slate-500">Runs</div>
        <nav className="flex flex-1 flex-col gap-1 overflow-y-auto">
          {runs.isLoading && <div className="px-2 text-xs text-slate-400">Loading…</div>}
          {runs.isError && <div className="px-2 text-xs text-red-300">Evaluation backend not reachable</div>}
          {runs.data?.runs.map((run) => (
            <NavLink
              key={run.id}
              to={`/runs/${run.id}`}
              className={cx(
                "rounded-md px-2 py-2 text-left",
                run.id === runId ? "bg-slate-700 text-white" : "text-slate-300 hover:bg-slate-800",
              )}
            >
              <div className="text-sm">{runDate(run.started)}</div>
              <div className="mt-0.5 text-xs text-slate-400">
                {run.metrics.documents ?? "?"} files · accuracy {pct(run.metrics.field_accuracy)}
                {run.metrics.answer_correctness !== null && ` · chat ${pct(run.metrics.answer_correctness, 0)}`}
              </div>
            </NavLink>
          ))}
        </nav>

        <RunCommand />
      </aside>

      <main className="min-w-0 flex-1 overflow-y-auto">
        <Outlet />
      </main>
    </div>
  );
}

export function LatestRun() {
  const runs = useRuns();
  if (runs.isLoading) return <Spinner />;
  if (runs.isError) {
    return (
      <div className="p-6">
        <ErrorBox>
          Could not reach the evaluation backend ({(runs.error as Error).message}). Start it with{" "}
          <code>python -m app.evaluation.server</code>.
        </ErrorBox>
      </div>
    );
  }
  const latest = runs.data?.runs[0];
  if (!latest) return <Navigate to="/new" replace />;
  return <Navigate to={`/runs/${latest.id}`} replace />;
}
