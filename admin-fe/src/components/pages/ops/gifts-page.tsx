"use client";

import { useState, type FormEvent, type ReactNode } from "react";

import { PageHeader, Section } from "@/components/page-header";
import { QueryBody } from "@/components/query-section";
import { ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClasses } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { useGiftChange, useGiftClaims, useGiftEarlyUsers, useGifts } from "@/hooks/use-admin-ops";
import { formatDate, formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type { Locale } from "@/i18n/locales";
import * as api from "@/lib/admin-ops";
import type { GiftEarlyUsersRead, GiftRead } from "@/lib/admin-ops";
import { ApiError } from "@/lib/api-client";
import { csvUrl } from "@/lib/admin-ops";
import { isoToLocal, localToIso } from "@/lib/ops";

type GiftKind = GiftRead["kind"];

/** The form's typed values, shared by "New gift" and "Edit". */
interface GiftDraft {
  nameEn: string;
  nameAz: string;
  credits: string;
  kind: GiftKind;
  code: string;
  maxClaims: string;
  startsAt: string;
  endsAt: string;
  isActive: boolean;
  note: string;
  /** M51 A: the early-user switch (`first_n` only; offered in Edit, with its preview). */
  isAutoGrant: boolean;
}

const EMPTY_DRAFT: GiftDraft = {
  nameEn: "",
  nameAz: "",
  credits: "",
  kind: "first_n",
  code: "",
  maxClaims: "",
  startsAt: "",
  endsAt: "",
  isActive: false,
  note: "",
  isAutoGrant: false,
};

function draftOf(gift: GiftRead): GiftDraft {
  return {
    nameEn: gift.name.en ?? "",
    nameAz: gift.name.az ?? "",
    credits: String(gift.credits),
    kind: gift.kind,
    code: gift.code ?? "",
    maxClaims: gift.max_claims === null ? "" : String(gift.max_claims),
    startsAt: isoToLocal(gift.starts_at),
    endsAt: isoToLocal(gift.ends_at),
    isActive: gift.is_active,
    note: gift.note,
    isAutoGrant: gift.is_auto_grant_existing,
  };
}

function isDraftValid(draft: GiftDraft): boolean {
  if (draft.nameEn.trim() === "" || draft.nameAz.trim() === "") return false;
  if (!(Number(draft.credits) >= 1)) return false;
  if (draft.kind === "first_n") return Number(draft.maxClaims) >= 1;
  return /^[A-Za-z0-9-]{3,32}$/.test(draft.code.trim());
}

function bodyOf(draft: GiftDraft) {
  return {
    name: { en: draft.nameEn.trim(), az: draft.nameAz.trim() },
    credits: Number(draft.credits),
    kind: draft.kind,
    code: draft.kind === "code" ? draft.code.trim().toUpperCase() : null,
    max_claims: draft.maxClaims.trim() === "" ? null : Number(draft.maxClaims),
    starts_at: localToIso(draft.startsAt),
    ends_at: localToIso(draft.endsAt),
    is_active: draft.isActive,
    note: draft.note.trim(),
  };
}

/** "Always", "From 1 Dec", "Until 31 Dec", or "1 Dec – 31 Dec". */
export function giftWindow(gift: GiftRead, locale: Locale, messages: Messages): string {
  const text = messages.ops.gifts;
  const start = gift.starts_at ? formatDate(gift.starts_at, locale) : null;
  const end = gift.ends_at ? formatDate(gift.ends_at, locale) : null;
  if (start && end) return text.between(start, end);
  if (start) return text.from(start);
  if (end) return text.until(end);
  return text.always;
}

/** Whether the gift can be claimed now: active and inside its window. */
export function isGiftLive(gift: GiftRead, now: Date = new Date()): boolean {
  if (!gift.is_active) return false;
  if (gift.starts_at && new Date(gift.starts_at) > now) return false;
  if (gift.ends_at && new Date(gift.ends_at) <= now) return false;
  return true;
}

/** M51 A: "12 existing users will get 500 credits now; 38 slots stay for new sign-ups." */
export function earlyUsersText(
  preview: GiftEarlyUsersRead,
  isLive: boolean,
  locale: Locale,
  messages: Messages,
): string {
  const text = messages.ops.gifts;
  const words = isLive ? text.preview : text.previewLater;
  const cutoff = formatDateTime(preview.cutoff, locale);
  return `${words(preview.will_get, String(preview.credits), preview.slots_left_after)} ${
    preview.is_cutoff_fixed ? text.previewCutoff(cutoff) : text.previewCutoffNow(cutoff)
  }`;
}

/** M51 A2: the live code a 409 `code_gift_live` names; null for any other error. */
function liveCodeOf(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.details.reason !== "code_gift_live") return null;
  const live = error.details.live as { code?: unknown } | undefined;
  return typeof live?.code === "string" ? live.code : "";
}

