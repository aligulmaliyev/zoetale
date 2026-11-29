"use client";

import Link from "next/link";
import { useState } from "react";

import { StorageBar } from "@/components/storage-bar";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button, FOCUS_RING, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Spinner } from "@/components/ui/spinner";
import { useCleanup, useRunCleanup } from "@/hooks/use-deletion";
import { formatDate } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { CleanupGroup, CleanupResult } from "@/lib/api-client";
import { cleanupKey, cleanupLabel, cleanupSelection, toggled, toggledAll } from "@/lib/deletion";
import { formatBytes } from "@/lib/export";
import { routes } from "@/lib/routes";

const CHECKBOX_CLASSES = `size-4 shrink-0 cursor-pointer accent-primary ${FOCUS_RING}`;

/** Free up space: the old versions that may go, by project and series, chosen and deleted. */
export function CleanupPage() {
  const messages = useMessages();
  const text = messages.cleanup;
  const cleanup = useCleanup();
  const run = useRunCleanup();
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [isConfirming, setIsConfirming] = useState(false);
  const [result, setResult] = useState<CleanupResult | null>(null);

  const groups = cleanup.data?.groups ?? [];
  const allKeys = groups.flatMap((group) => group.versions.map(cleanupKey));
  const choice = cleanupSelection(groups, selected);
  const isAll = allKeys.length > 0 && choice.items.length === allKeys.length;

  return (
    <main id="main" className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-8">
      <div className="flex flex-col gap-2">
        <Link href={routes.account} className={`${INLINE_LINK_CLASSES} w-fit text-sm`}>
          {text.backToAccount}
        </Link>
        <h1 className="text-2xl font-semibold">{text.title}</h1>
        <p className="text-sm text-muted-strong">{text.intro}</p>
        <p className="text-xs text-muted">{text.kept}</p>
      </div>
      <StorageBar />

      {result && (
        <Alert tone="success" onDismiss={() => setResult(null)}>
          <span className="flex flex-col gap-1">
            <span>{text.done(result.deleted_count, formatBytes(result.freed_bytes))}</span>
            {result.skipped_count > 0 && <span>{text.skipped(result.skipped_count)}</span>}
          </span>
        </Alert>
      )}
      {run.error && <ErrorAlert error={run.error} onDismiss={() => run.reset()} />}

      {cleanup.error ? (
        <ErrorAlert error={cleanup.error} />
      ) : !cleanup.data ? (
        <Spinner />
      ) : groups.length === 0 ? (
        <p className="text-sm text-muted">{text.empty}</p>
      ) : (
        <>
          <div className="flex min-h-control flex-wrap items-center justify-between gap-3 border-y border-border py-3">
            <label className="inline-flex items-center gap-2 text-sm text-muted-strong">
              <input
                type="checkbox"
                checked={isAll}
                ref={(input) => {
                  if (input) {
                    input.indeterminate = choice.items.length > 0 && !isAll;
                  }
                }}
                onChange={() => setSelected((current) => toggledAll(current, allKeys))}
                className={CHECKBOX_CLASSES}
              />
              {text.selectAll}
            </label>
            <span className="timecode text-xs text-muted">
              {text.total(formatBytes(cleanup.data.total_bytes))}
            </span>
          </div>
          <ul className="flex flex-col gap-4">
            {groups.map((group) => (
              <CleanupGroupCard
                key={`${group.owner_type}:${group.owner_id}`}
                group={group}
                selected={selected}
                onChange={setSelected}
              />
            ))}
          </ul>
          <div className="sticky bottom-0 flex flex-wrap items-center justify-between gap-3 border-t border-border bg-background py-3">
            <span className="timecode text-sm text-muted-strong">
              {text.selected(choice.items.length, formatBytes(choice.bytes))}
            </span>
            <Button
              variant="danger"
              disabled={choice.items.length === 0}
              onClick={() => setIsConfirming(true)}
            >
              {text.deleteSelected}
            </Button>
          </div>
        </>
      )}

      <ConfirmDialog
        isOpen={isConfirming}
        title={text.confirmTitle}
        confirmLabel={text.confirm}
        isConfirming={run.isPending}
        onConfirm={() =>
          run.mutate(choice.items, {
            onSuccess: (done) => {
              setResult(done);
              setSelected(new Set());
            },
            onSettled: () => setIsConfirming(false),
          })
        }
        onCancel={() => setIsConfirming(false)}
      >
        {text.confirmBody(choice.items.length, formatBytes(choice.bytes))}
      </ConfirmDialog>
    </main>
  );
}

function CleanupGroupCard({
  group,
  selected,
  onChange,
}: {
  group: CleanupGroup;
  selected: ReadonlySet<string>;
  onChange: (next: Set<string>) => void;
}) {
  const messages = useMessages();
  const text = messages.cleanup;
  const { locale } = useLocale();
  const keys = group.versions.map(cleanupKey);
  const chosen = keys.filter((key) => selected.has(key)).length;
  const isAll = chosen === keys.length && keys.length > 0;

  return (
    <li className="flex flex-col rounded-card border border-border bg-surface">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
        <label className="flex min-w-0 items-center gap-3">
          <input
            type="checkbox"
            aria-label={text.selectGroup(group.title)}
            checked={isAll}
            ref={(input) => {
              if (input) {
                input.indeterminate = chosen > 0 && !isAll;
              }
            }}
            onChange={() => onChange(toggledAll(selected, keys))}
            className={CHECKBOX_CLASSES}
          />
          <span className="flex min-w-0 flex-col">
            <span className="text-xs text-muted">{text.ownerTypes[group.owner_type]}</span>
            <span className="truncate font-medium">{group.title}</span>
          </span>
        </label>
        <span className="timecode text-xs text-muted">
          {text.versionCount(group.versions.length)} · {formatBytes(group.bytes)}
        </span>
      </div>
      <ul className="divide-y divide-border">
        {group.versions.map((version) => {
          const key = cleanupKey(version);
          const label = cleanupLabel(version, messages);
          return (
            <li key={key}>
              <label className="flex cursor-pointer items-center gap-3 px-4 py-2 text-sm">
                <input
                  type="checkbox"
                  aria-label={text.selectVersion(label)}
                  checked={selected.has(key)}
                  onChange={() => onChange(toggled(selected, key))}
                  className={CHECKBOX_CLASSES}
                />
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="break-words">{label}</span>
                  <span className="text-xs text-muted">
                    {text.made(formatDate(version.created_at, locale))}
                  </span>
                </span>
                <span className="timecode shrink-0 text-xs text-muted">
                  {formatBytes(version.bytes)}
                </span>
              </label>
            </li>
          );
        })}
      </ul>
    </li>
  );
}
