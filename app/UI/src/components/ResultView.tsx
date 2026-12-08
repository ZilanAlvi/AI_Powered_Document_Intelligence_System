import { Check, Pencil, Plus, Save, Trash2, Undo2, X } from "lucide-react";
import { useMemo, useState } from "react";

import { errorMessage } from "../api/client";
import { useCorrect } from "../api/hooks";
import type { CorrectionRequest, CorrectionResponse, FieldEntry, InvoiceResult, LineItemChange } from "../api/types";
import { FIELD_LABELS, FIELD_ORDER, NUMERIC_FIELDS, formatMoney, show } from "../lib/format";
import { Badge, Button, ErrorBox, ValidationBadge, cx, inputClass, type Tone } from "./ui";

const FIELD_TONES: Record<string, Tone> = {
  found: "green",
  uncertain: "amber",
  missing: "slate",
  corrected: "violet",
  confirmed: "green",
};

function FieldStatus({ entry }: { entry: FieldEntry }) {
  return <Badge tone={FIELD_TONES[entry.status] ?? "slate"}>{entry.status}</Badge>;
}

function asText(value: unknown): string {
  return value === null || value === undefined ? "" : String(value);
}


type Confirm = (label: string, body: Partial<Pick<CorrectionRequest, "confirm_fields" | "line_items">>) => void;

function reviewerName(): string | null {
  const known = localStorage.getItem("correctedBy");
  if (known) return known;
  const name = window.prompt("Your name (recorded with the confirmation):")?.trim();
  if (name === undefined) return null;
  if (name) localStorage.setItem("correctedBy", name);
  return name;
}

function ConfirmButton({ onClick, busy, title }: { onClick: () => void; busy: boolean; title: string }) {
  return (
    <Button className="py-0.5 text-xs" onClick={onClick} loading={busy} title={title}>
      <Check className="h-3 w-3 text-emerald-600" /> Correct as is
    </Button>
  );
}


