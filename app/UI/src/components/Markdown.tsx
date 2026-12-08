import { Fragment, type ReactNode } from "react";

function inline(text: string, renderCitation: (n: number) => ReactNode, keyPrefix: string): ReactNode[] {
  const tokens = text.split(/(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|\[\d+\])/g);
  return tokens.map((token, index) => {
    const key = `${keyPrefix}-${index}`;
    if (/^\*\*[^*]+\*\*$/.test(token)) return <strong key={key}>{inline(token.slice(2, -2), renderCitation, key)}</strong>;
    if (/^\*[^*]+\*$/.test(token)) return <em key={key}>{inline(token.slice(1, -1), renderCitation, key)}</em>;
    const citation = token.match(/^\[(\d+)\]$/);
    if (citation) return <Fragment key={key}>{renderCitation(Number(citation[1]))}</Fragment>;
    return <Fragment key={key}>{token}</Fragment>;
  });
}

export default function Markdown({ text, renderCitation }: {
  text: string;
  renderCitation: (n: number) => ReactNode;
}) {
  const blocks: ReactNode[] = [];
  let list: string[] = [];

  const flushList = () => {
    if (!list.length) return;
    const items = list;
    blocks.push(
      <ul key={`ul-${blocks.length}`} className="my-1.5 list-disc space-y-0.5 pl-5">
        {items.map((item, index) => <li key={index}>{inline(item, renderCitation, `li-${blocks.length}-${index}`)}</li>)}
      </ul>,
    );
    list = [];
  };

  text.split("\n").forEach((line, index) => {
    const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
    if (bullet) {
      list.push(bullet[1]);
      return;
    }
    flushList();
    if (line.trim()) {
      blocks.push(<p key={`p-${index}`} className="my-1.5">{inline(line, renderCitation, `p-${index}`)}</p>);
    }
  });
  flushList();

  return <div className="text-sm leading-relaxed text-slate-800">{blocks}</div>;
}