/** A change refused because another code gift is live: asks, then sends it again with
 * `pause_live_code`. */
interface CodeSwitch {
  live: string;
  next: string;
  retry: () => void;
}

function CodeSwitchDialog({
  pending,
  isConfirming,
  onCancel,
}: {
  pending: CodeSwitch | null;
  isConfirming: boolean;
  onCancel: () => void;
}) {
  const text = useMessages().ops.gifts;
  return (
    <ConfirmDialog
      isOpen={pending !== null}
      title={text.codeLiveTitle}
      confirmLabel={text.codeLiveConfirm}
      confirmVariant="primary"
      isConfirming={isConfirming}
      onCancel={onCancel}
      onConfirm={() => pending?.retry()}
    >
      {pending && text.codeLiveBody(pending.live, pending.next)}
    </ConfirmDialog>
  );
}

/**
 * The content of a row opened under a gift (the editor, the claims, an error): as wide as the
 * visible part of the table and kept at its left edge, so on a narrow screen nothing of it
 * sits off screen while the table scrolls sideways. The widths follow the shell's padding,
 * the sidebar from `lg`, and the cell's own padding.
 */
function RowPanel({ children }: { children: ReactNode }) {
  return (
    <div className="sticky left-3 max-w-[calc(100vw-4.5rem)] lg:max-w-[calc(100vw-21rem)]">
      {children}
    </div>
  );
}

function EarlyUsersPreview({ gift }: { gift: GiftRead }) {
  const messages = useMessages();
  const { locale } = useLocale();
  const preview = useGiftEarlyUsers(gift.id, true);
  if (preview.data) {
    return (
      <p role="status" className="rounded-control bg-info-surface px-3 py-2 text-sm">
        {earlyUsersText(preview.data, isGiftLive(gift), locale, messages)}
      </p>
    );
  }
  if (preview.error) {
    return <ErrorAlert error={preview.error} />;
  }
  return <p className="text-sm text-muted">{messages.ops.gifts.previewLoading}</p>;
}

function GiftFields({
  draft,
  onChange,
  isLocked,
  gift,
}: {
  draft: GiftDraft;
  onChange: (draft: GiftDraft) => void;
  isLocked: boolean;
  /** The saved gift when editing: the early-user switch needs it for its preview. */
  gift?: GiftRead;
}) {
  const messages = useMessages();
  const text = messages.ops.gifts;
  const set = (patch: Partial<GiftDraft>) => onChange({ ...draft, ...patch });
  const input = (
    label: string,
    key: keyof GiftDraft,
    type = "text",
    options: { hint?: string; disabled?: boolean } = {},
  ) => (
    <Field label={label} hint={options.hint}>
      {(props) => (
        <input
          {...props}
          type={type}
          value={String(draft[key])}
          disabled={options.disabled}
          onChange={(event) => set({ [key]: event.target.value } as Partial<GiftDraft>)}
          className={INPUT_CLASSES}
        />
      )}
    </Field>
  );
  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-3 sm:grid-cols-3">
        {input(text.nameEn, "nameEn")}
        {input(text.nameAz, "nameAz")}
        {input(text.credits, "credits", "number", { disabled: isLocked })}
        <Field label={text.kind}>
          {(props) => (
            <select
              {...props}
              value={draft.kind}
              disabled={isLocked}
              onChange={(event) => set({ kind: event.target.value as GiftKind })}
              className={INPUT_CLASSES}
            >
              {(["first_n", "code"] as const).map((kind) => (
                <option key={kind} value={kind}>
                  {text.kinds[kind]}
                </option>
              ))}
            </select>
          )}
        </Field>
        {draft.kind === "code" &&
          input(text.code, "code", "text", { hint: text.codeHint, disabled: isLocked })}
        {input(text.maxClaims, "maxClaims", "number", { hint: text.maxClaimsHint })}
        {input(text.startsAt, "startsAt", "datetime-local")}
        {input(text.endsAt, "endsAt", "datetime-local")}
        {input(messages.ops.note, "note")}
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={draft.isActive}
          onChange={(event) => set({ isActive: event.target.checked })}
        />
        {text.activeNow}
      </label>
      {draft.kind === "first_n" &&
        (gift ? (
          <div className="flex flex-col gap-2">
            <label className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={draft.isAutoGrant}
                onChange={(event) => set({ isAutoGrant: event.target.checked })}
              />
              <span className="flex flex-col gap-0.5">
                {text.autoGrant}
                <span className="text-xs text-muted">{text.autoGrantHint}</span>
              </span>
            </label>
            {draft.isAutoGrant && <EarlyUsersPreview gift={gift} />}
          </div>
        ) : (
          <p className="text-xs text-muted">{text.autoGrantNew}</p>
        ))}
      {isLocked && <p className="text-xs text-muted">{text.lockedHint}</p>}
    </div>
  );
}

