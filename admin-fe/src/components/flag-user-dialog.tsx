"use client";

import { useState } from "react";

import { ErrorAlert } from "@/components/ui/alert";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { useProfileChange } from "@/hooks/use-admin-ops";
import { useMessages } from "@/i18n/locale-provider";
import { flagUser } from "@/lib/admin-ops";

/** M43: tag a user "flagged" with a note, optionally disabling the account (audited). */
export function FlagUserDialog({
  userId,
  onClose,
  onFlagged,
}: {
  userId: string;
  onClose: () => void;
  onFlagged?: () => void;
}) {
  const text = useMessages().ops.profile;
  const { showToast } = useToast();
  const [note, setNote] = useState("");
  const [disable, setDisable] = useState(false);
  const flag = useProfileChange(userId, () => flagUser(userId, { note: note.trim(), disable }));
  return (
    <ConfirmDialog
      isOpen
      title={text.flagTitle}
      confirmLabel={text.flag}
      confirmVariant={disable ? "danger" : "primary"}
      isConfirming={flag.isPending}
      onCancel={onClose}
      onConfirm={() =>
        flag.mutate(undefined, {
          onSuccess: () => {
            showToast({ tone: "success", message: text.flagged, duration: 4000 });
            onFlagged?.();
            onClose();
          },
        })
      }
    >
      <div className="flex flex-col gap-3">
        <p>{text.flagIntro}</p>
        <Field label={text.flagNote}>
          {(props) => (
            <textarea
              {...props}
              rows={3}
              maxLength={2000}
              value={note}
              onChange={(event) => setNote(event.target.value)}
              className={`${INPUT_CLASSES} h-auto py-2`}
            />
          )}
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={disable}
            onChange={(event) => setDisable(event.target.checked)}
          />
          {text.flagDisable}
        </label>
        {flag.error && <ErrorAlert error={flag.error} onDismiss={() => flag.reset()} />}
      </div>
    </ConfirmDialog>
  );
}
