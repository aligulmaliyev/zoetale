"use client";

import { ErrorState } from "@/components/error-state";
import { Loading } from "@/components/loading";
import { PageHeader } from "@/components/page-header";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useAuditLog } from "@/hooks/use-admin";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";

/** A before / after value as compact `key: value` text. */
export function changeText(value: Record<string, unknown> | null): string {
  if (value === null) return "";
  return Object.entries(value)
    .map(
      ([key, entry]) =>
        `${key}: ${typeof entry === "object" ? JSON.stringify(entry) : String(entry)}`,
    )
    .join(", ");
}

export function AuditPage() {
  const messages = useMessages();
  const text = messages.audit;
  const { locale } = useLocale();
  const log = useAuditLog();

  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      {log.error && (
        <div className="rounded-card border border-border bg-panel px-4 py-2">
          <ErrorState
            variant="section"
            error={log.error}
            onRetry={() => void log.refetch()}
            isRetrying={log.isFetching}
          />
        </div>
      )}
      {!log.data ? (
        !log.error && <Loading />
      ) : log.data.entries.length === 0 ? (
        <EmptyState body={text.empty} />
      ) : (
        <Card>
          <Table label={text.title} minWidth="min-w-[56rem]">
            <TableHead>
              <Th>{text.time}</Th>
              <Th>{text.actor}</Th>
              <Th>{text.action}</Th>
              <Th>{text.target}</Th>
              <Th>{text.change}</Th>
            </TableHead>
            <tbody>
              {log.data.entries.map((entry) => {
                const before = changeText(entry.before);
                const after = changeText(entry.after);
                return (
                  <Tr key={entry.id}>
                    <Td className="whitespace-nowrap text-muted-strong">
                      {formatDateTime(entry.created_at, locale)}
                    </Td>
                    <Td className="max-w-56 truncate">{entry.actor_email ?? text.system}</Td>
                    <Td className="whitespace-nowrap">
                      {text.actions[entry.action] ?? entry.action}
                    </Td>
                    <Td className="max-w-64 text-xs">
                      <span className="text-muted">{entry.target_type}</span>{" "}
                      <span className="timecode break-all">{entry.target_id}</span>
                    </Td>
                    <Td className="max-w-md text-xs">
                      {before && (
                        <p>
                          <span className="text-muted">{text.before}:</span>{" "}
                          <span className="timecode break-words">{before}</span>
                        </p>
                      )}
                      {after && (
                        <p>
                          <span className="text-muted">{text.after}:</span>{" "}
                          <span className="timecode break-words">{after}</span>
                        </p>
                      )}
                    </Td>
                  </Tr>
                );
              })}
            </tbody>
          </Table>
        </Card>
      )}
    </>
  );
}
