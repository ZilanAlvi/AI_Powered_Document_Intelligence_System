import { AlertTriangle, CheckCircle2, CircleSlash, Loader2, XCircle } from "lucide-react";
import type { ReactNode } from "react";

export function cx(...classes: (string | false | null | undefined)[]) {
  return classes.filter(Boolean).join(" ");
}

export function Card({ title, subtitle, actions, children, className }: {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cx("rounded-lg border border-slate-200 bg-white shadow-sm", className)}>
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <div>
            {title && <h2 className="text-sm font-semibold text-slate-800">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Spinner({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 p-6 text-sm text-slate-500">
      <Loader2 className="h-4 w-4 animate-spin" /> {label}
    </div>
  );
}

export function ErrorBox({ children }: { children: ReactNode }) {
  return <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{children}</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="px-4 py-8 text-center text-sm text-slate-500">{children}</div>;
}

const STATUS = {
  good: { icon: CheckCircle2, className: "text-emerald-700 bg-emerald-50 ring-emerald-200" },
  warning: { icon: AlertTriangle, className: "text-amber-800 bg-amber-50 ring-amber-200" },
  critical: { icon: XCircle, className: "text-red-700 bg-red-50 ring-red-200" },
  neutral: { icon: CircleSlash, className: "text-slate-600 bg-slate-100 ring-slate-200" },
} as const;

export type StatusTone = keyof typeof STATUS;

export function StatusBadge({ tone, children }: { tone: StatusTone; children: ReactNode }) {
  const { icon: Icon, className } = STATUS[tone];
  return (
    <span className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset", className)}>
      <Icon className="h-3 w-3" aria-hidden /> {children}
    </span>
  );
}

export function validationTone(status?: string | null): StatusTone {
  if (status === "PASSED") return "good";
  if (status === "NEEDS REVIEW") return "warning";
  if (status === "FAILED") return "critical";
  return "neutral";
}

export function outcomeTone(outcome: string, expected?: string | null): StatusTone {
  if (!expected) return outcome === "processed" ? "good" : outcome === "failed" ? "critical" : "neutral";
  if (outcome === expected) return outcome === "processed" ? "good" : "neutral";
  return outcome === "processed" ? "warning" : "critical";
}

export function Check({ ok, label }: { ok: boolean; label?: string }) {
  return ok ? (
    <span className="inline-flex items-center gap-1 text-emerald-700"><CheckCircle2 className="h-4 w-4" aria-hidden />{label ?? <span className="sr-only">correct</span>}</span>
  ) : (
    <span className="inline-flex items-center gap-1 text-red-700"><XCircle className="h-4 w-4" aria-hidden />{label ?? <span className="sr-only">wrong</span>}</span>
  );
}

export const inputClass =
  "rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800 shadow-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500";

export function FilterRow({ children }: { children: ReactNode }) {
  return <div className="mb-4 flex flex-wrap items-center gap-2">{children}</div>;
}
