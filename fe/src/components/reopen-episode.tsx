"use client";

import { useState } from "react";

import { InvalidationNotice } from "@/components/invalidation-notice";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { useReopenEpisode } from "@/hooks/use-episode";
import { useMessages } from "@/i18n/locale-provider";
import type { InvalidationRead, ProjectRead } from "@/lib/api-client";

/**
 * A completed episode is frozen: this banner explains it and offers "Reopen" behind a
 * confirmation. After reopening, it lists what changed since the episode was completed.
 */
export function ReopenEpisode({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const reopen = useReopenEpisode(project.id);
  const [isConfirming, setIsConfirming] = useState(false);
  const [result, setResult] = useState<InvalidationRead[] | null>(null);

  if (project.stage !== "completed") {
    if (result === null) {
      return null;
    }
    const changed = result.filter((item) => item.reason === "changed_since_completed");
    return changed.length > 0 ? (
      <InvalidationNotice invalidations={result} onDismiss={() => setResult(null)} />
    ) : (
      <Alert tone="info" onDismiss={() => setResult(null)}>
        {messages.episode.reopenedNothing}
      </Alert>
    );
  }

  return (
    <>
      <Alert tone="success" title={messages.episode.completedTitle}>
        <p>{messages.episode.completedBody}</p>
        <Button
          size="sm"
          className="mt-2"
          onClick={() => setIsConfirming(true)}
          isLoading={reopen.isPending}
        >
          {reopen.isPending ? messages.episode.reopening : messages.episode.reopen}
        </Button>
      </Alert>
      {reopen.error && <ErrorAlert error={reopen.error} onDismiss={() => reopen.reset()} />}
      <ConfirmDialog
        isOpen={isConfirming}
        title={messages.episode.reopenTitle}
        confirmLabel={messages.episode.reopenConfirm}
        confirmVariant="primary"
        isConfirming={reopen.isPending}
        onConfirm={() =>
          reopen.mutate(undefined, {
            onSuccess: (changed) => setResult(changed.invalidations),
            onSettled: () => setIsConfirming(false),
          })
        }
        onCancel={() => setIsConfirming(false)}
      >
        {messages.episode.reopenBody}
      </ConfirmDialog>
    </>
  );
}
