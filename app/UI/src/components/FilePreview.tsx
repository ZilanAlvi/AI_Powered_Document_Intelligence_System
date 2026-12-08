import { ExternalLink, FileWarning } from "lucide-react";
import { useState } from "react";

import { api } from "../api/client";

const IMAGE_TYPES = new Set(["png", "jpg", "jpeg", "webp", "bmp", "gif"]);

export default function FilePreview({ documentId, fileType }: { documentId: string; fileType: string }) {
  const [failed, setFailed] = useState(false);
  const url = api.fileUrl(documentId);
  const type = fileType.toLowerCase();

  const open = (
    <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-indigo-600 hover:underline">
      Open original <ExternalLink className="h-3 w-3" />
    </a>
  );

  if (failed) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center text-sm text-slate-500">
        <FileWarning className="h-8 w-8 text-slate-400" />
        The original file is not available.
      </div>
    );
  }

  if (IMAGE_TYPES.has(type)) {
    return (
      <div className="flex h-full flex-col">
        <div className="flex justify-end px-3 py-2">{open}</div>
        <div className="min-h-0 flex-1 overflow-auto bg-slate-100 p-3">
          <img src={url} alt="Original document" className="mx-auto max-w-full shadow" onError={() => setFailed(true)} />
        </div>
      </div>
    );
  }

  if (type === "pdf") {
    return <iframe src={url} title="Original document" className="h-full w-full bg-slate-100" />;
  }

  return (
    <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center text-sm text-slate-500">
      <FileWarning className="h-8 w-8 text-slate-400" />
      <div>No preview for .{type} files in the browser.</div>
      <div className="text-xs">The extracted content is in the “Text” tab.</div>
      {open}
    </div>
  );
}
