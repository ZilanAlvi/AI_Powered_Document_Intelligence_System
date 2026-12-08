import { useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Bot,
  FileText,
  History,
  MessageSquarePlus,
  Pencil,
  Recycle,
  Search as SearchIcon,
  Send,
  Trash2,
  User,
} from "lucide-react";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, errorMessage, isDuplicateResult } from "../api/client";
import { keys, useConversations, useDeleteConversation } from "../api/hooks";
import type { AnswerSource, AskResponse, DocumentRow, InvoiceResult, SearchHit } from "../api/types";
import Markdown from "../components/Markdown";
import DocumentSources, { groupByDocument } from "../components/DocumentSources";
import SourceCard from "../components/SourceCard";
import { Badge, Button, ErrorBox, Spinner, ValidationBadge, cx } from "../components/ui";
import { timeAgo } from "../lib/format";


type Item =
  | { kind: "user"; text: string }
  | { kind: "answer"; answer: string; sources: AnswerSource[]; meta?: AskResponse }
  | { kind: "review"; document: DocumentRow; result: InvoiceResult | null; note?: string }
  | { kind: "search"; query: string; hits: SearchHit[] }
  | { kind: "choices"; text: string; documents: DocumentRow[]; command: "error" | "correction" }
  | { kind: "notice"; text: string; tone?: "error" | "info" };

const HELP = [
  ["<question>", "answer from the documents, with sources"],
  ["\\error <filename>", "why a document needs review"],
  ["\\correction <filename>", "open a document to correct its values"],
  ["\\search <text>", "keyword search: passages containing the words"],
  ["\\new", "start a new conversation"],
];

const FLAGGED = new Set(["failed", "needs_review"]);

