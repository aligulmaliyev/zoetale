"use client";

import { ErrorState } from "@/components/error-state";
import { useState, type FormEvent } from "react";

import { Loading } from "@/components/loading";
import { ApproveOldestForm, InvitesSection } from "@/components/pages/ops/invites-section";
import { PageHeader, Section } from "@/components/page-header";
import { WaitlistStatusBadge } from "@/components/status-badge";
import { ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import {
  useAccessGrants,
  useAddAccessGrant,
  useDecideWaitlist,
  useRemoveAccessGrant,
  useWaitlist,
} from "@/hooks/use-admin";
import { formatDate, formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { AccessGrantRead, WaitlistStatus } from "@/lib/api-client";

const WAITLIST_FILTERS = ["pending", "approved", "dismissed", "all"] as const;
type WaitlistFilter = (typeof WAITLIST_FILTERS)[number];

function AddGrantForm() {
  const messages = useMessages();
  const text = messages.access;
  const { showToast } = useToast();
  const add = useAddAccessGrant();
  const [email, setEmail] = useState("");
  const [note, setNote] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    add.mutate(
      { email: email.trim(), note: note.trim() },
      {
        onSuccess: () => {
          setEmail("");
          setNote("");
          showToast({ tone: "success", message: text.added, duration: 4000 });
        },
      },
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 border-b border-divider p-4">
      <h3 className="text-sm font-semibold">{text.addTitle}</h3>
      <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] md:items-end">
        <Field label={text.email}>
          {(props) => (
            <input
              {...props}
              type="email"
              required
              value={email}
              maxLength={254}
              autoComplete="off"
              onChange={(event) => setEmail(event.target.value)}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
        <Field label={text.note}>
          {(props) => (
            <input
              {...props}
              type="text"
              value={note}
              maxLength={300}
              placeholder={text.notePlaceholder}
              onChange={(event) => setNote(event.target.value)}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
        <Button
          type="submit"
          variant="primary"
          className="h-10"
          isLoading={add.isPending}
          disabled={email.trim() === ""}
        >
          {add.isPending ? text.adding : text.add}
        </Button>
      </div>
      {add.error && <ErrorAlert error={add.error} onDismiss={() => add.reset()} />}
    </form>
  );
}

function GrantsSection() {
  const messages = useMessages();
  const text = messages.access;
  const { locale } = useLocale();
  const { showToast } = useToast();
  const grants = useAccessGrants();
  const remove = useRemoveAccessGrant();
  const [removing, setRemoving] = useState<AccessGrantRead | null>(null);

  return (
    <Section id="grants" title={text.grantsTitle}>
      <AddGrantForm />
      {grants.error && (
        <div className="p-4">
          <div className="rounded-card border border-border bg-panel px-4 py-2">
            <ErrorState
              variant="section"
              error={grants.error}
              onRetry={() => void grants.refetch()}
              isRetrying={grants.isFetching}
            />
          </div>
        </div>
      )}
      {remove.error && (
        <div className="p-4">
          <ErrorAlert error={remove.error} onDismiss={() => remove.reset()} />
        </div>
      )}
      {!grants.data ? (
        !grants.error && <Loading />
      ) : grants.data.length === 0 ? (
        <p className="px-4 py-6 text-sm text-muted">{text.emptyGrants}</p>
      ) : (
        <Table label={text.grantsTitle} minWidth="min-w-[48rem]">
          <TableHead>
            <Th>{text.email}</Th>
            <Th>{text.note}</Th>
            <Th>{text.invitedBy}</Th>
            <Th>{text.created}</Th>
            <Th>{text.hasSignedIn}</Th>
            <Th>
              <span className="sr-only">{text.actions}</span>
            </Th>
          </TableHead>
          <tbody>
            {grants.data.map((grant) => (
              <Tr key={grant.id}>
                <Td className="font-medium break-all">{grant.email}</Td>
                <Td className="max-w-64 text-muted-strong">{grant.note}</Td>
                <Td className="text-muted-strong">{grant.invited_by_email ?? "—"}</Td>
                <Td className="whitespace-nowrap text-muted-strong">
                  {formatDate(grant.created_at, locale)}
                </Td>
                <Td>{grant.has_signed_in ? messages.common.yes : messages.common.no}</Td>
                <Td className="text-right">
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={text.removeLabel(grant.email)}
                    onClick={() => setRemoving(grant)}
                  >
                    {text.remove}
                  </Button>
                </Td>
              </Tr>
            ))}
          </tbody>
        </Table>
      )}
      <ConfirmDialog
        isOpen={removing !== null}
        title={text.removeTitle}
        confirmLabel={text.remove}
        isConfirming={remove.isPending}
        onCancel={() => setRemoving(null)}
        onConfirm={() => {
          if (removing === null) return;
          remove.mutate(removing.id, {
            onSuccess: () => {
              setRemoving(null);
              showToast({
                tone: "success",
                message: text.removed,
                duration: 4000,
              });
            },
            onError: () => setRemoving(null),
          });
        }}
      >
        {removing ? text.removeBody(removing.email) : null}
      </ConfirmDialog>
    </Section>
  );
}

function WaitlistSection() {
  const messages = useMessages();
  const text = messages.access;
  const { locale } = useLocale();
  const { showToast } = useToast();
  const [filter, setFilter] = useState<WaitlistFilter>("pending");
  const status: WaitlistStatus | null = filter === "all" ? null : filter;
  const waitlist = useWaitlist(status);
  const decide = useDecideWaitlist();
  const decidingId = decide.isPending ? decide.variables?.requestId : null;

  return (
    <Section
      id="waitlist"
      title={text.waitlistTitle}
      actions={
        <label className="flex items-center gap-2 text-sm">
          <span className="text-muted-strong">{text.statusFilter}</span>
          <select
            value={filter}
            onChange={(event) => setFilter(event.target.value as WaitlistFilter)}
            className={`${INPUT_CLASSES} h-8 w-auto py-0`}
          >
            {WAITLIST_FILTERS.map((option) => (
              <option key={option} value={option}>
                {option === "all" ? messages.common.all : messages.waitlistStatuses[option]}
              </option>
            ))}
          </select>
        </label>
      }
    >
      {waitlist.error && (
        <div className="p-4">
          <div className="rounded-card border border-border bg-panel px-4 py-2">
            <ErrorState
              variant="section"
              error={waitlist.error}
              onRetry={() => void waitlist.refetch()}
              isRetrying={waitlist.isFetching}
            />
          </div>
        </div>
      )}
      {filter === "pending" && <ApproveOldestForm />}
      {decide.error && (
        <div className="p-4">
          <ErrorAlert error={decide.error} onDismiss={() => decide.reset()} />
        </div>
      )}
      {!waitlist.data ? (
        !waitlist.error && <Loading />
      ) : waitlist.data.length === 0 ? (
        <p className="px-4 py-6 text-sm text-muted">{text.emptyWaitlist}</p>
      ) : (
        <Table label={text.waitlistTitle} minWidth="min-w-[68rem]">
          <TableHead>
            <Th>{text.name}</Th>
            <Th>{text.email}</Th>
            <Th>{text.wants}</Th>
            <Th>{text.company}</Th>
            <Th>{text.language}</Th>
            <Th>{messages.ops.invites.source}</Th>
            <Th>{text.requested}</Th>
            <Th>{text.status}</Th>
            <Th>
              <span className="sr-only">{text.actions}</span>
            </Th>
          </TableHead>
          <tbody>
            {waitlist.data.map((request) => (
              <Tr key={request.id}>
                <Td className="font-medium">{request.name}</Td>
                <Td className="break-all">{request.email}</Td>
                <Td className="max-w-80 text-muted-strong">{request.wants}</Td>
                <Td className="text-muted-strong">{request.company}</Td>
                <Td className="timecode text-xs">{request.locale}</Td>
                <Td className="max-w-48 text-xs text-muted-strong">
                  {Object.keys(request.source ?? {}).length === 0
                    ? "—"
                    : Object.entries(request.source ?? {}).map(([key, value]) => (
                        <span key={key} className="block truncate" title={`${key}: ${value}`}>
                          <span className="timecode">{key}</span> {value}
                        </span>
                      ))}
                </Td>
                <Td className="whitespace-nowrap text-muted-strong">
                  {formatDateTime(request.created_at, locale)}
                </Td>
                <Td>
                  <div className="flex flex-wrap gap-1">
                    <WaitlistStatusBadge status={request.status} />
                    {request.has_access && request.status !== "approved" && (
                      <Badge tone="success">{text.hasAccess}</Badge>
                    )}
                  </div>
                </Td>
                <Td className="text-right whitespace-nowrap">
                  {request.status === "pending" && (
                    <div className="flex justify-end gap-2">
                      <Button
                        size="sm"
                        variant="primary"
                        aria-label={text.approveLabel(request.email)}
                        isLoading={decidingId === request.id && decide.variables?.approve}
                        disabled={decide.isPending}
                        onClick={() =>
                          decide.mutate(
                            { requestId: request.id, approve: true },
                            {
                              onSuccess: () =>
                                showToast({
                                  tone: "success",
                                  message: text.approved,
                                  duration: 4000,
                                }),
                            },
                          )
                        }
                      >
                        {text.approve}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={text.dismissLabel(request.email)}
                        isLoading={decidingId === request.id && !decide.variables?.approve}
                        disabled={decide.isPending}
                        onClick={() =>
                          decide.mutate(
                            { requestId: request.id, approve: false },
                            {
                              onSuccess: () =>
                                showToast({
                                  tone: "success",
                                  message: text.dismissed,
                                  duration: 4000,
                                }),
                            },
                          )
                        }
                      >
                        {text.dismiss}
                      </Button>
                    </div>
                  )}
                </Td>
              </Tr>
            ))}
          </tbody>
        </Table>
      )}
    </Section>
  );
}

export function AccessPage() {
  const messages = useMessages();
  return (
    <>
      <PageHeader title={messages.access.title} intro={messages.access.intro} />
      <WaitlistSection />
      <InvitesSection />
      <GrantsSection />
    </>
  );
}
