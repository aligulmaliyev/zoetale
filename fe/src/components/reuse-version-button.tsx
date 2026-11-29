"use client";

import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useReuseVersion } from "@/hooks/use-project";
import { formatList } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { ReusableKind } from "@/lib/api-client";
import { changedInputs } from "@/lib/version-reuse";

export type ReuseTarget =
  { kind: ReusableKind; sceneId: string } | { kind: "line_audio"; lineId: string };

/** M36: "Use this version again" on a draft current version that has a file: it goes back
 * to review without a new (paid) generation when nothing it was made from changed;
 * otherwise the card names what changed. */
export function ReuseVersionButton({
  projectId,
  target,
  isDisabled = false,
}: {
  projectId: string;
  target: ReuseTarget;
  isDisabled?: boolean;
}) {
  const messages = useMessages();
  const { locale } = useLocale();
  const reuse = useReuseVersion(projectId);
  const changed = changedInputs(reuse.error);
  return (
    <div className="flex flex-col items-end gap-2">
      <Button
        size="sm"
        onClick={() => reuse.mutate(target)}
        isLoading={reuse.isPending}
        disabled={isDisabled}
        title={messages.reuse.hint}
      >
        {reuse.isPending ? messages.reuse.using : messages.reuse.button}
      </Button>
      {changed !== null ? (
        <Alert tone="warning" title={messages.reuse.changedTitle}>
          {changed.length > 0
            ? messages.reuse.changed(
                formatList(
                  changed.map((input) => messages.reuse.inputs[input]),
                  locale,
                ),
              )
            : messages.reuse.changedUnknown}
        </Alert>
      ) : (
        reuse.error && <ErrorAlert error={reuse.error} onDismiss={() => reuse.reset()} />
      )}
    </div>
  );
}
