"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { PageHeader, Section } from "@/components/page-header";
import { Pager } from "@/components/pager";
import { QueryBody } from "@/components/query-section";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button, FOCUS_RING, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { INPUT_CLASSES } from "@/components/ui/field";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import {
  useEmailPreview,
  useEmails,
  useEmailTemplates,
  useSendTestEmail,
} from "@/hooks/use-admin-ops";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { queryString } from "@/lib/api-client";
import type { EmailKind, EmailLogFilters, EmailStatus, EmailTemplateRead } from "@/lib/admin-ops";

const KINDS: readonly EmailKind[] = [
  "welcome",
  "video_ready",
  "export_ready",
  "work_paused",
  "credits_returned",
  "credits_gifted",
  "credits_removed",
  "balance_low",
  "account_deleted",
  "admin_digest",
  "admin_alert",
];
const STATUSES: readonly EmailStatus[] = [
  "queued",
  "sending",
  "sent",
  "failed",
  "suppressed",
  "skipped",
];
const STATUS_TONES: Record<EmailStatus, BadgeTone> = {
  queued: "info",
  sending: "info",
  sent: "success",
  failed: "danger",
  suppressed: "warning",
  skipped: "neutral",
};
// The email's own width is 600 px; the frame shows it whole with the page around it.
const PREVIEW_HEIGHT_PX = 760;

function filtersFrom(params: URLSearchParams): EmailLogFilters {
  return {
    kind: KINDS.find((kind) => kind === params.get("kind")) ?? null,
    status: STATUSES.find((status) => status === params.get("status")) ?? null,
    page: Math.max(1, Number(params.get("page")) || 1),
  };
}

/** M50: every email with sample data (HTML and plain text), a test to oneself, and the log
 * of what was queued and sent. The address keeps the chosen template and the filters. */
export function EmailsPage() {
  const text = useMessages().ops.emails;
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const filters = filtersFrom(params);
  const template = KINDS.find((kind) => kind === params.get("template")) ?? "welcome";
  const log = useEmails(filters);

  function go(next: Partial<EmailLogFilters & { template: EmailKind }>) {
    const merged = { template, ...filters, page: 1, ...next };
    router.replace(
      `${pathname}${queryString({
        template: merged.template === "welcome" ? null : merged.template,
        kind: merged.kind,
        status: merged.status,
        page: merged.page > 1 ? merged.page : null,
      })}`,
      { scroll: false },
    );
  }

  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      {log.data && (
        <Alert tone={log.data.is_email_enabled ? "success" : "info"}>
          {log.data.is_email_enabled ? text.sendingOn(log.data.provider) : text.sendingOff}
        </Alert>
      )}
      <Templates
        selected={template}
        onSelect={(kind) => go({ template: kind, page: filters.page })}
      />
      <EmailLog filters={filters} onChange={go} />
    </>
  );
}

function Templates({
  selected,
  onSelect,
}: {
  selected: EmailKind;
  onSelect: (kind: EmailKind) => void;
}) {
  const messages = useMessages();
  const text = messages.ops.emails;
  const templates = useEmailTemplates();
  const sendTest = useSendTestEmail();
  const { showToast } = useToast();

  return (
    <Section
      id="email-templates"
      title={text.templatesTitle}
      actions={
        <Button
          size="sm"
          isLoading={sendTest.isPending}
          disabled={sendTest.isPending}
          onClick={() =>
            sendTest.mutate(selected, {
              onSuccess: (queued) =>
                showToast({
                  tone: "success",
                  message: queued.is_email_enabled
                    ? text.testQueued(queued.to_address)
                    : text.testSkipped(queued.to_address),
                }),
            })
          }
        >
          {sendTest.isPending ? text.sendingTest : text.sendTest}
        </Button>
      }
    >
      {sendTest.error && (
        <div className="px-4 pt-4">
          <ErrorAlert error={sendTest.error} onDismiss={() => sendTest.reset()} />
        </div>
      )}
      <QueryBody query={templates}>
        {(data) => (
          <div className="grid gap-4 p-4 lg:grid-cols-[15rem_minmax(0,1fr)]">
            <ul className="flex flex-col gap-1" aria-label={text.templatesTitle}>
              {data.map((item) => (
                <li key={item.kind}>
                  <TemplateButton
                    item={item}
                    isSelected={item.kind === selected}
                    onSelect={() => onSelect(item.kind)}
                  />
                </li>
              ))}
            </ul>
            <Preview kind={selected} />
          </div>
        )}
      </QueryBody>
    </Section>
  );
}

function TemplateButton({
  item,
  isSelected,
  onSelect,
}: {
  item: EmailTemplateRead;
  isSelected: boolean;
  onSelect: () => void;
}) {
  const text = useMessages().ops.emails;
  return (
    <button
      type="button"
      aria-pressed={isSelected}
      onClick={onSelect}
      className={`flex w-full flex-col items-start gap-0.5 rounded-control px-3 py-2 text-left text-sm ${FOCUS_RING} ${
        isSelected
          ? "bg-primary-soft text-primary-ink"
          : "text-muted-strong hover:bg-surface-subtle hover:text-foreground"
      }`}
    >
      <span className="font-medium">{text.kinds[item.kind]}</span>
      <span className="text-xs text-muted">{text.categories[item.category]}</span>
    </button>
  );
}

