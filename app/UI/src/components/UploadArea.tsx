import { CheckCircle2, Copy, FileUp, XCircle } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { Link } from "react-router";

import { errorMessage } from "../api/client";
import { useUpload } from "../api/hooks";
import type { UploadOutcome } from "../api/types";
import { formatBytes } from "../lib/format";
import { Button, ErrorBox, cx } from "./ui";

const ACCEPT = ".pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.webp,.xlsx,.xls,.csv,.txt,.docx,.pptx,.html,.htm";

function Outcome({ outcome }: { outcome: UploadOutcome }) {
  if (outcome.status === "queued") {
    return (
      <li className="flex items-center gap-2 text-sm">
        <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
        <Link to={`/documents/${outcome.document_id}`} className="font-medium text-slate-800 hover:underline">
          {outcome.filename}
        </Link>
        <span className="text-slate-500">queued for processing · {formatBytes(outcome.size_bytes)}</span>
      </li>
    );
  }

  if (outcome.status === "duplicate") {
    return (
      <li className="flex items-center gap-2 text-sm">
        <Copy className="h-4 w-4 shrink-0 text-violet-600" />
        <span className="font-medium text-slate-800">{outcome.filename}</span>
        <span className="text-slate-500">
          already uploaded as{" "}
          <Link to={`/documents/${outcome.duplicate_of?.document_id}`} className="text-indigo-600 hover:underline">
            {outcome.duplicate_of?.filename}
          </Link>
          ; not processed again
        </span>
      </li>
    );
  }

  return (
    <li className="flex items-center gap-2 text-sm">
      <XCircle className="h-4 w-4 shrink-0 text-red-600" />
      <span className="font-medium text-slate-800">{outcome.filename}</span>
      <span className="text-red-600">{outcome.error}</span>
    </li>
  );
}

export default function UploadArea() {
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [lastFiles, setLastFiles] = useState<File[]>([]);
  const upload = useUpload();

  function send(files: File[], force = false) {
    if (!files.length) return;
    setLastFiles(files);
    upload.mutate({ files, force });
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    send(Array.from(event.dataTransfer.files));
  }

  const outcomes = upload.data?.documents ?? [];
  const duplicates = outcomes.filter((outcome) => outcome.status === "duplicate");

  return (
    <div className="space-y-3">
      <div
        onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        onClick={() => input.current?.click()}
        className={cx(
          "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-6 py-8 text-center transition-colors",
          dragging ? "border-indigo-400 bg-indigo-50" : "border-slate-300 bg-white hover:border-indigo-300 hover:bg-slate-50",
        )}
      >
        <FileUp className="h-8 w-8 text-indigo-500" />
        <div className="text-sm font-medium text-slate-700">
          {upload.isPending ? "Uploading…" : "Drop invoices here, or click to choose files"}
        </div>
        <div className="text-xs text-slate-500">PDF, images (PNG, JPG, TIFF), Excel, CSV · up to 50 MB each</div>
        <input
          ref={input}
          type="file"
          multiple
          accept={ACCEPT}
          className="hidden"
          onChange={(event) => {
            send(Array.from(event.target.files ?? []));
            event.target.value = "";
          }}
        />
      </div>

      {upload.isError && <ErrorBox>{errorMessage(upload.error)}</ErrorBox>}

      {outcomes.length > 0 && (
        <div className="rounded-md border border-slate-200 bg-white px-4 py-3">
          <ul className="space-y-1.5">
            {outcomes.map((outcome, index) => <Outcome key={index} outcome={outcome} />)}
          </ul>
          {duplicates.length > 0 && (
            <Button
              variant="ghost"
              className="mt-2 -ml-2"
              onClick={() => send(lastFiles.filter((file) => duplicates.some((d) => d.filename === file.name)), true)}
            >
              Process the duplicate(s) anyway
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