function NewGift() {
  const text = useMessages().ops.gifts;
  const { showToast } = useToast();
  const create = useGiftChange(api.createGift);
  const [draft, setDraft] = useState(EMPTY_DRAFT);
  const [codeSwitch, setCodeSwitch] = useState<CodeSwitch | null>(null);

  function send(pauseLiveCode: boolean) {
    const body = bodyOf(draft);
    create.mutate(pauseLiveCode ? { ...body, pause_live_code: true } : body, {
      onSuccess: () => {
        setDraft(EMPTY_DRAFT);
        showToast({ tone: "success", message: text.created, duration: 4000 });
      },
      onError: (error) => {
        const live = liveCodeOf(error);
        if (live !== null && !pauseLiveCode) {
          setCodeSwitch({ live, next: body.code ?? "", retry: () => send(true) });
        }
      },
      onSettled: () => {
        if (pauseLiveCode) setCodeSwitch(null);
      },
    });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    send(false);
  }

  return (
    <Section id="new-gift" title={text.newTitle}>
      <form onSubmit={submit} className="flex flex-col gap-3 p-4">
        <GiftFields draft={draft} onChange={setDraft} isLocked={false} />
        <div>
          <Button
            type="submit"
            variant="primary"
            isLoading={create.isPending}
            disabled={!isDraftValid(draft)}
          >
            {text.create}
          </Button>
        </div>
        {create.error && liveCodeOf(create.error) === null && (
          <ErrorAlert error={create.error} onDismiss={() => create.reset()} />
        )}
      </form>
      <CodeSwitchDialog
        pending={codeSwitch}
        isConfirming={create.isPending}
        onCancel={() => {
          setCodeSwitch(null);
          create.reset();
        }}
      />
    </Section>
  );
}

function GiftClaims({ gift }: { gift: GiftRead }) {
  const text = useMessages().ops.gifts;
  const { locale } = useLocale();
  const claims = useGiftClaims(gift.id);
  return (
    <QueryBody query={claims}>
      {(data) =>
        data.length === 0 ? (
          <p className="py-2 text-sm text-muted">{text.noClaims}</p>
        ) : (
          <ul className="flex flex-col gap-1 text-sm">
            {data.map((claim) => (
              <li key={claim.id} className="flex flex-wrap justify-between gap-2">
                <span className="flex flex-wrap items-center gap-2">
                  {claim.email ?? text.deletedAccount}
                  <Badge tone={claim.is_automatic ? "info" : "neutral"}>
                    {claim.is_automatic ? text.claimKinds.automatic : text.claimKinds.claimed}
                  </Badge>
                </span>
                <span className="timecode text-muted-strong">
                  {formatDateTime(claim.claimed_at, locale)}
                </span>
              </li>
            ))}
          </ul>
        )
      }
    </QueryBody>
  );
}

/** How much of a limited gift is taken. */
function ClaimsBar({ claimed, max }: { claimed: number; max: number }) {
  const text = useMessages().ops.gifts;
  const percent = Math.min(100, Math.round((claimed / max) * 100));
  return (
    <div
      role="progressbar"
      aria-label={text.claimed}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={claimed}
      aria-valuetext={`${claimed} / ${max}`}
      className="mt-1 ml-auto h-1.5 w-20 overflow-hidden rounded-pill bg-surface-raised"
    >
      <div className="h-full rounded-pill bg-info" style={{ width: `${percent}%` }} />
    </div>
  );
}

