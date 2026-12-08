import { FileStack, MessageSquare, ReceiptText, Search } from "lucide-react";
import { NavLink, Outlet } from "react-router";

import { useHealth } from "../api/hooks";
import { cx } from "./ui";

const NAV = [
  { to: "/", label: "Documents", icon: FileStack, end: true },
  { to: "/invoices", label: "Invoices", icon: ReceiptText },
  { to: "/search", label: "Search", icon: Search },
  { to: "/chat", label: "Chat", icon: MessageSquare },
];

function HealthIndicator() {
  const { data, isError } = useHealth();

  const ok = data?.status === "ok";
  const label = isError
    ? "API offline"
    : !data
      ? "Connecting…"
      : ok
        ? "API online"
        : data.database !== "ok"
          ? "Database unavailable"
          : "Worker not running";

  const running = data?.jobs?.running ?? 0;
  const queued = data?.jobs?.queued ?? 0;

  return (
    <div className="rounded-md bg-slate-800/60 px-3 py-2 text-xs text-slate-300">
      <div className="flex items-center gap-2">
        <span className={cx("h-2 w-2 rounded-full", isError || (data && !ok) ? "bg-red-400" : ok ? "bg-emerald-400" : "bg-slate-400")} />
        {label}
      </div>
      {ok && (running > 0 || queued > 0) && (
        <div className="mt-1 text-slate-400">
          {running} processing · {queued} queued
        </div>
      )}
    </div>
  );
}

export default function Layout() {
  return (
    <div className="flex h-full">
      <aside className="flex w-56 shrink-0 flex-col bg-slate-900 px-3 py-4 text-slate-200">
        <div className="mb-6 px-2">
          <div className="text-sm font-semibold text-white">Document Intelligence</div>
          <div className="text-xs text-slate-400">Invoices · OCR · AI</div>
        </div>

        <nav className="flex flex-1 flex-col gap-1">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cx(
                  "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm transition-colors",
                  isActive ? "bg-slate-700 text-white" : "text-slate-300 hover:bg-slate-800 hover:text-white",
                )
              }
            >
              <Icon className="h-4 w-4" />
              {label}
            </NavLink>
          ))}
        </nav>

        <HealthIndicator />
      </aside>

      <main className="min-w-0 flex-1 overflow-y-auto">
        <Outlet />
      </main>
    </div>
  );
}
