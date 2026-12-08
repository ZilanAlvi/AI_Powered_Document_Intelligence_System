import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, CircleSlash, Download, FileJson, Loader2, Play, Trash2, Upload, XCircle } from "lucide-react";
import { useEffect, useRef, useState, type DragEvent, type ReactNode } from "react";
import { useNavigate } from "react-router";

import { evaluationApi, useCurrentJob, useMetricsInfo, type InputsSummary } from "../api";
import { Card, ErrorBox, cx, inputClass } from "../components/ui";

const ACCEPT = ".pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.webp,.xlsx,.xls,.csv,.txt,.docx,.html";

function size(bytes: number) {
  return bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function JsonInput({ label, file, onFile, error, ok, enables, template }: {
  label: string;
  file: File | null;
  onFile: (file: File | null) => void;
  error?: string;
  ok?: string;
  enables: string[];
  template: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <div className="rounded-lg border border-slate-200 p-4">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-medium text-slate-800"><FileJson className="h-4 w-4 text-slate-500" />{label}</div>
        <a className="inline-flex items-center gap-1 text-xs text-indigo-600 hover:underline" href={`/api/evaluation/templates/${template}`}>
          <Download className="h-3.5 w-3.5" /> example {template}
        </a>
      </div>
      <div className="mt-1 text-xs text-slate-500">Optional. Enables:</div>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-xs text-slate-600">
        {enables.map((item) => <li key={item}>{item}</li>)}
      </ul>
      <div className="mt-3 flex items-center gap-2">
        <input ref={input} type="file" accept=".json,application/json" className="hidden"
               onChange={(event) => onFile(event.target.files?.[0] ?? null)} />
        <button type="button" onClick={() => input.current?.click()}
                className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50">
          {file ? "Replace" : "Choose file"}
        </button>
        {file && (
          <>
            <span className="truncate text-sm text-slate-700">{file.name}</span>
            <button type="button" className="text-slate-400 hover:text-red-600" title="Remove"
                    onClick={() => { onFile(null); if (input.current) input.current.value = ""; }}>
              <Trash2 className="h-4 w-4" />
            </button>
          </>
        )}
      </div>
      {error && <p className="mt-2 flex items-start gap-1 text-xs text-red-700"><XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{error}</p>}
      {!error && ok && <p className="mt-2 flex items-center gap-1 text-xs text-emerald-700"><CheckCircle2 className="h-3.5 w-3.5" />{ok}</p>}
    </div>
  );
}

function MetricLine({ on, label, why }: { on: boolean; label: string; why: ReactNode }) {
  return (
    <li className="flex items-start gap-2 text-sm">
      {on ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" aria-label="measured" />
          : <CircleSlash className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" aria-label="not measured" />}
      <span className={on ? "text-slate-800" : "text-slate-500"}>{label} <span className="text-xs text-slate-400">· {why}</span></span>
    </li>
  );
}

export default function NewEvaluationPage() {
  const navigate = useNavigate();
  const client = useQueryClient();
  const info = useMetricsInfo();
  const current = useCurrentJob();
  const filesInput = useRef<HTMLInputElement>(null);

  const [golden, setGolden] = useState<File | null>(null);
  const [questions, setQuestions] = useState<File | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [workers, setWorkers] = useState(4);
  const [summary, setSummary] = useState<InputsSummary | null>(null);
  const [checkError, setCheckError] = useState<{ field: "golden" | "questions" | "other"; message: string } | null>(null);
  const [checking, setChecking] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);

  const running = current.data?.status === "running" ? current.data : null;

  useEffect(() => {
    let cancelled = false;
    const form = new FormData();
    files.forEach((file) => form.append("file_names", file.name));
    if (golden) form.append("golden_dataset", golden);
    if (questions) form.append("questions", questions);
    setChecking(true);
    evaluationApi.check(form)
      .then((result) => { if (!cancelled) { setSummary(result); setCheckError(null); } })
      .catch((error: Error) => {
        if (cancelled) return;
        const message = error.message;
        setSummary(null);
        setCheckError({ field: /golden/i.test(message) ? "golden" : /question/i.test(message) ? "questions" : "other", message });
      })
      .finally(() => { if (!cancelled) setChecking(false); });
    return () => { cancelled = true; };
  }, [files, golden, questions]);

  function addFiles(list: FileList | null) {
    if (!list) return;
    const known = new Set(files.map((file) => file.name + file.size));
    setFiles([...files, ...Array.from(list).filter((file) => !known.has(file.name + file.size))]);
  }

  async function start(useBuiltin: boolean) {
    setStarting(true);
    setStartError(null);
    const form = new FormData();
    form.append("workers", String(workers));
    if (useBuiltin) {
      form.append("use_builtin", "true");
    } else {
      files.forEach((file) => form.append("files", file));
      if (golden) form.append("golden_dataset", golden);
      if (questions) form.append("questions", questions);
    }
    try {
      const job = await evaluationApi.start(form);
      client.invalidateQueries({ queryKey: ["job", "current"] });
      navigate(`/jobs/${job.id}`);
    } catch (error) {
      setStartError((error as Error).message);
    } finally {
      setStarting(false);
    }
  }

  const metrics = info.data?.metrics;
  const m = summary?.metrics;

  return (
    <div className="mx-auto max-w-5xl space-y-5 px-6 py-6">
      <header>
        <h1 className="text-xl font-semibold text-slate-900">New evaluation</h1>
        <p className="mt-1 text-sm text-slate-500">
          Your files run through the real pipeline (OCR → AI extraction → validation → search), isolated from your
          documents and removed afterwards. Add a golden dataset and questions to unlock more metrics.
        </p>
      </header>

      {running && (
        <ErrorBox>
          An evaluation is already running ({Math.round(running.percent)}%).{" "}
          <button className="font-medium underline" onClick={() => navigate(`/jobs/${running.id}`)}>Follow it</button>
        </ErrorBox>
      )}

      <Card title="1. Golden dataset and questions" subtitle="Both optional. Without them only processing metrics are measured.">
        <div className="grid gap-4 md:grid-cols-2">
          <JsonInput label="Golden dataset (labels.json)" file={golden} onFile={setGolden} template="labels.json"
                     enables={metrics?.golden_dataset ?? []}
                     error={checkError?.field === "golden" ? checkError.message : undefined}
                     ok={golden && summary ? `${summary.labeled_files} of ${summary.files} files have golden values` : undefined} />
          <JsonInput label="Questions (questions.json)" file={questions} onFile={setQuestions} template="questions.json"
                     enables={metrics?.questions ?? []}
                     error={checkError?.field === "questions" ? checkError.message : undefined}
                     ok={questions && summary ? `${summary.questions} questions read` : undefined} />
        </div>
      </Card>

      <Card title="2. Files to evaluate" subtitle="One or more invoices: PDF, images, scans, Excel, CSV, text.">
        <div
          onDragOver={(event: DragEvent) => { event.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event: DragEvent) => { event.preventDefault(); setDragging(false); addFiles(event.dataTransfer.files); }}
          onClick={() => filesInput.current?.click()}
          className={cx("flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-8 text-center",
                        dragging ? "border-indigo-400 bg-indigo-50" : "border-slate-300 hover:bg-slate-50")}
        >
          <Upload className="h-6 w-6 text-slate-400" />
          <div className="mt-2 text-sm text-slate-700">Drop files here or <span className="text-indigo-600">choose files</span></div>
          <div className="text-xs text-slate-400">The file names must match the golden dataset's "file" values.</div>
          <input ref={filesInput} type="file" multiple accept={ACCEPT} className="hidden"
                 onChange={(event) => { addFiles(event.target.files); event.target.value = ""; }} />
        </div>
        {files.length > 0 && (
          <ul className="mt-3 max-h-56 divide-y divide-slate-100 overflow-y-auto rounded-md border border-slate-200">
            {files.map((file, index) => (
              <li key={file.name + index} className="flex items-center justify-between px-3 py-1.5 text-sm">
                <span className="truncate text-slate-700">{file.name}</span>
                <span className="flex items-center gap-3 text-xs text-slate-400">
                  {size(file.size)}
                  <button type="button" title="Remove" className="hover:text-red-600"
                          onClick={() => setFiles(files.filter((_, i) => i !== index))}><Trash2 className="h-3.5 w-3.5" /></button>
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="3. What will be measured" actions={checking ? <Loader2 className="h-4 w-4 animate-spin text-slate-400" /> : null}>
        {checkError?.field === "other" && <ErrorBox>{checkError.message}</ErrorBox>}
        <ul className="grid gap-2 md:grid-cols-2">
          <MetricLine on={files.length > 0} label="Success / failure rate, processing time, throughput"
                      why={files.length ? `${files.length} file(s)` : "needs files"} />
          <MetricLine on={!!m?.extraction} label="Extraction accuracy, precision, recall, F1, hallucinations"
                      why={m?.extraction ? `${summary?.labeled_files} labeled file(s)` : "needs a golden dataset matching the files"} />
          <MetricLine on={!!m?.validation_status} label="Validation status accuracy"
                      why={m?.validation_status ? `${summary?.expected_status} file(s)` : "needs expected_status in the golden dataset"} />
          <MetricLine on={!!m?.faithfulness} label="Chat faithfulness (LLM judge)"
                      why={m?.faithfulness ? `${summary?.questions} question(s)` : "needs questions"} />
          <MetricLine on={!!m?.context_precision} label="Context precision"
                      why={m?.context_precision ? `${summary?.questions_with_relevant_files} question(s)` : "needs relevant_files in questions"} />
          <MetricLine on={!!m?.context_recall} label="Context recall"
                      why={m?.context_recall ? `${summary?.questions_with_context_facts} question(s)` : "needs context_facts in questions"} />
          <MetricLine on={!!m?.answer_correctness} label="Answer correctness, refusal accuracy"
                      why={m?.answer_correctness ? `${summary?.questions_with_expected} question(s)` : "needs expected in questions"} />
        </ul>
        {summary?.warnings.length ? (
          <ul className="mt-3 space-y-1 rounded-md bg-amber-50 p-3 text-xs text-amber-900">
            {summary.warnings.map((warning) => <li key={warning}>⚠ {warning}</li>)}
          </ul>
        ) : null}
      </Card>

      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm text-slate-600">
          Worker processes
          <select className={inputClass} value={workers} onChange={(event) => setWorkers(Number(event.target.value))}>
            {[1, 2, 3, 4, 6, 8].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <button type="button" disabled={!files.length || starting || !!running || (!!checkError && checkError.field !== "other")}
                onClick={() => start(false)}
                className="inline-flex items-center gap-2 rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50">
          {starting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />} Start evaluation
        </button>
        <button type="button" disabled={starting || !!running} onClick={() => start(true)}
                className="rounded-md border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                title="49 sample invoices with golden values and 40 questions">
          Use the built-in sample dataset
        </button>
      </div>
      {startError && <ErrorBox>{startError}</ErrorBox>}
      <p className="text-xs text-slate-500">
        Before starting, stop the main backend's worker (or run it with RUN_WORKER=false): it would take the evaluation's jobs.
        AI calls are made for every file and question.
      </p>
    </div>
  );
}