async function findDocument(name: string): Promise<{ document?: DocumentRow; choices?: DocumentRow[] }> {
  const clean = name.trim().replace(/^["']|["']$/g, "");
  const { items } = await api.listDocuments({ filename: clean, limit: 50 });
  const candidates = items.filter((item) => !item.duplicate_of_document_id);
  const exact = candidates.filter((item) => item.filename.toLowerCase() === clean.toLowerCase());

  if (exact.length) return { document: exact.find((item) => item.status === "completed") ?? exact[0] };
  if (candidates.length === 1) return { document: candidates[0] };
  return { choices: candidates.slice(0, 10) };
}

function sourceDocument(source: AnswerSource) {
  return {
    documentId: source.source?.document_id ?? source.document_id,
    filename: source.source?.filename ?? source.filename,
    status: source.source?.status ?? source.status,
  };
}


function Citation({ number, sources }: { number: number; sources: AnswerSource[] }) {
  const navigate = useNavigate();
  const source = sources.find((item) => item.number === number);
  if (!source) return <span className="text-slate-400">[{number}]</span>;
  const { documentId } = sourceDocument(source);
  const preview = source.content ? `\n\n${source.content.replace(/\s+/g, " ").slice(0, 280)}…` : "";

  return (
    <button
      type="button"
      title={source.label + preview}
      onClick={() => documentId && navigate(`/documents/${documentId}`)}
      className="mx-0.5 inline-flex h-4 min-w-4 items-center justify-center rounded bg-indigo-100 px-1 align-text-top text-[10px] font-semibold text-indigo-700 hover:bg-indigo-200"
    >
      {number}
    </button>
  );
}

function AnswerItem({ item, onCommand }: {
  item: Extract<Item, { kind: "answer" }>;
  onCommand: (line: string) => void;
}) {
  const [showSources, setShowSources] = useState(false);
  const [showOther, setShowOther] = useState(false);
  const meta = item.meta;

  const named = new Set(meta?.focused_on ?? []);
  const anyCited = item.sources.some((source) => source.cited);
  const used = anyCited
    ? item.sources.filter((source) => source.cited)
    : named.size
      ? item.sources.filter((source) => named.has(sourceDocument(source).filename ?? ""))
      : item.sources;
  const other = item.sources.filter((source) => !used.includes(source));

  const flagged = new Map<string, { filename: string; status: string }>();
  for (const source of anyCited || named.size ? used : []) {
    const { documentId, filename, status } = sourceDocument(source);
    if (documentId && filename && status && FLAGGED.has(status)) flagged.set(documentId, { filename, status });
  }

  const usedDocuments = groupByDocument(used).length;

  return (
    <div className="space-y-2">
      {meta?.understood_as_follow_up && (
        <div className="text-xs text-slate-500">Understood as: <span className="italic">{meta.standalone_question}</span></div>
      )}
      {meta?.cache && (
        <div className="flex items-center gap-1 text-xs text-emerald-700">
          <Recycle className="h-3.5 w-3.5" />
          Reused an earlier answer
          {meta.cache.matched_by === "exact" ? " (same question)" : ` (same meaning as “${meta.cache.matched_question}”)`}
        </div>
      )}
      {meta && meta.focused_on.length > 0 && (
        <div className="text-xs text-slate-500">Looking at: {meta.focused_on.join(", ")}</div>
      )}

      <Markdown text={item.answer} renderCitation={(n) => <Citation number={n} sources={item.sources} />} />

      {flagged.size > 0 && (
        <div className="space-y-1.5 rounded-md border border-amber-200 bg-amber-50 px-3 py-2">
          {[...flagged.entries()].map(([documentId, doc]) => (
            <div key={documentId} className="flex flex-wrap items-center gap-2 text-xs text-amber-900">
              <AlertTriangle className="h-3.5 w-3.5" />
              <span className="font-medium">{doc.filename}</span> has status {doc.status.replace(/_/g, " ")}
              <span className="ml-auto flex gap-1.5">
                <Button className="py-0.5 text-xs" onClick={() => onCommand(`\\error ${doc.filename}`)}>View errors</Button>
                <Link to={`/documents/${documentId}?edit=1`}>
                  <Button className="py-0.5 text-xs"><Pencil className="h-3 w-3" /> Correct</Button>
                </Link>
              </span>
            </div>
          ))}
        </div>
      )}

      <div className="flex items-center gap-3 text-xs text-slate-400">
        {used.length > 0 && (
          <button className="hover:text-slate-600" onClick={() => setShowSources(!showSources)}>
            {showSources ? "Hide" : "Show"} {usedDocuments} source{usedDocuments > 1 ? "s" : ""}
            {used.length > usedDocuments ? ` (${used.length} passages)` : ""}
          </button>
        )}
        {meta?.timing_seconds?.total !== undefined && <span>{meta.timing_seconds.total}s</span>}
        {meta?.model && <span>{meta.model}</span>}
      </div>

      {showSources && (
        <div className="space-y-2">
          <DocumentSources sources={used} />
          {other.length > 0 && (
            <button className="text-xs text-slate-400 hover:text-slate-600" onClick={() => setShowOther(!showOther)}>
              {showOther ? "Hide" : "Show"} other passages searched ({other.length})
            </button>
          )}
          {showOther && <div className="opacity-70"><DocumentSources sources={other} /></div>}
        </div>
      )}
    </div>
  );
}

function ReviewItem({ item }: { item: Extract<Item, { kind: "review" }> }) {
  const { document, result } = item;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <FileText className="h-4 w-4 text-slate-400" />
        <Link to={`/documents/${document.id}`} className="font-medium hover:underline">{document.filename}</Link>
        {result && <span className="text-slate-500">invoice {String(result.invoice.invoice_number?.value ?? "—")}</span>}
        {result ? <ValidationBadge status={result.status} /> : <Badge tone="red">{document.status}</Badge>}
      </div>
      {item.note && <div className="text-xs text-slate-500">{item.note}</div>}
      {result ? (
        result.review.reasons.length ? (
          <ol className="list-decimal space-y-1 pl-5 text-sm text-slate-700">
            {result.review.reasons.map((reason, index) => <li key={index}>{reason}</li>)}
          </ol>
        ) : (
          <div className="text-sm text-emerald-700">No review reasons: the invoice passed validation.</div>
        )
      ) : (
        <ErrorBox>{document.error_message ?? `Not processed yet (${document.status}).`}</ErrorBox>
      )}
      {result && (
        <Link to={`/documents/${document.id}?edit=1`}>
          <Button className="text-xs"><Pencil className="h-3 w-3" /> Correct this document</Button>
        </Link>
      )}
    </div>
  );
}

function ItemView({ item, onCommand }: { item: Item; onCommand: (line: string) => void }) {
  if (item.kind === "user") {
    return (
      <div className="flex justify-end gap-2">
        <div className="max-w-[80%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-indigo-600 px-4 py-2 text-sm text-white">{item.text}</div>
        <User className="mt-1 h-5 w-5 shrink-0 text-slate-400" />
      </div>
    );
  }

  return (
    <div className="flex gap-2">
      <Bot className="mt-1 h-5 w-5 shrink-0 text-indigo-500" />
      <div className="min-w-0 max-w-[85%] flex-1 rounded-2xl rounded-bl-sm border border-slate-200 bg-white px-4 py-3 shadow-sm">
        {item.kind === "answer" && <AnswerItem item={item} onCommand={onCommand} />}
        {item.kind === "review" && <ReviewItem item={item} />}
        {item.kind === "search" && (
          <div className="space-y-2">
            <div className="flex items-center gap-1 text-xs text-slate-500">
              <SearchIcon className="h-3.5 w-3.5" /> {item.hits.length} passage(s) containing “{item.query}”
            </div>
            {item.hits.length === 0 && <div className="text-sm text-slate-500">No passages contain these words.</div>}
            {item.hits.map((hit, index) => (
              <SourceCard key={index} number={index + 1} source={hit.source} content={hit.content} query={item.query} />
            ))}
          </div>
        )}
        {item.kind === "choices" && (
          <div className="space-y-2 text-sm">
            <div>{item.text}</div>
            <div className="flex flex-wrap gap-1.5">
              {item.documents.map((doc) => (
                <Button key={doc.id} className="text-xs" onClick={() => onCommand(`\\${item.command} ${doc.filename}`)}>
                  {doc.filename}
                </Button>
              ))}
            </div>
          </div>
        )}
        {item.kind === "notice" && (
          item.tone === "error" ? <ErrorBox>{item.text}</ErrorBox> : <div className="whitespace-pre-wrap text-sm text-slate-600">{item.text}</div>
        )}
      </div>
    </div>
  );
}


export default function ChatPage() {
  const { conversationId } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const conversations = useConversations();
  const deleteConversation = useDeleteConversation();

  const [items, setItems] = useState<Item[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [pendingFocus, setPendingFocus] = useState<string[]>([]);

  const activeId = useRef<string | null>(conversationId ?? null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!conversationId) {
      if (activeId.current) { activeId.current = null; setItems([]); }
      return;
    }
    if (activeId.current === conversationId && items.length) return;

    activeId.current = conversationId;
    setLoadingHistory(true);
    api.conversation(conversationId)
      .then((detail) => {
        const history = detail.messages.map((message): Item =>
          message.role === "user"
            ? { kind: "user", text: message.content }
            : { kind: "answer", answer: message.content, sources: message.sources ?? [] },
        );
        const summary: Item[] = detail.summary
          ? [{ kind: "notice", text: `What the assistant remembers of the earlier messages:\n${detail.summary}` }]
          : [];
        setItems([...summary, ...history]);
      })
      .catch((error) => setItems([{ kind: "notice", tone: "error", text: errorMessage(error) }]))
      .finally(() => setLoadingHistory(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [items, busy]);

  const add = (...newItems: Item[]) => setItems((current) => [...current, ...newItems]);

  function focus(documentId: string) {
    setPendingFocus((current) => [documentId, ...current.filter((id) => id !== documentId)].slice(0, 3));
  }

  async function runCommand(line: string) {
    const [rawCommand, ...rest] = line.slice(1).split(" ");
    const command = rawCommand.toLowerCase();
    const argument = rest.join(" ").trim();

    if (command === "new") {
      activeId.current = null;
      setItems([]);
      setPendingFocus([]);
      navigate("/chat");
      return;
    }

    if (command === "help" || command === "?") {
      add({ kind: "notice", text: HELP.map(([cmd, text]) => `${cmd.padEnd(24)} ${text}`).join("\n") });
      return;
    }

    if (command === "search") {
      if (!argument) return add({ kind: "notice", text: "Give search text, e.g. \\search website design" });
      const response = await api.search(argument, "keyword");
      return add({ kind: "search", query: argument, hits: response.results.slice(0, 8) });
    }

    if (command === "error" || command === "errors" || command === "correction" || command === "correct") {
      const isError = command.startsWith("error");
      if (!argument) return add({ kind: "notice", text: `Give a filename, e.g. \\${isError ? "error" : "correction"} invoice.png` });

      const { document, choices } = await findDocument(argument);

      if (!document) {
        if (choices?.length) {
          return add({ kind: "choices", text: `Several documents match “${argument}”:`, documents: choices, command: isError ? "error" : "correction" });
        }
        return add({ kind: "notice", text: `No document named like “${argument}”.` });
      }

      focus(document.id);

      if (!isError) {
        navigate(`/documents/${document.id}?edit=1`);
        return;
      }

      if (document.status !== "completed") return add({ kind: "review", document, result: null });

      const result = await api.getResult(document.id);
      if (isDuplicateResult(result)) {
        return add({ kind: "review", document, result: result.original_result, note: "Exact duplicate of an earlier upload; showing the original's review reasons." });
      }
      return add({ kind: "review", document, result });
    }

    add({ kind: "notice", text: `Unknown command “\\${command}”. Type \\help for the list.` });
  }

  async function ask(question: string) {
    const response = await api.ask({
      question,
      conversation_id: activeId.current,
      focus_document_ids: pendingFocus,
    });
    setPendingFocus([]);
    add({ kind: "answer", answer: response.answer, sources: response.sources, meta: response });

    if (activeId.current !== response.conversation_id) {
      activeId.current = response.conversation_id;
      navigate(`/chat/${response.conversation_id}`, { replace: true });
    }
    queryClient.invalidateQueries({ queryKey: keys.conversations });
  }

  async function send(text?: string) {
    const line = (text ?? input).trim();
    if (!line || busy) return;
    if (text === undefined) setInput("");

    const isCommand = line.startsWith("\\") || (line.startsWith("/") && /^\/\w/.test(line));
    add({ kind: "user", text: line });
    setBusy(true);

    try {
      if (isCommand) await runCommand(line.replace(/^\//, "\\"));
      else await ask(line);
    } catch (error) {
      add({ kind: "notice", tone: "error", text: errorMessage(error) });
    } finally {
      setBusy(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void send();
    }
  }

  return (
    <div className="flex h-full">
      <aside className="flex w-64 shrink-0 flex-col border-r border-slate-200 bg-white">
        <div className="p-3">
          <Button variant="primary" className="w-full" onClick={() => void runCommand("\\new")}>
            <MessageSquarePlus className="h-4 w-4" /> New chat
          </Button>
        </div>
        <div className="flex-1 overflow-y-auto px-2 pb-3">
          {conversations.data?.items.length === 0 && (
            <div className="px-2 py-4 text-xs text-slate-400">No conversations yet.</div>
          )}
          {conversations.data?.items.map((conversation) => (
            <div
              key={conversation.id}
              className={cx(
                "group flex items-center gap-1 rounded-md px-2 py-2 text-sm",
                conversation.id === conversationId ? "bg-indigo-50 text-indigo-800" : "text-slate-700 hover:bg-slate-50",
              )}
            >
              <Link to={`/chat/${conversation.id}`} className="min-w-0 flex-1">
                <div className="truncate">{conversation.title ?? "Untitled"}</div>
                <div className="text-xs text-slate-400">{conversation.message_count / 2} question(s) · {timeAgo(conversation.updated_at)}</div>
              </Link>
              <button
                title="Delete conversation"
                className="hidden text-slate-400 hover:text-red-600 group-hover:block"
                onClick={() => {
                  if (!window.confirm("Delete this conversation?")) return;
                  deleteConversation.mutate(conversation.id, {
                    onSuccess: () => { if (conversation.id === conversationId) void runCommand("\\new"); },
                  });
                }}
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))}
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex-1 overflow-y-auto px-6 py-6">
          <div className="mx-auto max-w-3xl space-y-5">
            {loadingHistory && <Spinner label="Loading conversation…" />}

            {!loadingHistory && items.length === 0 && (
              <div className="py-12 text-center">
                <Bot className="mx-auto mb-3 h-10 w-10 text-indigo-400" />
                <h2 className="text-lg font-semibold text-slate-800">Ask about your documents</h2>
                <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">
                  Answers come only from processed documents and cite their sources. Follow-up questions remember the conversation.
                </p>
                <div className="mt-5 flex flex-wrap justify-center gap-2">
                  {["Which invoices need review?", "What was billed to Richard Sanchez?", "\\search website design"].map((example) => (
                    <Button key={example} className="text-xs" onClick={() => void send(example)}>{example}</Button>
                  ))}
                </div>
              </div>
            )}

            {items.map((item, index) => <ItemView key={index} item={item} onCommand={(line) => void send(line)} />)}

            {busy && (
              <div className="flex gap-2">
                <Bot className="mt-1 h-5 w-5 text-indigo-500" />
                <Spinner label="Thinking…" />
              </div>
            )}
            <div ref={bottom} />
          </div>
        </div>

        <div className="border-t border-slate-200 bg-white px-6 py-3">
          <div className="mx-auto max-w-3xl">
            {pendingFocus.length > 0 && (
              <div className="mb-1.5 flex items-center gap-1 text-xs text-slate-500">
                <History className="h-3 w-3" /> Your next question will consider the document(s) you just opened.
              </div>
            )}
            <div className="flex items-end gap-2">
              <textarea
                className="max-h-40 min-h-[2.75rem] flex-1 resize-none rounded-lg border border-slate-300 px-3 py-2.5 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
                rows={1}
                placeholder="Ask a question, or type \error invoice.png, \correction invoice.png, \search text…"
                value={input}
                onChange={(event) => setInput(event.target.value)}
                onKeyDown={onKeyDown}
                disabled={busy}
              />
              <Button variant="primary" className="h-[2.75rem] px-4" onClick={() => void send()} disabled={!input.trim() || busy}>
                <Send className="h-4 w-4" />
              </Button>
            </div>
            <div className="mt-1.5 text-xs text-slate-400">Enter to send · Shift+Enter for a new line · \help for commands</div>
          </div>
        </div>
      </div>
    </div>
  );
}
