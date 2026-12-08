import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import { useState, type ReactNode } from "react";

import { cx } from "./ui";

export const SERIES = {
  blue: { fill: "#257de0", track: "#cce3fd" },
  orange: { fill: "#f47230", track: "#fde3d5" },
} as const;

type SeriesName = keyof typeof SERIES;


export function Tip({ content, children, className }: { content: ReactNode; children: ReactNode; className?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div
      className={cx("relative", className)}
      tabIndex={0}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
    >
      {children}
      {open && (
        <div role="tooltip" className="pointer-events-none absolute bottom-full left-1/2 z-20 mb-2 w-max max-w-xs -translate-x-1/2 rounded-md bg-slate-900 px-2.5 py-1.5 text-xs text-white shadow-lg">
          {content}
        </div>
      )}
    </div>
  );
}


export function StatTile({ label, value, delta, upIsGood = true, deltaFormat, hint }: {
  label: string;
  value: string;
  delta?: number | null;
  upIsGood?: boolean;
  deltaFormat?: (delta: number) => string;
  hint?: string;
}) {
  const hasDelta = delta !== undefined && delta !== null && Number.isFinite(delta);
  const flat = hasDelta && Math.abs(delta) < 1e-9;
  const good = hasDelta && !flat && (delta > 0) === upIsGood;
  const Icon = flat ? Minus : hasDelta && delta > 0 ? ArrowUpRight : ArrowDownRight;

  return (
    <div className="rounded-lg border border-slate-200 bg-white px-4 py-3 shadow-sm" title={hint}>
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold text-slate-900">{value}</div>
      {hasDelta && (
        <div className={cx("mt-0.5 flex items-center gap-0.5 text-xs", flat ? "text-slate-500" : good ? "text-emerald-700" : "text-red-700")}>
          <Icon className="h-3.5 w-3.5" aria-hidden />
          {flat ? "no change" : `${deltaFormat ? deltaFormat(delta) : delta.toFixed(2)} vs previous run`}
        </div>
      )}
    </div>
  );
}


export interface MeterItem {
  key: string;
  label: ReactNode;
  value: number | null;
  text: string;
  detail?: ReactNode;
}

export function MeterList({ items, series = "blue", labelWidth = "9rem" }: {
  items: MeterItem[];
  series?: SeriesName;
  labelWidth?: string;
}) {
  const { fill, track } = SERIES[series];
  return (
    <div className="space-y-2">
      {items.map((item) => (
        <div key={item.key} className="grid items-center gap-3" style={{ gridTemplateColumns: `${labelWidth} 1fr 4.5rem` }}>
          <div className="truncate text-sm text-slate-600">{item.label}</div>
          <Tip content={item.detail ?? item.text}>
            <div className="h-2.5 w-full rounded-full" style={{ background: track }}>
              {item.value !== null && item.value > 0 && (
                <div className="h-2.5 rounded-full" style={{ width: `${Math.min(1, item.value) * 100}%`, background: fill }} />
              )}
            </div>
          </Tip>
          <div className="text-right text-sm font-medium tabular-nums text-slate-800">{item.text}</div>
        </div>
      ))}
    </div>
  );
}

export function Legend({ items }: { items: { series: SeriesName; label: string }[] }) {
  return (
    <div className="flex flex-wrap items-center gap-4 text-xs text-slate-600">
      {items.map((item) => (
        <span key={item.label} className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm" style={{ background: SERIES[item.series].fill }} aria-hidden />
          {item.label}
        </span>
      ))}
    </div>
  );
}

export interface PairItem {
  key: string;
  label: ReactNode;
  a: { value: number | null; text: string; detail?: ReactNode };
  b: { value: number | null; text: string; detail?: ReactNode };
}

