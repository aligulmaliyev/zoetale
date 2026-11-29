"use client";

import { Alert, ErrorAlert } from "@/components/ui/alert";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Icon } from "@/components/ui/icon";
import { Spinner } from "@/components/ui/spinner";
import { useDeleteItems, useDeletionPreview } from "@/hooks/use-deletion";
import { useMessages } from "@/i18n/locale-provider";
import type { DeletionRef, DeletionResult } from "@/lib/api-client";
import { deletableRefs } from "@/lib/deletion";
import { formatBytes } from "@/lib/export";

/**
 * The size line of a single delete confirmation: "Frees 12 MB.", or why the item cannot be
 * deleted now. Asks the server only while the dialog is open.
 */
export function DeletionSize({ item, isOpen }: { item: DeletionRef; isOpen: boolean }) {
  const text = useMessages().deletion;
  const preview = useDeletionPreview([item], { enabled: isOpen });
  const found = preview.data?.items[0];
  if (!isOpen || preview.isError) {
    return null;
  }
  if (!found) {
    return (
      <span className="mt-3 flex items-center gap-2 text-xs text-muted">
        <Spinner />
        {text.counting}
      </span>
    );
  }
  if (found.problem !== null) {
    return (
      <span className="mt-3 block">
        <Alert tone="warning" title={text.cannotDelete}>
          {found.problem}
        </Alert>
      </span>
    );
  }
  return (
    <span className="timecode mt-3 block text-xs font-medium text-foreground">
      {text.frees(formatBytes(found.bytes))}
    </span>
  );
}

export interface NamedRef extends DeletionRef {
  name: string;
}

/**
 * Deleting several things at once: the preview lists each one's size and which cannot go
 * now (and why), with the total; confirming deletes the ones that can.
 */
export function BulkDeleteDialog({
  items,
  isOpen,
  onCancel,
  onDeleted,
}: {
  items: NamedRef[];
  isOpen: boolean;
  onCancel: () => void;
  onDeleted: (result: DeletionResult) => void;
}) {
  const text = useMessages().deletion;
  const refs = items.map(({ type, id }) => ({ type, id }));
  const preview = useDeletionPreview(refs, { enabled: isOpen });
  const remove = useDeleteItems();
  const deletable = preview.data ? deletableRefs(preview.data) : [];

  return (
    <ConfirmDialog
      isOpen={isOpen}
      title={text.bulkTitle(items.length)}
      confirmLabel={text.bulkConfirm(deletable.length)}
      isConfirming={remove.isPending}
      isConfirmDisabled={deletable.length === 0}
      onConfirm={() =>
        remove.mutate(deletable, {
          onSuccess: (result) => {
            remove.reset();
            onDeleted(result);
          },
        })
      }
      onCancel={() => {
        remove.reset();
        onCancel();
      }}
    >
      <span className="flex flex-col gap-3">
        <span>{text.bulkIntro}</span>
        {preview.error && <ErrorAlert error={preview.error} />}
        {remove.error && <ErrorAlert error={remove.error} onDismiss={() => remove.reset()} />}
        {!preview.data && !preview.error && (
          <span className="flex items-center gap-2 text-xs text-muted">
            <Spinner />
            {text.counting}
          </span>
        )}
        {preview.data && (
          <>
            <span className="block max-h-64 overflow-y-auto rounded-control border border-border">
              <ul className="divide-y divide-border">
                {preview.data.items.map((item) => (
                  <li key={`${item.type}:${item.id}`} className="flex flex-col gap-1 px-3 py-2">
                    <span className="flex items-start justify-between gap-3">
                      <span className="min-w-0 break-words text-foreground">{item.name}</span>
                      <span className="timecode shrink-0 text-xs text-muted">
                        {item.problem === null ? formatBytes(item.bytes) : text.cannotDelete}
                      </span>
                    </span>
                    {item.problem !== null && (
                      <span className="flex items-start gap-1.5 text-xs text-accent-foreground">
                        <Icon name="alert" className="mt-0.5 size-3.5 shrink-0" />
                        {item.problem}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </span>
            <span className="timecode font-medium text-foreground">
              {deletable.length === 0
                ? text.nothingToDelete
                : text.bulkTotal(formatBytes(preview.data.total_bytes))}
            </span>
          </>
        )}
      </span>
    </ConfirmDialog>
  );
}

/** What a bulk deletion did: how much it freed, and what it skipped and why. */
export function DeletionResultAlert({
  result,
  onDismiss,
}: {
  result: DeletionResult;
  onDismiss: () => void;
}) {
  const text = useMessages().deletion;
  return (
    <Alert
      tone={result.skipped.length > 0 ? "warning" : "success"}
      title={text.resultDeleted(result.deleted.length, formatBytes(result.freed_bytes))}
      onDismiss={onDismiss}
    >
      {result.skipped.length > 0 && (
        <>
          <span className="font-medium">{text.resultSkipped}</span>
          <ul className="mt-1 flex list-disc flex-col gap-1 pl-5">
            {result.skipped.map((item) => (
              <li key={`${item.type}:${item.id}`}>{text.skippedItem(item.name, item.reason)}</li>
            ))}
          </ul>
        </>
      )}
    </Alert>
  );
}
