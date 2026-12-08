import type { Run } from "../api";
import { Card, Empty, StatusBadge, validationTone } from "../components/ui";
import { MeterList, PairedMeters } from "../components/viz";
import { FIELD_LABELS, FIELDS, FORMAT_LABELS, pct, show } from "../lib/format";

export default function ExtractionTab({ run }: { run: Run }) {
  const first = run.rounds[0];
  const ex = first.extraction;
  const lines = first.line_items;

  if (!first.scores.length) {
    return (
      <Card>
        <Empty>
          Extraction accuracy, precision, recall, F1, hallucinations and line items need a <b>golden dataset</b>
          {" "}(labels.json with the correct values of each file). This run had none: upload one with the files on the
          {" "}New evaluation page. Processing results are on the Documents and Performance tabs.
        </Empty>
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      {ex ? (
        <div className="grid gap-4 lg:grid-cols-5">
          <Card className="lg:col-span-3" title="Precision and recall per field"
                subtitle={`Over the ${ex.documents} documents that produced a result. Precision: extracted values that are correct. Recall: printed values that were found.`}>
            <PairedMeters
              a="Precision" b="Recall"
              items={[...FIELDS.map((name) => {
                const p = ex.precision.per_field[name], r = ex.recall.per_field[name];
                return {
                  key: name, label: FIELD_LABELS[name],
                  a: { value: p.precision, text: pct(p.precision), detail: `Precision ${pct(p.precision)} · ${p.tp} correct of ${p.extracted} extracted` },
                  b: { value: r.recall, text: pct(r.recall), detail: `Recall ${pct(r.recall)} · ${r.tp} found of ${r.printed} printed` },
                };
              }), {
                key: "_lines", label: "Line items",
                a: { value: ex.precision.line_items.precision, text: pct(ex.precision.line_items.precision),
                     detail: `${ex.precision.line_items.tp} correct of ${ex.precision.line_items.extracted} extracted items` },
                b: { value: ex.recall.line_items.recall, text: pct(ex.recall.line_items.recall),
                     detail: `${ex.recall.line_items.tp} found of ${ex.recall.line_items.printed} items on the documents` },
              }]}
            />
          </Card>

          <Card className="lg:col-span-2" title="F1 and hallucinations"
                subtitle="Hallucination: a value returned for a field the document does not have.">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-slate-500">
                <tr><th className="pb-2 font-medium">Field</th><th className="pb-2 text-right font-medium">F1</th>
                    <th className="pb-2 text-right font-medium">Hallucinated</th></tr>
              </thead>
              <tbody className="tabular-nums">
                {FIELDS.map((name) => {
                  const h = ex.faithfulness.per_field[name];
                  return (
                    <tr key={name} className="border-t border-slate-100">
                      <td className="py-1.5 text-slate-600">{FIELD_LABELS[name]}</td>
                      <td className="py-1.5 text-right">{pct(ex.f1_per_field[name])}</td>
                      <td className="py-1.5 text-right text-slate-600">{h ? `${h.invented} of ${h.absent}` : "–"}</td>
                    </tr>
                  );
                })}
                <tr className="border-t border-slate-200 font-semibold">
                  <td className="py-1.5">All fields</td>
                  <td className="py-1.5 text-right">{pct(ex.f1)}</td>
                  <td className="py-1.5 text-right">{ex.faithfulness.invented_fields} of {ex.faithfulness.absent_fields}</td>
                </tr>
              </tbody>
            </table>
            {ex.faithfulness.examples.length > 0 ? (
              <div className="mt-3 rounded-md bg-amber-50 p-2.5 text-xs text-amber-900">
                <div className="mb-1 font-medium">Invented values</div>
                {ex.faithfulness.examples.map((item, index) => (
                  <div key={index}>{item.file.replace("evaltest_", "")}: {FIELD_LABELS[item.field] ?? item.field} = {show(item.invented_value)}</div>
                ))}
              </div>
            ) : (
              <p className="mt-3 text-xs text-slate-500">No invented values: every field the documents do not have stayed empty.</p>
            )}
          </Card>
        </div>
      ) : (
        <Card><Empty>This run was made before precision / recall were added. Run the evaluation again to see them.</Empty></Card>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Field accuracy by file format" subtitle="Scored fields extracted correctly, per format.">
          <MeterList items={Object.entries(first.field_accuracy_by_format).map(([format, value]) => ({
            key: format, label: FORMAT_LABELS[format] ?? format, value: value.accuracy, text: pct(value.accuracy),
            detail: `${value.correct} of ${value.scored} fields correct`,
          }))} />
        </Card>

        <Card title="Line items" subtitle="Matched by description; an item is correct when all its columns are.">
          <dl className="mb-4 grid grid-cols-3 gap-3 text-sm">
            <div><dt className="text-xs text-slate-500">On the documents</dt><dd className="text-lg font-semibold">{lines.items_expected}</dd></div>
            <div><dt className="text-xs text-slate-500">Extracted</dt><dd className="text-lg font-semibold">{lines.items_predicted}</dd></div>
            <div><dt className="text-xs text-slate-500">Fully correct</dt><dd className="text-lg font-semibold">{lines.items_correct}</dd></div>
          </dl>
          <MeterList labelWidth="7rem" items={[
            { key: "count", label: "Right count", value: lines.count_correct, text: pct(lines.count_correct), detail: "Documents with the right number of line items" },
            ...Object.entries(lines.field_accuracy).map(([name, value]) => ({
              key: name, label: name.replace("_", " "), value, text: pct(value),
            })),
          ]} />
        </Card>
      </div>

      <Card title="Validation status" subtitle={`Correct for ${pct(first.status_accuracy)} of the labeled invoices (planted errors must be caught).`}>
        <table className="w-full max-w-xl text-sm">
          <thead className="text-left text-xs text-slate-500">
            <tr><th className="pb-2 font-medium">Expected</th><th className="pb-2 font-medium">Actual</th><th className="pb-2 text-right font-medium">Invoices</th></tr>
          </thead>
          <tbody>
            {Object.entries(first.status_confusion).sort().map(([pair, count]) => {
              const [expected, actual] = pair.split(" -> ");
              return (
                <tr key={pair} className="border-t border-slate-100">
                  <td className="py-1.5"><StatusBadge tone={validationTone(expected)}>{expected}</StatusBadge></td>
                  <td className="py-1.5"><StatusBadge tone={validationTone(actual)}>{actual}</StatusBadge>
                    {expected !== actual && <span className="ml-2 text-xs text-red-700">mismatch</span>}</td>
                  <td className="py-1.5 text-right tabular-nums">{count}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