export function PairedMeters({ items, a, b, labelWidth = "9rem" }: {
  items: PairItem[];
  a: string;
  b: string;
  labelWidth?: string;
}) {
  return (
    <div>
      <div className="mb-3"><Legend items={[{ series: "blue", label: a }, { series: "orange", label: b }]} /></div>
      <div className="space-y-3">
        {items.map((item) => (
          <div key={item.key} className="grid items-center gap-3" style={{ gridTemplateColumns: `${labelWidth} 1fr 4.5rem` }}>
            <div className="truncate text-sm text-slate-600">{item.label}</div>
            <div className="space-y-[2px]">
              {(["a", "b"] as const).map((side) => {
                const point = item[side];
                const color = SERIES[side === "a" ? "blue" : "orange"];
                return (
                  <Tip key={side} content={point.detail ?? `${side === "a" ? a : b}: ${point.text}`}>
                    <div className="h-2 w-full rounded-full bg-slate-100">
                      {point.value !== null && point.value > 0 && (
                        <div className="h-2 rounded-full" style={{ width: `${Math.min(1, point.value) * 100}%`, background: color.fill }} />
                      )}
                    </div>
                  </Tip>
                );
              })}
            </div>
            <div className="text-right text-xs leading-4 tabular-nums text-slate-700">
              <div>{item.a.text}</div>
              <div className="text-slate-500">{item.b.text}</div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}


export interface Column { key: string; label: ReactNode; value: number | null; text: string; detail?: ReactNode }

export function Columns({ items, height = 160, unit }: { items: Column[]; height?: number; unit?: string }) {
  const max = Math.max(...items.map((item) => item.value ?? 0), 0) || 1;
  const ticks = niceTicks(max);
  const top = ticks[ticks.length - 1];
  return (
    <div>
      <div className="relative flex gap-2" style={{ height }}>
        <div className="flex w-10 flex-col-reverse justify-between text-right text-[11px] tabular-nums text-slate-400">
          {ticks.map((tick) => <span key={tick} className="-my-1.5 leading-3">{tick}</span>)}
        </div>
        <div className="relative flex flex-1 items-end justify-around border-b border-slate-300">
          {ticks.slice(1).map((tick) => (
            <div key={tick} className="absolute inset-x-0 border-t border-slate-100" style={{ bottom: `${(tick / top) * 100}%` }} />
          ))}
          {items.map((item) => (
            <Tip key={item.key} content={item.detail ?? item.text} className="relative z-10 flex h-full w-16 flex-col items-center justify-end">
              <span className="mb-1 text-xs font-medium tabular-nums text-slate-800">{item.text}</span>
              <div className="w-6 rounded-t" style={{ height: `${((item.value ?? 0) / top) * 100}%`, background: SERIES.blue.fill, maxHeight: "calc(100% - 20px)" }} />
            </Tip>
          ))}
        </div>
      </div>
      <div className="ml-12 mt-1.5 flex justify-around text-xs text-slate-600">
        {items.map((item) => <span key={item.key} className="w-16 text-center">{item.label}</span>)}
      </div>
      {unit && <div className="ml-12 mt-1 text-center text-[11px] text-slate-400">{unit}</div>}
    </div>
  );
}

function niceTicks(max: number): number[] {
  const raw = max / 4;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((candidate) => candidate >= raw) ?? raw;
  const ticks = [];
  for (let value = 0; value <= max + step * 0.999; value += step) ticks.push(+value.toFixed(6));
  return ticks;
}

export function SegmentedBar({ parts }: { parts: { key: string; value: number; color: string; label: string }[] }) {
  return (
    <div className="flex h-2 w-full gap-[2px] overflow-hidden rounded-full" role="img"
         aria-label={parts.map((part) => `${part.label} ${part.value}`).join(", ")}>
      {parts.filter((part) => part.value > 0).map((part) => (
        <div key={part.key} className="h-2 min-w-1" title={`${part.label}: ${part.value}`}
             style={{ flexGrow: part.value, flexBasis: 0, background: part.color }} />
      ))}
    </div>
  );
}