function GiftRow({ gift }: { gift: GiftRead }) {
  const messages = useMessages();
  const text = messages.ops.gifts;
  const { locale } = useLocale();
  const { showToast } = useToast();
  const toggle = useGiftChange(
    ({ isActive, pauseLiveCode }: { isActive: boolean; pauseLiveCode: boolean }) =>
      api.updateGift(
        gift.id,
        pauseLiveCode ? { is_active: isActive, pause_live_code: true } : { is_active: isActive },
      ),
  );
  const save = useGiftChange(
    ({ draft, pauseLiveCode }: { draft: GiftDraft; pauseLiveCode: boolean }) => {
      const body = bodyOf(draft);
      const isAutoGrant = draft.kind === "first_n" && draft.isAutoGrant;
      // Once claimed, credits, kind, and code are fixed: send only what may change.
      const changes =
        gift.claims_count > 0
          ? {
              name: body.name,
              max_claims: body.max_claims,
              starts_at: body.starts_at,
              ends_at: body.ends_at,
              is_active: body.is_active,
              note: body.note,
            }
          : body;
      return api.updateGift(gift.id, {
        ...changes,
        ...(isAutoGrant !== gift.is_auto_grant_existing
          ? { is_auto_grant_existing: isAutoGrant }
          : {}),
        ...(pauseLiveCode ? { pause_live_code: true } : {}),
      });
    },
  );
  const [editing, setEditing] = useState<GiftDraft | null>(null);
  const [showsClaims, setShowsClaims] = useState(false);
  const [codeSwitch, setCodeSwitch] = useState<CodeSwitch | null>(null);
  const [isConfirmingAuto, setIsConfirmingAuto] = useState(false);
  const earlyUsers = useGiftEarlyUsers(gift.id, isConfirmingAuto);
  const visibleError = [toggle.error, save.error].find(
    (candidate) => candidate && liveCodeOf(candidate) === null,
  );

  function askToSwitch(error: unknown, next: string, retry: () => void) {
    const live = liveCodeOf(error);
    if (live !== null) setCodeSwitch({ live, next, retry });
  }

  function setActive(isActive: boolean, pauseLiveCode = false) {
    toggle.mutate(
      { isActive, pauseLiveCode },
      {
        onError: (error) => {
          if (!pauseLiveCode) askToSwitch(error, gift.code ?? "", () => setActive(isActive, true));
        },
        onSettled: () => {
          if (pauseLiveCode) setCodeSwitch(null);
        },
      },
    );
  }

  function saveDraft(draft: GiftDraft, pauseLiveCode = false) {
    save.mutate(
      { draft, pauseLiveCode },
      {
        onSuccess: () => {
          setEditing(null);
          showToast({ tone: "success", message: text.saved, duration: 4000 });
        },
        onError: (error) => {
          if (!pauseLiveCode) {
            const next = draft.code.trim().toUpperCase() || (gift.code ?? "");
            askToSwitch(error, next, () => saveDraft(draft, true));
          }
        },
        onSettled: () => {
          setIsConfirmingAuto(false);
          if (pauseLiveCode) setCodeSwitch(null);
        },
      },
    );
  }

  return (
    <>
      <Tr>
        <Td className="font-medium">
          {gift.name[locale] ?? gift.name.en ?? ""}
          {gift.code && <span className="timecode block text-xs text-muted">{gift.code}</span>}
          {gift.is_auto_grant_existing && (
            <span className="mt-1 block">
              <Badge tone="info">{text.autoGrantOn}</Badge>
            </span>
          )}
        </Td>
        <Td>{text.kinds[gift.kind]}</Td>
        <Td className="timecode text-right">{gift.credits}</Td>
        <Td className="timecode text-right">
          {gift.claims_count} / {gift.max_claims ?? "∞"}
          {gift.max_claims !== null && (
            <ClaimsBar claimed={gift.claims_count} max={gift.max_claims} />
          )}
          {gift.automatic_claims_count > 0 && (
            <span className="block text-xs text-muted">
              {text.automaticCount(gift.automatic_claims_count)}
            </span>
          )}
        </Td>
        <Td className="timecode text-right">{gift.total_credits}</Td>
        <Td className="whitespace-nowrap text-muted-strong">
          {giftWindow(gift, locale, messages)}
        </Td>
        <Td>
          <Badge tone={gift.is_active ? "success" : "neutral"}>
            {gift.is_active ? text.active : text.paused}
          </Badge>
        </Td>
        <Td>
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              isLoading={toggle.isPending}
              onClick={() => setActive(!gift.is_active)}
            >
              {gift.is_active ? text.pause : text.resume}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setEditing(draftOf(gift))}>
              {text.edit}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setShowsClaims(!showsClaims)}>
              {showsClaims ? text.hideClaims : text.claims}
            </Button>
            <a
              href={csvUrl(`/admin/gifts/${gift.id}/claims.csv`)}
              className={buttonClasses("ghost", "sm")}
            >
              {messages.ops.csv}
            </a>
          </div>
        </Td>
      </Tr>
      {editing && (
        <Tr>
          <Td colSpan={8}>
            <RowPanel>
              <form
                className="flex flex-col gap-3 py-2"
                onSubmit={(event) => {
                  event.preventDefault();
                  const isTurningOn =
                    editing.kind === "first_n" &&
                    editing.isAutoGrant &&
                    !gift.is_auto_grant_existing;
                  if (isTurningOn) setIsConfirmingAuto(true);
                  else saveDraft(editing);
                }}
              >
                <GiftFields
                  draft={editing}
                  onChange={setEditing}
                  isLocked={gift.claims_count > 0}
                  gift={gift}
                />
                <div className="flex gap-2">
                  <Button
                    type="submit"
                    variant="primary"
                    size="sm"
                    isLoading={save.isPending}
                    disabled={!isDraftValid(editing)}
                  >
                    {text.save}
                  </Button>
                  <Button size="sm" onClick={() => setEditing(null)}>
                    {text.cancel}
                  </Button>
                </div>
              </form>
            </RowPanel>
          </Td>
        </Tr>
      )}
      {showsClaims && (
        <Tr>
          <Td colSpan={8}>
            <RowPanel>
              <GiftClaims gift={gift} />
            </RowPanel>
          </Td>
        </Tr>
      )}
      {visibleError && (
        <Tr>
          <Td colSpan={8}>
            <RowPanel>
              <ErrorAlert
                error={visibleError}
                onDismiss={() => {
                  toggle.reset();
                  save.reset();
                }}
              />
            </RowPanel>
          </Td>
        </Tr>
      )}
      <CodeSwitchDialog
        pending={codeSwitch}
        isConfirming={toggle.isPending || save.isPending}
        onCancel={() => {
          setCodeSwitch(null);
          toggle.reset();
          save.reset();
        }}
      />
      <ConfirmDialog
        isOpen={isConfirmingAuto}
        title={text.turnOnTitle}
        confirmLabel={text.turnOn}
        confirmVariant="primary"
        isConfirming={save.isPending}
        isConfirmDisabled={!earlyUsers.data}
        onCancel={() => setIsConfirmingAuto(false)}
        onConfirm={() => {
          if (editing) saveDraft(editing);
        }}
      >
        {earlyUsers.data
          ? earlyUsersText(earlyUsers.data, isGiftLive(gift), locale, messages)
          : text.previewLoading}
      </ConfirmDialog>
    </>
  );
}

/** M47: gifts of free credits: the launch gift for the first users, and codes. */
export function GiftsPage() {
  const messages = useMessages();
  const text = messages.ops.gifts;
  const gifts = useGifts();
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <NewGift />
      <Section id="gifts" title={text.title}>
        <QueryBody query={gifts}>
          {(data) =>
            data.length === 0 ? (
              <p className="px-4 py-6 text-sm text-muted">{text.empty}</p>
            ) : (
              <Table label={text.title} minWidth="min-w-[60rem]">
                <TableHead>
                  <Th>{messages.ops.gifts.title}</Th>
                  <Th>{text.kind}</Th>
                  <Th className="text-right">{text.credits}</Th>
                  <Th className="text-right">{text.claimed}</Th>
                  <Th className="text-right">{text.given}</Th>
                  <Th>{text.window}</Th>
                  <Th>{messages.ops.status}</Th>
                  <Th>
                    <span className="sr-only">{messages.ops.actions}</span>
                  </Th>
                </TableHead>
                <tbody>
                  {data.map((gift) => (
                    <GiftRow key={gift.id} gift={gift} />
                  ))}
                </tbody>
              </Table>
            )
          }
        </QueryBody>
      </Section>
    </>
  );
}
