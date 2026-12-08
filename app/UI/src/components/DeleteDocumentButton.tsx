import { Trash2 } from "lucide-react";

import { errorMessage } from "../api/client";
import { useDeleteDocument } from "../api/hooks";
import { Button } from "./ui";

export default function DeleteDocumentButton({ id, filename, disabled, compact = false, onDeleted }: {
  id: string;
  filename: string;
  disabled?: boolean;
  compact?: boolean;
  onDeleted?: () => void;
}) {
  const remove = useDeleteDocument();

  function confirmAndDelete() {
    const ok = window.confirm(
      `Delete “${filename}”?\n\nThis permanently removes the document, its extracted invoice, ` +
        "line items, corrections, search entries and processing history. This cannot be undone.",
    );
    if (!ok) return;

    remove.mutate(id, {
      onSuccess: () => onDeleted?.(),
      onError: (error) => window.alert(`Could not delete “${filename}”: ${errorMessage(error)}`),
    });
  }

  return (
    <Button
      variant={compact ? "ghost" : "danger"}
      className={compact ? "px-2" : undefined}
      title={disabled ? "Wait until processing has finished" : "Delete this document"}
      disabled={disabled}
      loading={remove.isPending}
      onClick={confirmAndDelete}
    >
      <Trash2 className={compact ? "h-3.5 w-3.5 text-red-500" : "h-4 w-4"} />
      {!compact && "Delete"}
    </Button>
  );
}
