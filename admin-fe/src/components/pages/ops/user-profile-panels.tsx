"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { CreditsOf } from "@/components/credits";
import { FlagUserDialog } from "@/components/flag-user-dialog";
import { SubscriptionStatusBadge } from "@/components/ops-badges";
import { Section } from "@/components/page-header";
import { Detail, QueryBody } from "@/components/query-section";
import { ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import {
  useChangeCredits,
  useProfileChange,
  useUserCredits,
  useUserProfile,
  useUserWork,
} from "@/hooks/use-admin-ops";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import * as api from "@/lib/admin-ops";
import type { AdminUserProfile } from "@/lib/admin-ops";
import { formatUsd } from "@/lib/money";
import { formatValue, parseList, parseValue } from "@/lib/ops";

function PlanAndMoney({ profile }: { profile: AdminUserProfile }) {
  const messages = useMessages();
  const text = messages.ops.profile;
  const { locale } = useLocale();
  return (
    <Section id="user-plan" title={text.planTitle}>
      <dl className="grid gap-4 p-4 sm:grid-cols-2 xl:grid-cols-3">
        <Detail label={text.plan}>
          <span className="timecode">{profile.plan_code}</span>
        </Detail>
        <Detail label={text.subscription}>
          {profile.subscription ? (
            <Link
              href={`/subscriptions/${profile.subscription.id}`}
              className={`inline-flex items-center gap-2 ${INLINE_LINK_CLASSES}`}
            >
              <SubscriptionStatusBadge status={profile.subscription.status} />
              <span className="timecode">{formatUsd(profile.subscription.amount_usd)}</span>
            </Link>
          ) : (
            text.noSubscription
          )}
        </Detail>
        <Detail label={text.renders}>
          <span className="timecode">{profile.render_count}</span>
        </Detail>
        <Detail label={text.revenue}>
          <span className="timecode">{formatUsd(profile.revenue_usd)}</span>
        </Detail>
        <Detail label={text.cost}>
          <span className="timecode">{formatUsd(profile.cost_usd)}</span>{" "}
          <CreditsOf usd={profile.cost_usd} />
        </Detail>
        <Detail label={text.margin}>
          <span className={`timecode ${Number(profile.margin_usd) < 0 ? "text-danger" : ""}`}>
            {formatUsd(profile.margin_usd)}
          </span>
        </Detail>
        <Detail label={text.lastActivity}>
          {profile.last_activity_at
            ? formatDateTime(profile.last_activity_at, locale)
            : messages.common.never}
        </Detail>
      </dl>
    </Section>
  );
}

function CreditsPanel({ userId }: { userId: string }) {
  const messages = useMessages();
  const text = messages.ops.userCredits;
  const { locale } = useLocale();
  const { showToast } = useToast();
  const credits = useUserCredits(userId);
  const change = useChangeCredits(userId);
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [direction, setDirection] = useState<"grant" | "deduct" | null>(null);
  const isValid =
    Number.isInteger(Number(amount)) && Number(amount) > 0 && reason.trim().length >= 3;

  function confirm() {
    if (!direction) return;
    change.mutate(
      { direction, credits: Number(amount), reason: reason.trim() },
      {
        onSuccess: () => {
          setAmount("");
          setReason("");
          showToast({ tone: "success", message: text.changed, duration: 4000 });
        },
        onSettled: () => setDirection(null),
      },
    );
  }

  return (
    <Section id="user-credits" title={text.title}>
      <QueryBody query={credits}>
        {(data) => (
          <div className="flex flex-col gap-4 p-4">
            {data.is_unlimited ? (
              <Badge tone="info">{text.unlimited}</Badge>
            ) : (
              <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <Detail label={text.available}>
                  <span className="timecode text-lg">{data.available}</span>
                </Detail>
                <Detail label={text.monthly}>
                  <span className="timecode">{data.monthly}</span>
                </Detail>
                <Detail label={text.lasting}>
                  <span className="timecode">{data.lasting}</span>
                </Detail>
                <Detail label={text.held}>
                  <span className="timecode">{data.held}</span>
                </Detail>
              </dl>
            )}
            <div className="grid gap-3 sm:grid-cols-[8rem_minmax(0,1fr)]">
              <Field label={messages.ops.credits.credits}>
                {(props) => (
                  <input
                    {...props}
                    type="number"
                    min={1}
                    value={amount}
                    onChange={(event) => setAmount(event.target.value)}
                    className={INPUT_CLASSES}
                  />
                )}
              </Field>
              <Field label={messages.ops.reason} hint={messages.ops.reasonHint}>
                {(props) => (
                  <input
                    {...props}
                    maxLength={200}
                    value={reason}
                    onChange={(event) => setReason(event.target.value)}
                    className={INPUT_CLASSES}
                  />
                )}
              </Field>
            </div>
            <p className="text-xs text-muted">{text.deductNote}</p>
            <div className="flex gap-2">
              <Button
                size="sm"
                variant="primary"
                disabled={!isValid}
                onClick={() => setDirection("grant")}
              >
                {text.grant}
              </Button>
              <Button size="sm" disabled={!isValid} onClick={() => setDirection("deduct")}>
                {text.deduct}
              </Button>
            </div>
            {change.error && <ErrorAlert error={change.error} onDismiss={() => change.reset()} />}
            <h3 className="slate">{text.ledgerTitle}</h3>
            {data.entries.length === 0 ? (
              <p className="text-sm text-muted">{text.noEntries}</p>
            ) : (
              <Table label={text.ledgerTitle} minWidth="min-w-[36rem]">
                <TableHead>
                  <Th>{messages.ops.created}</Th>
                  <Th>{text.kind}</Th>
                  <Th>{text.bucket}</Th>
                  <Th className="text-right">{text.change}</Th>
                  <Th>{messages.ops.note}</Th>
                  <Th>{text.by}</Th>
                </TableHead>
                <tbody>
                  {data.entries.map((entry) => (
                    <Tr key={entry.id}>
                      <Td className="whitespace-nowrap text-muted-strong">
                        {formatDateTime(entry.created_at, locale)}
                      </Td>
                      <Td>{text.entryKinds[entry.kind]}</Td>
                      <Td>{entry.bucket === "monthly" ? text.monthly : text.lasting}</Td>
                      <Td
                        className={`timecode text-right ${entry.delta < 0 ? "text-danger" : "text-success"}`}
                      >
                        {entry.delta > 0 ? `+${entry.delta}` : entry.delta}
                      </Td>
                      <Td className="max-w-56 truncate text-xs" title={entry.note}>
                        {entry.note || "—"}
                      </Td>
                      <Td className="text-xs">{entry.actor_email ?? "—"}</Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            )}
          </div>
        )}
      </QueryBody>
      <ConfirmDialog
        isOpen={direction !== null}
        title={direction === "deduct" ? text.deduct : text.grant}
        confirmLabel={direction === "deduct" ? text.deduct : text.grant}
        confirmVariant={direction === "deduct" ? "danger" : "primary"}
        isConfirming={change.isPending}
        onCancel={() => setDirection(null)}
        onConfirm={confirm}
      >
        <p className="timecode">
          {direction === "deduct" ? "−" : "+"}
          {amount}
        </p>
        <p>{reason}</p>
      </ConfirmDialog>
    </Section>
  );
}

function SignIns({ profile }: { profile: AdminUserProfile }) {
  const text = useMessages().ops.profile;
  const { locale } = useLocale();
  return (
    <Section id="user-sign-ins" title={text.signInsTitle}>
      {profile.sign_ins.length === 0 ? (
        <p className="px-4 py-6 text-sm text-muted">{text.noSignIns}</p>
      ) : (
        <Table label={text.signInsTitle} minWidth="min-w-[40rem]">
          <TableHead>
            <Th>{text.when}</Th>
            <Th>{text.scope}</Th>
            <Th>{text.method}</Th>
            <Th>{text.country}</Th>
            <Th>{text.agent}</Th>
          </TableHead>
          <tbody>
            {profile.sign_ins.map((row, index) => (
              <Tr key={`${row.created_at}-${index}`}>
                <Td className="whitespace-nowrap text-muted-strong">
                  {formatDateTime(row.created_at, locale)}
                </Td>
                <Td>{text.scopes[row.scope]}</Td>
                <Td>{text.methods[row.method as keyof typeof text.methods] ?? row.method}</Td>
                <Td className="timecode">{row.country || "—"}</Td>
                <Td className="max-w-64 truncate text-xs text-muted" title={row.user_agent}>
                  {row.user_agent || "—"}
                </Td>
              </Tr>
            ))}
          </tbody>
        </Table>
      )}
    </Section>
  );
}

function Notes({ profile, userId }: { profile: AdminUserProfile; userId: string }) {
  const messages = useMessages();
  const text = messages.ops.profile;
  const { locale } = useLocale();
  const { showToast } = useToast();
  const [body, setBody] = useState("");
  const add = useProfileChange(userId, (note: string) => api.addUserNote(userId, note));
  const remove = useProfileChange(userId, (noteId: string) => api.deleteUserNote(userId, noteId));
  function submit(event: FormEvent) {
    event.preventDefault();
    add.mutate(body.trim(), {
      onSuccess: () => {
        setBody("");
        showToast({ tone: "success", message: messages.ops.saved, duration: 3000 });
      },
    });
  }
  return (
    <Section id="user-notes" title={text.notesTitle}>
      <div className="flex flex-col gap-3 p-4">
        {profile.notes.length === 0 ? (
          <p className="text-sm text-muted">{text.noNotes}</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {profile.notes.map((note) => (
              <li key={note.id} className="rounded-control border border-divider p-3 text-sm">
                <p className="whitespace-pre-wrap">{note.body}</p>
                <div className="mt-2 flex items-center justify-between gap-2 text-xs text-muted">
                  <span>
                    {note.author_email ?? "—"} · {formatDateTime(note.created_at, locale)}
                  </span>
                  <Button
                    size="sm"
                    variant="ghost"
                    isLoading={remove.isPending && remove.variables === note.id}
                    onClick={() => remove.mutate(note.id)}
                  >
                    {text.deleteNote}
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
        <form onSubmit={submit} className="flex flex-col gap-2">
          <textarea
            aria-label={text.addNote}
            placeholder={text.notePlaceholder}
            rows={3}
            maxLength={2000}
            value={body}
            onChange={(event) => setBody(event.target.value)}
            className={`${INPUT_CLASSES} h-auto py-2`}
          />
          <div>
            <Button type="submit" size="sm" isLoading={add.isPending} disabled={body.trim() === ""}>
              {text.addNote}
            </Button>
          </div>
        </form>
        {(add.error ?? remove.error) && (
          <ErrorAlert
            error={add.error ?? remove.error}
            onDismiss={() => {
              add.reset();
              remove.reset();
            }}
          />
        )}
      </div>
    </Section>
  );
}

function Tags({ profile, userId }: { profile: AdminUserProfile; userId: string }) {
  const messages = useMessages();
  const text = messages.ops.profile;
  const { showToast } = useToast();
  const [value, setValue] = useState(profile.tags.join(", "));
  const save = useProfileChange(userId, (tags: string[]) => api.setUserTags(userId, tags));
  return (
    <Section id="user-tags" title={text.tagsTitle}>
      <form
        className="flex flex-col gap-3 p-4"
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate(
            parseList(value).map((tag) => tag.toLowerCase()),
            {
              onSuccess: () =>
                showToast({ tone: "success", message: messages.ops.saved, duration: 3000 }),
            },
          );
        }}
      >
        {profile.tags.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {profile.tags.map((tag) => (
              <Badge
                key={tag}
                tone={tag === messages.ops.content.flaggedTag ? "danger" : "neutral"}
              >
                {tag}
              </Badge>
            ))}
          </div>
        )}
        <Field label={text.tagsTitle} hint={text.tagsHint}>
          {(props) => (
            <input
              {...props}
              value={value}
              onChange={(event) => setValue(event.target.value)}
              className={`${INPUT_CLASSES} timecode`}
            />
          )}
        </Field>
        <div>
          <Button type="submit" size="sm" isLoading={save.isPending}>
            {text.saveTags}
          </Button>
        </div>
        {save.error && <ErrorAlert error={save.error} onDismiss={() => save.reset()} />}
      </form>
    </Section>
  );
}

function Entitlements({ profile, userId }: { profile: AdminUserProfile; userId: string }) {
  const messages = useMessages();
  const text = messages.ops.profile;
  const { showToast } = useToast();
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      profile.entitlements.map((row) => [
        row.key,
        row.override === null ? "" : formatValue(row.override),
      ]),
    ),
  );
  const save = useProfileChange(userId, (body: Record<string, unknown>) =>
    api.setUserEntitlements(userId, body),
  );

  function submit(event: FormEvent) {
    event.preventDefault();
    const body = Object.fromEntries(
      profile.entitlements.map((row) => [row.key, parseValue(values[row.key] ?? "")]),
    );
    save.mutate(body, {
      onSuccess: () => showToast({ tone: "success", message: messages.ops.saved, duration: 3000 }),
    });
  }

  return (
    <Section id="user-entitlements" title={text.entitlementsTitle}>
      <form onSubmit={submit} className="flex flex-col gap-3 p-4">
        <p className="text-xs text-muted">{text.entitlementsIntro}</p>
        <ul className="flex flex-col gap-2">
          {profile.entitlements.map((row) => (
            <li
              key={row.key}
              className="grid grid-cols-[minmax(0,1fr)_7rem] items-center gap-2 text-sm"
            >
              <label htmlFor={`entitlement-${row.key}`} className="min-w-0">
                {text.entitlementKeys[row.key as keyof typeof text.entitlementKeys] ?? row.key}
                <span className="timecode block truncate text-xs text-muted">
                  {text.effective}: {formatValue(row.effective)}
                </span>
              </label>
              <input
                id={`entitlement-${row.key}`}
                placeholder={text.override}
                value={values[row.key] ?? ""}
                onChange={(event) =>
                  setValues((current) => ({ ...current, [row.key]: event.target.value }))
                }
                className={`${INPUT_CLASSES} timecode`}
              />
            </li>
          ))}
        </ul>
        <div>
          <Button type="submit" size="sm" isLoading={save.isPending}>
            {text.saveEntitlements}
          </Button>
        </div>
        {save.error && <ErrorAlert error={save.error} onDismiss={() => save.reset()} />}
      </form>
    </Section>
  );
}

function Work({ userId }: { userId: string }) {
  const messages = useMessages();
  const text = messages.ops.profile;
  const { locale } = useLocale();
  const [isOpen, setIsOpen] = useState(false);
  const work = useUserWork(userId, isOpen);
  return (
    <Section id="user-work" title={text.workTitle}>
      <div className="flex flex-col gap-3 p-4">
        <p className="text-xs text-muted">{text.workIntro}</p>
        {!isOpen ? (
          <div>
            <Button size="sm" onClick={() => setIsOpen(true)}>
              {text.showWork}
            </Button>
          </div>
        ) : (
          <QueryBody query={work}>
            {(data) =>
              data.items.length === 0 ? (
                <p className="text-sm text-muted">{text.noWork}</p>
              ) : (
                <ul className="flex flex-col divide-y divide-divider">
                  {data.items.map((item) => (
                    <li
                      key={item.id}
                      className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm"
                    >
                      <span className="min-w-0">
                        {item.kind === "series" ? (
                          <span className="font-medium">{item.title}</span>
                        ) : (
                          <Link
                            href={`/projects/${item.id}`}
                            className={`font-medium ${INLINE_LINK_CLASSES}`}
                          >
                            {item.title}
                          </Link>
                        )}
                        <span className="block text-xs text-muted">
                          {text.kinds[item.kind as keyof typeof text.kinds] ?? item.kind}
                          {item.stage && ` · ${messages.stages[item.stage]}`}
                        </span>
                      </span>
                      <span className="text-xs text-muted">
                        {formatDateTime(item.updated_at, locale)}
                      </span>
                    </li>
                  ))}
                </ul>
              )
            }
          </QueryBody>
        )}
      </div>
    </Section>
  );
}

function FlagButton({ userId, isFlagged }: { userId: string; isFlagged: boolean }) {
  const messages = useMessages();
  const [isOpen, setIsOpen] = useState(false);
  if (isFlagged) return <Badge tone="danger">{messages.ops.content.flaggedTag}</Badge>;
  return (
    <>
      <Button size="sm" variant="ghost" onClick={() => setIsOpen(true)}>
        {messages.ops.profile.flag}
      </Button>
      {isOpen && <FlagUserDialog userId={userId} onClose={() => setIsOpen(false)} />}
    </>
  );
}

/** M43: the main column's extra sections of a user's page. */
export function UserProfileMain({ userId }: { userId: string }) {
  const profile = useUserProfile(userId);
  return (
    <QueryBody query={profile}>
      {(data) => (
        <>
          <PlanAndMoney profile={data} />
          <CreditsPanel userId={userId} />
          <SignIns profile={data} />
          <Work userId={userId} />
        </>
      )}
    </QueryBody>
  );
}

/** M43: the sidebar's extra sections (notes, tags, overrides, flag). */
export function UserProfileSide({ userId }: { userId: string }) {
  const messages = useMessages();
  const profile = useUserProfile(userId);
  return (
    <QueryBody query={profile}>
      {(data) => (
        <>
          <div className="flex justify-end">
            <FlagButton
              userId={userId}
              isFlagged={data.tags.includes(messages.ops.content.flaggedTag)}
            />
          </div>
          <Notes key={data.notes.length} profile={data} userId={userId} />
          <Tags key={data.tags.join(",")} profile={data} userId={userId} />
          <Entitlements key={JSON.stringify(data.entitlements)} profile={data} userId={userId} />
        </>
      )}
    </QueryBody>
  );
}
