import { useState } from "react";
import { Link } from "react-router";

import { useInvoices } from "../api/hooks";
import { Button, Card, Empty, ErrorBox, PageHeader, Spinner, ValidationBadge, inputClass } from "../components/ui";
import { formatMoney, show } from "../lib/format";

const PAGE_SIZE = 25;

export default function InvoicesPage() {
  const [filters, setFilters] = useState({
    status: "", requires_review: "", supplier: "", customer: "", invoice_number: "",
    date_from: "", date_to: "", min_total: "", max_total: "",
  });
  const [offset, setOffset] = useState(0);

  const query = Object.fromEntries(
    Object.entries({ ...filters, limit: PAGE_SIZE, offset }).filter(([, value]) => value !== ""),
  );
  const invoices = useInvoices(query);

  function set(name: keyof typeof filters, value: string) {
    setFilters({ ...filters, [name]: value });
    setOffset(0);
  }

  const reviewQueue = filters.requires_review === "true";

  return (
    <div className="mx-auto max-w-7xl px-6 py-6">
      <PageHeader
        title="Invoices"
        description="Every extracted invoice. Use “Needs review” as the review queue."
        actions={
          <Button variant={reviewQueue ? "primary" : "secondary"} onClick={() => set("requires_review", reviewQueue ? "" : "true")}>
            {reviewQueue ? "Showing review queue" : "Show review queue"}
          </Button>
        }
      />

      <Card className="mb-4">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-5">
          <select className={inputClass} value={filters.status} onChange={(e) => set("status", e.target.value)}>
            <option value="">Any validation status</option>
            <option value="passed">Passed</option>
            <option value="needs_review">Needs review</option>
            <option value="failed">Failed</option>
          </select>
          <input className={inputClass} placeholder="Supplier contains…" value={filters.supplier} onChange={(e) => set("supplier", e.target.value)} />
          <input className={inputClass} placeholder="Customer contains…" value={filters.customer} onChange={(e) => set("customer", e.target.value)} />
          <input className={inputClass} placeholder="Invoice number" value={filters.invoice_number} onChange={(e) => set("invoice_number", e.target.value)} />
          <div className="flex gap-2">
            <input className={inputClass} placeholder="Min total" inputMode="decimal" value={filters.min_total} onChange={(e) => set("min_total", e.target.value)} />
            <input className={inputClass} placeholder="Max total" inputMode="decimal" value={filters.max_total} onChange={(e) => set("max_total", e.target.value)} />
          </div>
          <label className="flex items-center gap-2 text-xs text-slate-500">
            From <input type="date" className={inputClass} value={filters.date_from} onChange={(e) => set("date_from", e.target.value)} />
          </label>
          <label className="flex items-center gap-2 text-xs text-slate-500">
            To <input type="date" className={inputClass} value={filters.date_to} onChange={(e) => set("date_to", e.target.value)} />
          </label>
        </div>
        <p className="mt-2 text-xs text-slate-400">Date filters use invoice dates whose format is unambiguous.</p>
      </Card>

      <Card title={invoices.data ? `${invoices.data.total} invoice(s)` : "Invoices"}>
        {invoices.isLoading ? (
          <Spinner />
        ) : invoices.isError ? (
          <ErrorBox error={invoices.error} />
        ) : !invoices.data?.items.length ? (
          <Empty>No invoices match these filters.</Empty>
        ) : (
          <div className="-m-4 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs font-medium uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-4 py-2">Invoice</th>
                  <th className="px-4 py-2">Date</th>
                  <th className="px-4 py-2">Supplier</th>
                  <th className="px-4 py-2">Customer</th>
                  <th className="px-4 py-2 text-right">Subtotal</th>
                  <th className="px-4 py-2 text-right">Tax</th>
                  <th className="px-4 py-2 text-right">Total</th>
                  <th className="px-4 py-2">Validation</th>
                </tr>
              </thead>
              <tbody>
                {invoices.data.items.map((invoice) => (
                  <tr key={invoice.invoice_id} className="border-t border-slate-100 hover:bg-slate-50">
                    <td className="px-4 py-2.5">
                      <Link to={`/documents/${invoice.document_id}`} className="font-medium text-slate-800 hover:text-indigo-600 hover:underline">
                        {invoice.invoice_number ?? "(no number)"}
                      </Link>
                      <div className="text-xs text-slate-400">{invoice.filename}</div>
                    </td>
                    <td className="px-4 py-2.5">{show(invoice.invoice_date)}</td>
                    <td className="px-4 py-2.5">{show(invoice.supplier_name)}</td>
                    <td className="px-4 py-2.5">{show(invoice.customer_name)}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{formatMoney(invoice.subtotal)}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{formatMoney(invoice.tax)}</td>
                    <td className="px-4 py-2.5 text-right font-medium tabular-nums">{formatMoney(invoice.total, invoice.currency)}</td>
                    <td className="px-4 py-2.5">
                      <Link to={`/documents/${invoice.document_id}?tab=review`}><ValidationBadge status={invoice.status} /></Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {invoices.data && invoices.data.total > PAGE_SIZE && (
          <div className="mt-4 flex items-center justify-end gap-2 text-sm text-slate-500">
            {offset + 1}–{Math.min(offset + PAGE_SIZE, invoices.data.total)} of {invoices.data.total}
            <Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</Button>
            <Button disabled={offset + PAGE_SIZE >= invoices.data.total} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</Button>
          </div>
        )}
      </Card>
    </div>
  );
}
