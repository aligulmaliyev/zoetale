"use client";

import { useState, type FormEvent } from "react";

import { Section } from "@/components/page-header";
import { QueryBody } from "@/components/query-section";
import { ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import {
  useApproveOldest,
  useCreateInvites,
  useDeleteInvite,
  useInvites,
} from "@/hooks/use-admin-ops";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { InviteRead } from "@/lib/admin-ops";
import { APP_URL } from "@/lib/config";
import { inviteLink, localToIso } from "@/lib/ops";

/** M43: approve the oldest pending waitlist requests at once (each becomes an access grant). */
export function ApproveOldestForm() {
  const messages = useMessages();
  const text = messages.ops.invites;
  const { showToast } = useToast();
  const approve = useApproveOldest();
  const [count, setCount] = useState("10");
  const [isConfirming, setIsConfirming] = useState(false);
  const isValid = Number.isInteger(Number(count)) && Number(count) >= 1 && Number(count) <= 100;
  return (
    <div className="flex flex-col gap-2 border-b border-divider p-4">
      <div className="flex flex-wrap items-end gap-2">
        <Field label={text.approveOldestCount}>
          {(props) => (
            <input
              {...props}
              type="number"
              min={1}
              max={100}
              value={count}
              onChange={(event) => setCount(event.target.value)}
              className={`${INPUT_CLASSES} w-28`}
            />
          )}
        </Field>
        <Button size="sm" disabled={!isValid} onClick={() => setIsConfirming(true)}>
          {text.approveOldest}
        </Button>
      </div>
      {approve.error && <ErrorAlert error={approve.error} onDismiss={() => approve.reset()} />}
      <ConfirmDialog
        isOpen={isConfirming}
        title={text.approveOldestTitle}
        confirmLabel={text.approveOldest}
        isConfirming={approve.isPending}
        onCancel={() => setIsConfirming(false)}
        onConfirm={() =>
          approve.mutate(Number(count), {
            onSuccess: (result) =>
              showToast({
                tone: "success",
                message: text.approvedCount(result.approved),
                duration: 4000,
              }),
            onSettled: () => setIsConfirming(false),
          })
        }
      >
        {text.approveOldestTitle}: <span className="timecode">{count}</span>
      </ConfirmDialog>
    </div>
  );
}

function InviteRow({ invite }: { invite: InviteRead }) {
  const messages = useMessages();
  const text = messages.ops.invites;
  const { locale } = useLocale();
  const { showToast } = useToast();
  const remove = useDeleteInvite();
  const link = inviteLink(APP_URL, invite.code);
  return (
    <Tr>
      <Td className="timecode font-medium">{invite.code}</Td>
      <Td>
        {invite.used_email ? (
          <span className="text-sm">
            {invite.used_email}
            {invite.used_at && (
              <span className="block text-xs text-muted">
                {formatDateTime(invite.used_at, locale)}
              </span>
            )}
          </span>
        ) : (
          <Badge tone="neutral">{text.unused}</Badge>
        )}
      </Td>
      <Td className="whitespace-nowrap text-muted-strong">
        {invite.expires_at ? formatDateTime(invite.expires_at, locale) : "—"}
      </Td>
      <Td className="max-w-48 truncate text-xs text-muted" title={invite.note}>
        {invite.note || "—"}
      </Td>
      <Td>
        {!invite.used_email && (
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              onClick={() =>
                void navigator.clipboard
                  .writeText(link)
                  .then(() => showToast({ tone: "success", message: text.copied, duration: 3000 }))
              }
            >
              {text.copyLink}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              isLoading={remove.isPending}
              onClick={() => remove.mutate(invite.id)}
            >
              {text.delete}
            </Button>
          </div>
        )}
        {remove.error && <ErrorAlert error={remove.error} onDismiss={() => remove.reset()} />}
      </Td>
    </Tr>
  );
}

export function InvitesSection() {
  const messages = useMessages();
  const text = messages.ops.invites;
  const { showToast } = useToast();
  const invites = useInvites();
  const create = useCreateInvites();
  const [count, setCount] = useState("1");
  const [expires, setExpires] = useState("");
  const [note, setNote] = useState("");
  const isValid = Number.isInteger(Number(count)) && Number(count) >= 1 && Number(count) <= 50;

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate(
      { count: Number(count), expires_at: localToIso(expires), note: note.trim() },
      {
        onSuccess: (created) => {
          setNote("");
          showToast({ tone: "success", message: text.created(created.length), duration: 4000 });
        },
      },
    );
  }

  return (
    <Section id="invites" title={text.title}>
      <form onSubmit={submit} className="flex flex-col gap-3 border-b border-divider p-4">
        <p className="text-sm text-muted-strong">{text.intro}</p>
        <div className="grid gap-3 sm:grid-cols-[8rem_14rem_minmax(0,1fr)] sm:items-end">
          <Field label={text.count}>
            {(props) => (
              <input
                {...props}
                type="number"
                min={1}
                max={50}
                value={count}
                onChange={(event) => setCount(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
          <Field label={text.expires}>
            {(props) => (
              <input
                {...props}
                type="datetime-local"
                value={expires}
                onChange={(event) => setExpires(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
          <Field label={messages.ops.note}>
            {(props) => (
              <input
                {...props}
                maxLength={300}
                value={note}
                onChange={(event) => setNote(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
        </div>
        <div>
          <Button
            type="submit"
            size="sm"
            variant="primary"
            isLoading={create.isPending}
            disabled={!isValid}
          >
            {text.create}
          </Button>
        </div>
        {create.error && <ErrorAlert error={create.error} onDismiss={() => create.reset()} />}
      </form>
      <QueryBody query={invites}>
        {(data) =>
          data.length === 0 ? (
            <p className="px-4 py-6 text-sm text-muted">{text.empty}</p>
          ) : (
            <Table label={text.title} minWidth="min-w-[48rem]">
              <TableHead>
                <Th>{text.code}</Th>
                <Th>{text.usedBy}</Th>
                <Th>{text.expires}</Th>
                <Th>{messages.ops.note}</Th>
                <Th>
                  <span className="sr-only">{messages.ops.actions}</span>
                </Th>
              </TableHead>
              <tbody>
                {data.map((invite) => (
                  <InviteRow key={invite.id} invite={invite} />
                ))}
              </tbody>
            </Table>
          )
        }
      </QueryBody>
    </Section>
  );
}
