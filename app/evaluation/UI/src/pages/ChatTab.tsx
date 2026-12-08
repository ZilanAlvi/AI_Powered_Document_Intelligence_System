import { ChevronDown, ChevronRight, CircleDot, Circle } from "lucide-react";
import { useState } from "react";

import type { QuestionRow, Run } from "../api";
import { Card, Check, Empty, FilterRow, inputClass } from "../components/ui";
import { MeterList } from "../components/viz";
import { QUESTION_TYPES, factText, pct, secs } from "../lib/format";

function expectedFacts(row: QuestionRow) {
  if (row.expected) return row.expected;
  if (row.correctness?.kind === "not_found") return [{ type: "not_found" as const }];
  return row.correctness?.detail?.map((item) => item.fact) ?? [];
}

function Question({ row }: { row: QuestionRow }) {
  const [open, setOpen] = useState(false);
  const faith = row.faithfulness?.faithfulness;
  const cp = row.context_precision, cr = row.context_recall;

  return (
    <div className="border-t border-slate-100">
      <button type="button" onClick={() => setOpen(!open)}
              className="grid w-full grid-cols-[1.25rem_1fr_auto] items-start gap-2 px-4 py-2.5 text-left hover:bg-slate-50">
        {open ? <ChevronDown className="mt-0.5 h-4 w-4 text-slate-400" /> : <ChevronRight className="mt-0.5 h-4 w-4 text-slate-400" />}
        <div className="min-w-0">
          <div className="text-sm font-medium text-slate-800">{row.question}</div>
          <div className="mt-0.5 truncate text-xs text-slate-500">{row.error ? `Error: ${row.error}` : row.answer}</div>
        </div>
        <div className="flex items-center gap-3 text-xs tabular-nums text-slate-600">
          {row.correctness
            ? <Check ok={row.correctness.correct} label={row.correctness.correct ? "correct" : "wrong"} />
            : <span className="text-slate-400">not scored</span>}
          <span title={row.faithfulness?.error ?? "Faithfulness (judge)"}>
            {row.faithfulness?.error ? <span className="text-amber-700">judge unavailable</span>
              : <>faithful {faith === null || faith === undefined ? "–" : pct(faith, 0)}</>}
          </span>
          <span title="Context precision / recall" className="hidden sm:inline">
            P {cp ? pct(cp.average_precision, 0) : "–"} · R {cr ? pct(cr.context_recall, 0) : "–"}
          </span>
        </div>
      </button>

      {open && (
        <div className="grid gap-4 bg-slate-50 px-4 pb-4 pt-2 lg:grid-cols-2">
          <div className="space-y-3">
            <div>
              <div className="mb-1 text-xs font-medium text-slate-500">
                Answer · {secs(row.seconds)} · {row.answer_source ?? ""}
                {row.model && <> · <span className={row.model.startsWith("fallback:") ? "text-amber-700" : ""}>
                  {row.model.startsWith("fallback:") ? `fallback model ${row.model.slice(9)}` : row.model}</span></>}
                {(row.attempts ?? 1) > 1 && ` · ${row.attempts} tries (rate limit)`}
              </div>
              <p className="whitespace-pre-wrap rounded-md bg-white p-2.5 text-sm text-slate-800 ring-1 ring-slate-200">{row.answer || row.error}</p>
            </div>
            <div>
              <div className="mb-1 text-xs font-medium text-slate-500">Expected answer</div>
              {!row.correctness ? <p className="text-sm text-slate-500">None given (answer correctness not scored).</p> : (
              <ul className="space-y-1 text-sm">
                {expectedFacts(row).map((fact, index) => {
                  const found = row.correctness?.detail?.[index]?.found ?? row.correctness?.correct ?? false;
                  return <li key={index} className="flex items-center gap-2"><Check ok={found} /> {factText(fact)}</li>;
                })}
              </ul>
              )}
              {row.correctness?.stated_forbidden_values?.length ? (
                <p className="mt-1 text-xs text-red-700">Stated an invented value: {row.correctness?.stated_forbidden_values?.join(", ")}</p>
              ) : null}
            </div>
          </div>

          <div className="space-y-3">
            <div>
              <div className="mb-1 text-xs font-medium text-slate-500">
                Retrieved passages (in rank order){cp && ` · context precision ${pct(cp.average_precision, 0)}`}
              </div>
              {row.retrieved_files.length === 0 ? <p className="text-sm text-slate-500">None</p> : (
                <ol className="space-y-0.5 text-sm">
                  {row.retrieved_files.map((file, index) => {
                    const relevant = row.relevant_files.includes(file ?? "");
                    return (
                      <li key={index} className="flex items-center gap-2">
                        <span className="w-4 text-right text-xs text-slate-400">{index + 1}</span>
                        {relevant ? <CircleDot className="h-3.5 w-3.5 text-emerald-600" aria-label="relevant" />
                                  : <Circle className="h-3.5 w-3.5 text-slate-400" aria-label="not relevant" />}
                        <span className={relevant ? "text-slate-800" : "text-slate-500"}>{file?.replace("evaltest_", "") ?? "?"}</span>
                        <span className="text-xs text-slate-400">{relevant ? "relevant" : row.relevant_files.length ? "other document" : ""}</span>
                      </li>
                    );
                  })}
                </ol>
              )}
              {cr && (
                <div className="mt-2 text-xs text-slate-600">
                  Needed facts in the passages (context recall {pct(cr.context_recall, 0)}):{" "}
                  {cr.detail.map((item, index) => (
                    <span key={index} className="mr-2 inline-flex items-center gap-1">
                      <Check ok={item.found} /> {factText(item.fact)}{item.rank ? ` (passage ${item.rank})` : ""}
                    </span>
                  ))}
                </div>
              )}
            </div>

            <div>
              <div className="mb-1 text-xs font-medium text-slate-500">
                Judge's verdict per claim{row.faithfulness?.total ? ` · ${row.faithfulness.supported} of ${row.faithfulness.total} supported` : ""}
                {row.faithfulness?.judge_model && ` · judged by ${row.faithfulness.judge_model.replace("fallback:", "")}`}
              </div>
              {row.faithfulness?.error && <p className="text-xs text-red-700">{row.faithfulness.error}</p>}
              {!row.faithfulness?.claims.length ? (
                <p className="text-sm text-slate-500">{row.faithfulness?.note === "no factual claims" ? "No factual claims (not scored)." : "Not judged."}</p>
              ) : (
                <ul className="space-y-1.5">
                  {row.faithfulness.claims.map((claim, index) => (
                    <li key={index} className="rounded-md bg-white p-2 text-sm ring-1 ring-slate-200">
                      <div className="flex items-start gap-2">
                        <span className="mt-0.5"><Check ok={claim.supported} /></span>
                        <div>
                          <div className="text-slate-800">{claim.claim}</div>
                          {claim.quote && <div className="mt-0.5 text-xs text-slate-500">“{claim.quote}”</div>}
                          {!claim.supported && claim.reason && <div className="mt-0.5 text-xs text-red-700">{claim.reason}</div>}
                        </div>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default function ChatTab({ run }: { run: Run }) {
  const rag = run.rag;
  const [type, setType] = useState("");
  const [only, setOnly] = useState(false);

  if (!rag) {
    return (
      <Card><Empty>
        Chat metrics need a <b>questions file</b> (questions.json). Faithfulness needs only the questions; context
        precision needs relevant_files, context recall needs context_facts and answer correctness needs expected.
        Upload one with the files on the New evaluation page.
      </Empty></Card>
    );
  }

  const rows = rag.rows.filter((row) =>
    (!type || row.type === type)
    && (!only || (row.correctness && !row.correctness.correct) || (row.faithfulness?.faithfulness ?? 1) < 1));

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Chat scores" subtitle={`${rag.questions} labeled questions through POST /ask · answers by ${rag.answer_model}, judged by ${rag.judge_model ?? "–"}`}>
          <MeterList labelWidth="10rem" items={[
            { key: "cp", label: "Context precision", value: rag.context_precision.context_precision, text: pct(rag.context_precision.context_precision),
              detail: "Retrieved passages from the right document, rank-weighted (code)" },
            { key: "cr", label: "Context recall", value: rag.context_recall.context_recall, text: pct(rag.context_recall.context_recall),
              detail: `${rag.context_recall.facts_found ?? "?"} of ${rag.context_recall.facts ?? "?"} needed facts were in the passages (code)` },
            { key: "f", label: "Faithfulness", value: rag.faithfulness.faithfulness, text: pct(rag.faithfulness.faithfulness),
              detail: `${rag.faithfulness.unsupported_claims ?? "?"} unsupported of ${rag.faithfulness.claims ?? "?"} claims (LLM judge)` },
            { key: "c", label: "Answer correctness", value: rag.correctness.accuracy, text: pct(rag.correctness.accuracy),
              detail: "Expected value present in the answer (code)" },
            { key: "r", label: "Refusal accuracy", value: rag.correctness.refusal_accuracy ?? null, text: pct(rag.correctness.refusal_accuracy),
              detail: `Says "not found" instead of inventing, on ${rag.correctness.not_found_questions ?? 0} questions` },
          ]} />
          <p className="mt-3 text-xs text-slate-500">
            Answer time median {secs(rag.answer_seconds?.median)}, p95 {secs(rag.answer_seconds?.p95)} · {rag.errors} request error(s)
            {rag.answered_by_fallback ? ` · ${rag.answered_by_fallback} answered by the fallback model` : ""}
            {rag.retried ? ` · ${rag.retried} retried after a rate limit` : ""}.
          </p>
        </Card>

        <Card title="By question type">
          <div className="-mx-4 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-slate-500">
                <tr><th className="px-4 pb-2 font-medium">Type</th><th className="px-2 pb-2 text-right font-medium">Qs</th>
                    <th className="px-2 pb-2 text-right font-medium">Precision</th><th className="px-2 pb-2 text-right font-medium">Recall</th>
                    <th className="px-2 pb-2 text-right font-medium">Faithful</th><th className="px-4 pb-2 text-right font-medium">Correct</th></tr>
              </thead>
              <tbody className="tabular-nums">
                {Object.entries(rag.by_type).map(([kind, item]) => (
                  <tr key={kind} className="border-t border-slate-100">
                    <td className="px-4 py-1.5 text-slate-700">{QUESTION_TYPES[kind] ?? kind}</td>
                    <td className="px-2 py-1.5 text-right">{item.questions}</td>
                    <td className="px-2 py-1.5 text-right">{pct(item.context_precision, 0)}</td>
                    <td className="px-2 py-1.5 text-right">{pct(item.context_recall, 0)}</td>
                    <td className="px-2 py-1.5 text-right">{pct(item.faithfulness, 0)}</td>
                    <td className="px-4 py-1.5 text-right font-medium">{pct(item.correctness, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-slate-500">“–”: not applicable (e.g. no document to retrieve, or answers without factual claims).</p>
        </Card>
      </div>

      <Card title={`Questions (${rows.length})`} subtitle="Click a question for the answer, the retrieved passages and the judge's verdicts.">
        <FilterRow>
          <select className={inputClass} value={type} onChange={(event) => setType(event.target.value)} aria-label="Question type">
            <option value="">All types</option>
            {Object.keys(rag.by_type).map((kind) => <option key={kind} value={kind}>{QUESTION_TYPES[kind] ?? kind}</option>)}
          </select>
          <label className="flex items-center gap-1.5 text-sm text-slate-600">
            <input type="checkbox" checked={only} onChange={(event) => setOnly(event.target.checked)} />
            Only wrong or unfaithful answers
          </label>
        </FilterRow>
        <div className="-mx-4 -mb-4">
          {rows.length === 0 ? <Empty>No questions match.</Empty> : rows.map((row) => <Question key={row.id} row={row} />)}
        </div>
      </Card>
    </div>
  );
}
