import { NavLink, useParams } from "react-router";

import { useRun, useRuns } from "../api";
import { ErrorBox, Spinner, cx } from "../components/ui";
import { runDate } from "../lib/format";
import ChatTab from "./ChatTab";
import DocumentsTab from "./DocumentsTab";
import ExtractionTab from "./ExtractionTab";
import OverviewTab from "./OverviewTab";
import PerformanceTab from "./PerformanceTab";

const TABS = [
  { id: "overview", label: "Overview" },
  { id: "extraction", label: "Extraction" },
  { id: "documents", label: "Documents" },
  { id: "chat", label: "Chat (RAG)" },
  { id: "performance", label: "Performance" },
] as const;

export default function RunPage() {
  const { runId, tab = "overview" } = useParams();
  const run = useRun(runId);
  const runs = useRuns();

  const list = runs.data?.runs ?? [];
  const index = list.findIndex((item) => item.id === runId);
  const previous = index >= 0 ? list[index + 1] : undefined;

  if (run.isLoading) return <Spinner label="Loading the run…" />;
  if (run.isError || !run.data) {
    return <div className="p-6"><ErrorBox>{(run.error as Error)?.message ?? "Run not found."}</ErrorBox></div>;
  }

  const data = run.data;
  const first = data.rounds[0];

  return (
    <div className="mx-auto max-w-7xl px-6 py-6">
      <header className="mb-4">
        <h1 className="text-xl font-semibold text-slate-900">Evaluation run · {runDate(data.started)}</h1>
        <p className="mt-1 text-sm text-slate-500">
          {first?.outcomes.uploaded ?? "?"} files · extraction model <code className="text-slate-700">{data.model ?? "?"}</code>
          {data.rag?.judge_model && <> · judge <code className="text-slate-700">{data.rag.judge_model}</code></>}
          {" · "}rounds with {data.rounds.map((item) => item.workers).join(", ")} worker(s)
        </p>
      </header>

      <nav className="mb-5 flex gap-1 border-b border-slate-200" aria-label="Sections">
        {TABS.map((item) => (
          <NavLink
            key={item.id}
            to={`/runs/${runId}/${item.id}`}
            className={cx(
              "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
              tab === item.id ? "border-indigo-600 text-indigo-700" : "border-transparent text-slate-500 hover:text-slate-800",
            )}
          >
            {item.label}
          </NavLink>
        ))}
      </nav>

      {tab === "overview" && <OverviewTab run={data} previous={previous} />}
      {tab === "extraction" && <ExtractionTab run={data} />}
      {tab === "documents" && <DocumentsTab run={data} />}
      {tab === "chat" && <ChatTab run={data} />}
      {tab === "performance" && <PerformanceTab run={data} />}
    </div>
  );
}
