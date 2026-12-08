import { Fragment } from "react";

const STOP_WORDS = new Set(["the", "a", "an", "of", "to", "and", "or", "in", "on", "for", "is", "was", "what", "which", "who"]);

export function Highlight({ text, query, width = 320 }: { text: string; query: string; width?: number }) {
  const flat = text.replace(/\s+/g, " ").trim();
  const words = query
    .toLowerCase()
    .match(/[\p{L}\p{N}]+/gu)
    ?.filter((word) => word.length > 1 && !STOP_WORDS.has(word)) ?? [];

  const lower = flat.toLowerCase();
  const first = words.map((word) => lower.indexOf(word)).filter((index) => index >= 0).sort((a, b) => a - b)[0];
  const start = first !== undefined ? Math.max(0, first - Math.floor(width / 3)) : 0;
  const piece = flat.slice(start, start + width);

  if (!words.length) {
    return <>{start > 0 && "…"}{piece}{start + width < flat.length && "…"}</>;
  }

  const pattern = new RegExp(`(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "giu");
  const parts = piece.split(pattern);

  return (
    <>
      {start > 0 && "…"}
      {parts.map((part, index) =>
        index % 2 === 1 ? (
          <mark key={index} className="rounded bg-yellow-100 px-0.5 text-slate-900">{part}</mark>
        ) : (
          <Fragment key={index}>{part}</Fragment>
        ),
      )}
      {start + width < flat.length && "…"}
    </>
  );
}