function FieldsTable({ result, onConfirm, busy }: { result: InvoiceResult; onConfirm?: Confirm; busy: boolean }) {
  return (
    <dl className="divide-y divide-slate-100">
      {FIELD_ORDER.map((name) => {
        const entry = result.invoice[name] ?? { value: null, status: "missing" };
        return (
          <div key={name} className="grid grid-cols-[9rem_1fr] gap-3 py-2.5">
            <dt className="text-sm text-slate-500">{FIELD_LABELS[name]}</dt>
            <dd className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className={cx("text-sm", entry.value === null ? "text-slate-400" : "font-medium text-slate-900")}>
                  {show(entry.value)}
                </span>
                <FieldStatus entry={entry} />
                {entry.identified_from && (
                  <span className="text-xs text-slate-500">from {entry.identified_from}</span>
                )}
                {onConfirm && entry.status === "uncertain" && entry.value !== null && (
                  <ConfirmButton
                    busy={busy}
                    title="The value is right: keep it and mark it as verified"
                    onClick={() => onConfirm(`${FIELD_LABELS[name]} “${show(entry.value)}”`, { confirm_fields: [name] })}
                  />
                )}
              </div>
              {entry.evidence && (
                <div className="mt-1 truncate text-xs text-slate-400" title={entry.evidence}>
                  “{entry.evidence}”
                </div>
              )}
              {entry.status === "confirmed" ? (
                <div className="mt-1 text-xs text-emerald-700">
                  ✓ confirmed as correct{entry.confirmed_by ? ` by ${entry.confirmed_by}` : ""}
                  {entry.note && entry.note !== "Confirmed as correct." ? ` · ${entry.note}` : ""}
                  {entry.uncertainty_note && <div className="text-slate-400">Was uncertain: {entry.uncertainty_note}</div>}
                </div>
              ) : (
                entry.note && <div className="mt-1 text-xs text-amber-700">{entry.note}</div>
              )}
              {entry.status === "corrected" && entry.original_value !== undefined && (
                <div className="mt-1 text-xs text-violet-700">
                  was {show(entry.original_value)}
                  {entry.corrected_by ? ` · corrected by ${entry.corrected_by}` : ""}
                </div>
              )}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

function LineItemsTable({ result, onConfirm, busy }: { result: InvoiceResult; onConfirm?: Confirm; busy: boolean }) {
  const currency = asText(result.invoice.currency?.value) || null;
  const subtotal = result.invoice.subtotal?.value as number | null;
  const sum = result.line_items_summary.sum_of_amounts;
  const mismatch = sum !== null && subtotal !== null && subtotal !== undefined && Math.abs(sum - subtotal) > 0.01;

  if (!result.line_items.length) {
    return <div className="text-sm text-slate-500">No line items were extracted.</div>;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
          <tr>
            <th className="py-1.5 pr-3">#</th>
            <th className="py-1.5 pr-3">Description</th>
            <th className="py-1.5 pr-3 text-right">Qty</th>
            <th className="py-1.5 pr-3 text-right">Unit price</th>
            <th className="py-1.5 text-right">Amount</th>
          </tr>
        </thead>
        <tbody>
          {result.line_items.map((item) => (
            <tr key={item.line_item_id} className="border-t border-slate-100">
              <td className="py-1.5 pr-3 text-slate-400">{item.no}</td>
              <td className="py-1.5 pr-3">
                {show(item.description)}
                {item.uncertain?.length ? (
                  <span className="ml-2 inline-flex items-center gap-1.5">
                    <Badge tone="amber">uncertain: {item.uncertain.join(", ").replace(/_/g, " ")}</Badge>
                    {onConfirm && (
                      <ConfirmButton
                        busy={busy}
                        title="These values are right: keep them and mark them as verified"
                        onClick={() => onConfirm(
                          `line ${item.no} (${item.uncertain!.join(", ").replace(/_/g, " ")})`,
                          { line_items: [{ line_no: item.no, confirm: item.uncertain! }] },
                        )}
                      />
                    )}
                  </span>
                ) : null}
              </td>
              <td className="py-1.5 pr-3 text-right tabular-nums">{show(item.quantity)}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums">{formatMoney(item.unit_price)}</td>
              <td className="py-1.5 text-right tabular-nums">{formatMoney(item.amount)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t border-slate-200 font-medium">
            <td colSpan={4} className="py-1.5 pr-3 text-right text-slate-500">Sum of amounts</td>
            <td className={cx("py-1.5 text-right tabular-nums", mismatch && "text-red-600")}>{formatMoney(sum, currency)}</td>
          </tr>
        </tfoot>
      </table>
      {mismatch && (
        <div className="mt-2 rounded-md bg-red-50 px-3 py-2 text-xs text-red-700">
          Line items add up to {formatMoney(sum)}, but the subtotal is {formatMoney(subtotal)}.
        </div>
      )}
    </div>
  );
}


interface DraftLine {
  key: string;
  line_no: number | null;
  description: string;
  quantity: string;
  unit_price: string;
  amount: string;
  deleted: boolean;
}

const LINE_COLUMNS = ["description", "quantity", "unit_price", "amount"] as const;

function Editor({ result, documentId, onDone }: {
  result: InvoiceResult;
  documentId: string;
  onDone: (response: CorrectionResponse, before: string) => void;
}) {
  const correct = useCorrect(documentId);

  const originalLines = useMemo(() => new Map(result.line_items.map((item) => [item.no, item])), [result]);

  const [fields, setFields] = useState<Record<string, string>>(() =>
    Object.fromEntries(FIELD_ORDER.map((name) => [name, asText(result.invoice[name]?.value)])),
  );
  const [lines, setLines] = useState<DraftLine[]>(() =>
    result.line_items.map((item) => ({
      key: `l${item.no}`,
      line_no: item.no,
      description: asText(item.description),
      quantity: asText(item.quantity),
      unit_price: asText(item.unit_price),
      amount: asText(item.amount),
      deleted: false,
    })),
  );
  const [confirmed, setConfirmed] = useState<Set<string>>(new Set());
  const [correctedBy, setCorrectedBy] = useState(() => localStorage.getItem("correctedBy") ?? "");
  const [reason, setReason] = useState("");

  const changes = useMemo(() => {
    const fieldChanges: Record<string, string | null> = {};
    for (const name of FIELD_ORDER) {
      const before = asText(result.invoice[name]?.value);
      const after = fields[name].trim();
      if (after !== before) fieldChanges[name] = after === "" ? null : after;
    }

    const lineChanges: LineItemChange[] = [];
    for (const line of lines) {
      if (line.line_no === null) {
        if (line.deleted) continue;
        const values = Object.fromEntries(
          LINE_COLUMNS.filter((column) => line[column].trim()).map((column) => [column, line[column].trim()]),
        );
        if (Object.keys(values).length) lineChanges.push(values);
        continue;
      }
      if (line.deleted) {
        lineChanges.push({ line_no: line.line_no, delete: true });
        continue;
      }
      const original = originalLines.get(line.line_no)!;
      const changed: LineItemChange = {};
      for (const column of LINE_COLUMNS) {
        const before = asText(original[column]);
        const after = line[column].trim();
        if (after !== before) changed[column] = after === "" ? null : after;
      }
      if (Object.keys(changed).length) lineChanges.push({ line_no: line.line_no, ...changed });
    }

    const confirmFields = [...confirmed].filter((name) => !(name in fieldChanges));

    return { fields: fieldChanges, line_items: lineChanges, confirm_fields: confirmFields };
  }, [fields, lines, result, originalLines, confirmed]);

  const changeCount = Object.keys(changes.fields).length + changes.line_items.length + changes.confirm_fields.length;

  function updateLine(key: string, patch: Partial<DraftLine>) {
    setLines((current) => current.map((line) => (line.key === key ? { ...line, ...patch } : line)));
  }

  function save() {
    localStorage.setItem("correctedBy", correctedBy);
    const before = result.status;
    correct.mutate(
      {
        invoiceId: result.invoice_id,
        body: { ...changes, corrected_by: correctedBy || null, reason: reason || null },
      },
      { onSuccess: (response) => onDone(response, before) },
    );
  }

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {FIELD_ORDER.map((name) => {
          const changed = name in changes.fields;
          return (
            <div key={name}>
              <div className="mb-1 flex items-center gap-2 text-xs font-medium text-slate-600">
                <label htmlFor={`field-${name}`}>{FIELD_LABELS[name]}</label>
                {changed && <Badge tone="violet">changed</Badge>}
                {!changed && result.invoice[name]?.status === "uncertain" && (
                  confirmed.has(name) ? <Badge tone="green">will be confirmed</Badge> : <Badge tone="amber">uncertain</Badge>
                )}
                {!changed && result.invoice[name]?.status === "uncertain" && result.invoice[name]?.value !== null && (
                  <label className="ml-auto flex cursor-pointer items-center gap-1 font-normal text-slate-500">
                    <input
                      type="checkbox"
                      checked={confirmed.has(name)}
                      onChange={(event) => {
                        const next = new Set(confirmed);
                        if (event.target.checked) next.add(name); else next.delete(name);
                        setConfirmed(next);
                      }}
                    />
                    correct as is
                  </label>
                )}
              </div>
              <input
                id={`field-${name}`}
                className={cx(inputClass, changed && "border-violet-400 bg-violet-50")}
                value={fields[name]}
                inputMode={NUMERIC_FIELDS.has(name) ? "decimal" : undefined}
                placeholder={result.invoice[name]?.value === null ? "not found" : ""}
                onChange={(event) => setFields({ ...fields, [name]: event.target.value })}
              />
            </div>
          );
        })}
      </div>

      <div>
        <div className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-500">Line items</div>
        <div className="space-y-2">
          <div className="grid grid-cols-[1fr_5rem_6rem_6rem_2rem] gap-2 text-xs text-slate-500">
            <span>Description</span>
            <span className="text-right">Qty</span>
            <span className="text-right">Unit price</span>
            <span className="text-right">Amount</span>
            <span />
          </div>
          {lines.map((line) => (
            <div key={line.key} className={cx("grid grid-cols-[1fr_5rem_6rem_6rem_2rem] gap-2", line.deleted && "opacity-40")}>
              {LINE_COLUMNS.map((column) => (
                <input
                  key={column}
                  className={cx(inputClass, column !== "description" && "text-right", line.deleted && "line-through")}
                  placeholder={column.replace("_", " ")}
                  value={line[column]}
                  disabled={line.deleted}
                  onChange={(event) => updateLine(line.key, { [column]: event.target.value })}
                />
              ))}
              <Button
                variant="ghost"
                className="px-1"
                title={line.deleted ? "Keep this line" : "Delete this line"}
                onClick={() =>
                  line.line_no === null
                    ? setLines(lines.filter((other) => other.key !== line.key))
                    : updateLine(line.key, { deleted: !line.deleted })
                }
              >
                {line.deleted ? <Undo2 className="h-4 w-4" /> : <Trash2 className="h-4 w-4 text-red-500" />}
              </Button>
            </div>
          ))}
        </div>
        <Button
          variant="ghost"
          className="mt-2"
          onClick={() =>
            setLines([...lines, {
              key: `n${Date.now()}`, line_no: null, description: "", quantity: "", unit_price: "", amount: "", deleted: false,
            }])
          }
        >
          <Plus className="h-4 w-4" /> Add line
        </Button>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-slate-600">Corrected by</span>
          <input className={inputClass} value={correctedBy} onChange={(event) => setCorrectedBy(event.target.value)} placeholder="Your name" />
        </label>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-slate-600">Reason</span>
          <input className={inputClass} value={reason} onChange={(event) => setReason(event.target.value)} placeholder="e.g. subtotal misread by OCR" />
        </label>
      </div>

      {correct.isError && <ErrorBox>{errorMessage(correct.error)}</ErrorBox>}

      <div className="flex items-center gap-2">
        <Button variant="primary" onClick={save} loading={correct.isPending} disabled={!changeCount}>
          <Save className="h-4 w-4" /> Save {changeCount ? `${changeCount} change${changeCount > 1 ? "s" : ""}` : "changes"}
        </Button>
        <span className="text-xs text-slate-500">The invoice is validated again after saving.</span>
      </div>
    </div>
  );
}


function savedSummary(response: CorrectionResponse): string {
  const confirmations = response.changes?.filter((change) => change.action === "confirmed").length ?? 0;
  const corrections = response.changed - confirmations;
  const parts = [];
  if (corrections) parts.push(`${corrections} change${corrections > 1 ? "s" : ""}`);
  if (confirmations) parts.push(`${confirmations} confirmation${confirmations > 1 ? "s" : ""}`);
  return `Saved ${parts.join(" and ")}`;
}

export default function ResultView({ result, documentId, initiallyEditing = false, readOnly = false }: {
  result: InvoiceResult;
  documentId: string;
  initiallyEditing?: boolean;
  readOnly?: boolean;
}) {
  const [editing, setEditing] = useState(initiallyEditing && !readOnly);
  const [saved, setSaved] = useState<{ response: CorrectionResponse; before: string } | null>(null);
  const correct = useCorrect(documentId);

  const confirm: Confirm = (label, body) => {
    if (!window.confirm(`Confirm that ${label} is correct?\n\nThe value is kept and marked as verified, and the invoice is validated again.`)) return;
    const name = reviewerName();
    if (name === null) return;
    const before = result.status;
    correct.mutate(
      {
        invoiceId: result.invoice_id,
        body: { fields: {}, line_items: body.line_items ?? [], confirm_fields: body.confirm_fields ?? [], corrected_by: name || null, reason: null },
      },
      {
        onSuccess: (response) => setSaved({ response, before }),
        onError: (error) => window.alert(`Could not confirm: ${errorMessage(error)}`),
      },
    );
  };
  const onConfirm = readOnly ? undefined : confirm;

  return (
    <div className="space-y-5">
      {saved && (
        <div className="flex items-start justify-between gap-3 rounded-md border border-violet-200 bg-violet-50 px-3 py-2 text-sm text-violet-800">
          <div>
            {saved.response.changed ? (
              <>
                {savedSummary(saved.response)}. Status{" "}
                <ValidationBadge status={saved.before} /> → <ValidationBadge status={saved.response.result.status} />
                {saved.response.search_reindexed === false && <div className="text-xs">Search index will be updated later.</div>}
              </>
            ) : (
              saved.response.message ?? "Nothing changed."
            )}
          </div>
          <button onClick={() => setSaved(null)} className="text-violet-500 hover:text-violet-700"><X className="h-4 w-4" /></button>
        </div>
      )}

      {!readOnly && (
        <div className="flex justify-end">
          {editing ? (
            <Button variant="ghost" onClick={() => setEditing(false)}><X className="h-4 w-4" /> Cancel editing</Button>
          ) : (
            <Button onClick={() => { setEditing(true); setSaved(null); }}><Pencil className="h-4 w-4" /> Correct values</Button>
          )}
        </div>
      )}

      {editing ? (
        <Editor
          key={result.updated_at}
          result={result}
          documentId={documentId}
          onDone={(response, before) => { setSaved({ response, before }); setEditing(false); }}
        />
      ) : (
        <>
          <FieldsTable result={result} onConfirm={onConfirm} busy={correct.isPending} />
          <div>
            <div className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-500">Line items</div>
            <LineItemsTable result={result} onConfirm={onConfirm} busy={correct.isPending} />
          </div>
        </>
      )}
    </div>
  );
}
