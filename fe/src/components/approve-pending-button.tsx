"use client";

import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useToast } from "@/components/ui/toast";
import { usePageCommands } from "@/hooks/use-page-commands";
import { useApprovePending } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import type { PendingKind, ProjectRead } from "@/lib/api-client";
import { toReadableError } from "@/lib/error-message";
import { countPending } from "@/lib/pending";

interface ApprovePendingButtonProps {
  project: ProjectRead;
  kind: PendingKind;
  /** Approving is not possible right now (e.g. unsaved edits on the page). */
  isDisabled?: boolean;
}

/**
 * The amber "your turn" action of a stage: approves every image, voice line, or clip that
 * waits for review in one request. Hidden while nothing waits.
 */
export function ApprovePendingButton({
  project,
  kind,
  isDisabled = false,
}: ApprovePendingButtonProps) {
  const messages = useMessages();
  const { showToast } = useToast();
  const approve = useApprovePending(project.id, kind);
  const count = countPending(project, kind);

  function approveAll() {
    approve.mutate(undefined, {
      onSuccess: () =>
        showToast({
          tone: "success",
          message: messages.approval.approvedPending(count),
          duration: 4000,
        }),
      onError: (error) => {
        const { title, message } = toReadableError(error, messages);
        showToast({ tone: "error", title: title ?? undefined, message, duration: 0 });
      },
    });
  }

  usePageCommands(
    count > 0 && !isDisabled && !approve.isPending
      ? [
          {
            id: `approve-pending:${kind}`,
            group: "actions",
            label: messages.approval.approvePending(count),
            icon: "check",
            run: approveAll,
          },
        ]
      : [],
  );

  if (count === 0 && !approve.isPending) {
    return null;
  }

  return (
    <Button
      variant="accent"
      isLoading={approve.isPending}
      disabled={isDisabled}
      onClick={approveAll}
    >
      {!approve.isPending && <Icon name="check" />}
      {approve.isPending
        ? messages.approval.approvingPending
        : messages.approval.approvePending(count)}
    </Button>
  );
}