function Preview({ kind }: { kind: EmailKind }) {
  const text = useMessages().ops.emails;
  const preview = useEmailPreview(kind);
  const [isText, setIsText] = useState(false);

  return (
    <div className="flex min-w-0 flex-col gap-3" aria-busy={preview.isFetching || undefined}>
      <QueryBody query={preview}>
        {(data) => (
          <>
            <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-sm">
              <dt className="slate">{text.from}</dt>
              <dd className="timecode min-w-0 break-words">{data.sender}</dd>
              <dt className="slate">{text.subject}</dt>
              <dd className="min-w-0 font-medium break-words">{data.subject}</dd>
              <dt className="slate">{text.preheader}</dt>
              <dd className="min-w-0 break-words text-muted-strong">{data.preheader}</dd>
            </dl>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-2">
                <Badge tone="neutral">{text.categories[data.category]}</Badge>
                <Badge tone={data.can_turn_off ? "info" : "neutral"}>
                  {data.can_turn_off ? text.canTurnOff : text.alwaysSent}
                </Badge>
              </div>
              <div
                className="flex gap-1"
                role="group"
                aria-label={text.previewLabel(text.kinds[kind])}
              >
                <Button
                  size="sm"
                  variant={isText ? "ghost" : "secondary"}
                  aria-pressed={!isText}
                  onClick={() => setIsText(false)}
                >
                  {text.showEmail}
                </Button>
                <Button
                  size="sm"
                  variant={isText ? "secondary" : "ghost"}
                  aria-pressed={isText}
                  onClick={() => setIsText(true)}
                >
                  {text.showText}
                </Button>
              </div>
            </div>
            {isText ? (
              <pre className="max-h-[47.5rem] overflow-auto rounded-card border border-border bg-panel p-4 text-xs whitespace-pre-wrap">
                {data.text}
              </pre>
            ) : (
              // The email is the server's own HTML: shown in a frame with no scripts, forms,
              // or same-origin access, as a mail client would.
              <iframe
                title={text.previewLabel(text.kinds[kind])}
                srcDoc={data.html}
                sandbox=""
                className="w-full rounded-card border border-border bg-white"
                style={{ height: PREVIEW_HEIGHT_PX }}
              />
            )}
          </>
        )}
      </QueryBody>
    </div>
  );
}

function EmailLog({
  filters,
  onChange,
}: {
  filters: EmailLogFilters;
  onChange: (next: Partial<EmailLogFilters>) => void;
}) {
  const messages = useMessages();
  const text = messages.ops.emails;
  const { locale } = useLocale();
  const log = useEmails(filters);

  return (
    <Section id="email-log" title={text.logTitle}>
      <div className="grid gap-3 border-b border-divider p-4 sm:grid-cols-2 lg:grid-cols-4">
        <select
          aria-label={text.kind}
          value={filters.kind ?? ""}
          onChange={(event) =>
            onChange({ kind: KINDS.find((kind) => kind === event.target.value) ?? null })
          }
          className={INPUT_CLASSES}
        >
          <option value="">{messages.ops.anyKind}</option>
          {KINDS.map((kind) => (
            <option key={kind} value={kind}>
              {text.kinds[kind]}
            </option>
          ))}
        </select>
        <select
          aria-label={messages.ops.status}
          value={filters.status ?? ""}
          onChange={(event) =>
            onChange({
              status: STATUSES.find((status) => status === event.target.value) ?? null,
            })
          }
          className={INPUT_CLASSES}
        >
          <option value="">{messages.ops.anyStatus}</option>
          {STATUSES.map((status) => (
            <option key={status} value={status}>
              {text.statuses[status]}
            </option>
          ))}
        </select>
      </div>
      <QueryBody query={log}>
        {(data) =>
          data.items.length === 0 ? (
            <div className="p-4">
              <EmptyState body={text.empty} />
            </div>
          ) : (
            <div aria-busy={log.isFetching || undefined}>
              <Table label={text.logTitle} minWidth="min-w-[60rem]">
                <TableHead>
                  <Th>{text.created}</Th>
                  <Th>{text.kind}</Th>
                  <Th>{text.to}</Th>
                  <Th>{text.subject}</Th>
                  <Th>{messages.ops.status}</Th>
                  <Th className="text-right">{text.attempts}</Th>
                  <Th>{text.sentAt}</Th>
                </TableHead>
                <tbody>
                  {data.items.map((row) => (
                    <Tr key={row.id}>
                      <Td className="whitespace-nowrap text-muted-strong">
                        {formatDateTime(row.created_at, locale)}
                      </Td>
                      <Td className="whitespace-nowrap">
                        {text.kinds[row.kind]}
                        {row.is_test && (
                          <span className="ml-2">
                            <Badge tone="accent">{text.test}</Badge>
                          </span>
                        )}
                      </Td>
                      <Td className="timecode max-w-56">
                        {row.user_id ? (
                          <Link
                            href={`/users/${row.user_id}`}
                            className={`block truncate ${INLINE_LINK_CLASSES}`}
                          >
                            {row.to_address}
                          </Link>
                        ) : (
                          <span className="block truncate">{row.to_address}</span>
                        )}
                      </Td>
                      <Td className="max-w-72">
                        <span className="block truncate">{row.subject || "—"}</span>
                      </Td>
                      <Td className="max-w-72">
                        <Badge tone={STATUS_TONES[row.status]}>{text.statuses[row.status]}</Badge>
                        {row.error && (
                          <span className="mt-1 block text-xs break-words text-muted">
                            {row.error}
                          </span>
                        )}
                      </Td>
                      <Td className="timecode text-right">{row.attempts}</Td>
                      <Td className="whitespace-nowrap text-muted-strong">
                        {row.sent_at ? formatDateTime(row.sent_at, locale) : "—"}
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
              <Pager
                offset={(data.page - 1) * data.page_size}
                limit={data.page_size}
                total={data.total}
                shown={data.items.length}
                isLoading={log.isFetching}
                onChange={(offset) => onChange({ page: Math.floor(offset / data.page_size) + 1 })}
              />
            </div>
          )
        }
      </QueryBody>
    </Section>
  );
}
