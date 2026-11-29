"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { PageHeader, Section } from "@/components/page-header";
import { QueryBody } from "@/components/query-section";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button, buttonClasses } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { useNotificationChange, useNotificationsAdmin } from "@/hooks/use-admin-ops";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type { Locale } from "@/i18n/locales";
import { LOCALE_NAMES, LOCALES } from "@/i18n/locales";
import * as api from "@/lib/admin-ops";
import type {
  AdminNotificationRead,
  NotificationAudience,
  NotificationCreate,
  NotificationLevel,
} from "@/lib/admin-ops";
import { localToIso } from "@/lib/ops";

const LEVELS: readonly NotificationLevel[] = ["info", "success", "warning"];
const AUDIENCES: readonly NotificationAudience[] = ["all", "plan", "user"];
const LEVEL_TONES: Record<NotificationLevel, BadgeTone> = {
  info: "info",
  success: "success",
  warning: "warning",
};
const STATUS_TONES: Record<AdminNotificationRead["status"], BadgeTone> = {
  scheduled: "info",
  live: "success",
  ended: "neutral",
};
/** The studio's dot colour of an unread item, by level. */
const LEVEL_DOTS: Record<NotificationLevel, string> = {
  info: "bg-info",
  success: "bg-success",
  warning: "bg-accent",
};
const LINK_PATTERN = /^(\/app(\/\S*)?|https:\/\/\S+)$/;
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

interface Draft {
  title: Record<Locale, string>;
  body: Record<Locale, string>;
  link: string;
  linkLabel: Record<Locale, string>;
  level: NotificationLevel;
  audience: NotificationAudience;
  planCode: string;
  userId: string;
  starts: string;
  ends: string;
  isPopup: boolean;
}

const EMPTY: Draft = {
  title: { en: "", az: "" },
  body: { en: "", az: "" },
  link: "",
  linkLabel: { en: "", az: "" },
  level: "info",
  audience: "all",
  planCode: "",
  userId: "",
  starts: "",
  ends: "",
  isPopup: false,
};

function isFilled(texts: Record<Locale, string>): boolean {
  return LOCALES.every((locale) => texts[locale].trim() !== "");
}

/** Whether the server would take it: both languages, a link with its labels, a target. */
export function isDraftValid(draft: Draft): boolean {
  if (!isFilled(draft.title) || !isFilled(draft.body)) return false;
  const link = draft.link.trim();
  if (link !== "" && (!LINK_PATTERN.test(link) || !isFilled(draft.linkLabel))) return false;
  if (link === "" && LOCALES.some((locale) => draft.linkLabel[locale].trim() !== "")) return false;
  if (draft.audience === "plan" && draft.planCode.trim() === "") return false;
  if (draft.audience === "user" && !UUID_PATTERN.test(draft.userId.trim())) return false;
  return true;
}

function bodyOf(draft: Draft): NotificationCreate {
  const trimmed = (texts: Record<Locale, string>) => ({
    en: texts.en.trim(),
    az: texts.az.trim(),
  });
  const link = draft.link.trim();
  return {
    title: trimmed(draft.title),
    body: trimmed(draft.body),
    link: link === "" ? null : link,
    link_label: link === "" ? null : trimmed(draft.linkLabel),
    level: draft.level,
    audience: draft.audience,
    audience_value: draft.audience === "plan" ? draft.planCode.trim() : null,
    user_id: draft.audience === "user" ? draft.userId.trim() : null,
    is_popup: draft.isPopup,
    starts_at: localToIso(draft.starts),
    ends_at: localToIso(draft.ends),
  };
}

/** "everyone", "the plan creator", "one user (ada@…)". */
function audienceText(
  audience: NotificationAudience,
  value: string | null,
  messages: Messages,
): string {
  const text = messages.ops.notifications;
  if (audience === "plan") return text.onePlan(value ?? "");
  if (audience === "user") return text.oneUser(value ?? "");
  return text.everyone;
}

/** How the bell item and the pop-up will look in the studio, in one of its languages. */
function Preview({ draft }: { draft: Draft }) {
  const messages = useMessages();
  const text = messages.ops.notifications;
  const [language, setLanguage] = useState<Locale>("en");
  const studio = text.studioWords[language];
  const title = draft.title[language].trim();
  const body = draft.body[language].trim();
  const linkLabel = draft.link.trim() === "" ? "" : draft.linkLabel[language].trim();

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="slate text-muted">{text.preview}</p>
        <div role="group" aria-label={text.previewLanguage} className="flex gap-1">
          {LOCALES.map((locale) => (
            <Button
              key={locale}
              size="sm"
              variant={language === locale ? "primary" : "ghost"}
              aria-pressed={language === locale}
              onClick={() => setLanguage(locale)}
            >
              {LOCALE_NAMES[locale]}
            </Button>
          ))}
        </div>
      </div>
      {title === "" ? (
        <p className="text-sm text-muted">{text.previewEmpty}</p>
      ) : (
        <div className="flex flex-col gap-4" lang={language}>
          <div className="flex flex-col gap-1.5">
            <p className="text-xs text-muted">{text.previewBell}</p>
            <div className="rounded-card border border-border-strong bg-surface shadow-mid">
              <p className="border-b border-divider px-3 py-2 text-sm font-semibold">
                {studio.bell}
              </p>
              <div className="flex gap-3 px-3 py-2.5">
                <span
                  aria-hidden="true"
                  className={`mt-1.5 size-[7px] shrink-0 rounded-pill ${LEVEL_DOTS[draft.level]}`}
                />
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="text-sm font-semibold break-words">{title}</span>
                  {body && (
                    <span className="text-xs break-words whitespace-pre-line text-muted-strong">
                      {body}
                    </span>
                  )}
                  <span className="flex flex-wrap gap-x-2 text-2xs text-faint">
                    <span>{studio.now}</span>
                    {linkLabel && <span className="font-medium text-primary-ink">{linkLabel}</span>}
                  </span>
                </span>
              </div>
            </div>
          </div>
          {draft.isPopup && (
            <div className="flex flex-col gap-1.5">
              <p className="text-xs text-muted">{text.previewPopup}</p>
              <div className="flex flex-col items-center gap-4 rounded-card border border-border-strong bg-surface p-5 text-center shadow-high">
                <p className="font-display text-lg font-semibold tracking-[-0.02em] break-words">
                  {title}
                </p>
                {body && (
                  <p className="text-sm break-words whitespace-pre-line text-muted-strong">
                    {body}
                  </p>
                )}
                <div className="flex flex-wrap justify-center gap-2">
                  <span className={buttonClasses(linkLabel ? "secondary" : "primary")}>
                    {studio.gotIt}
                  </span>
                  {linkLabel && <span className={buttonClasses("primary")}>{linkLabel}</span>}
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Compose() {
  const messages = useMessages();
  const text = messages.ops.notifications;
  const { showToast } = useToast();
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [isConfirming, setIsConfirming] = useState(false);
  const create = useNotificationChange(api.createNotification);
  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }));
  const setText = (key: "title" | "body" | "linkLabel", locale: Locale, value: string) =>
    setDraft((current) => ({ ...current, [key]: { ...current[key], [locale]: value } }));

  function submit(event: FormEvent) {
    event.preventDefault();
    if (isDraftValid(draft)) setIsConfirming(true);
  }

  function publish() {
    create.mutate(bodyOf(draft), {
      onSuccess: () => {
        setDraft(EMPTY);
        showToast({ tone: "success", message: text.published, duration: 4000 });
      },
      onSettled: () => setIsConfirming(false),
    });
  }

  const localized = (
    key: "title" | "body" | "linkLabel",
    labels: Record<Locale, string>,
    options: { isLong?: boolean; maxLength: number },
  ) =>
    LOCALES.map((locale) => (
      <Field key={`${key}-${locale}`} label={labels[locale]}>
        {(props) =>
          options.isLong ? (
            <textarea
              {...props}
              rows={3}
              maxLength={options.maxLength}
              value={draft[key][locale]}
              onChange={(event) => setText(key, locale, event.target.value)}
              className={`${INPUT_CLASSES} h-auto py-2`}
            />
          ) : (
            <input
              {...props}
              maxLength={options.maxLength}
              value={draft[key][locale]}
              onChange={(event) => setText(key, locale, event.target.value)}
              className={INPUT_CLASSES}
            />
          )
        }
      </Field>
    ));

  return (
    <Section id="new-notification" title={text.newTitle}>
      <div className="grid gap-6 p-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <form onSubmit={submit} className="flex min-w-0 flex-col gap-3">
          <div className="grid gap-3 sm:grid-cols-2">
            {localized("title", { en: text.titleEn, az: text.titleAz }, { maxLength: 120 })}
            {localized(
              "body",
              { en: text.bodyEn, az: text.bodyAz },
              { isLong: true, maxLength: 1000 },
            )}
            <div className="sm:col-span-2">
              <Field label={text.link} hint={text.linkHint}>
                {(props) => (
                  <input
                    {...props}
                    value={draft.link}
                    onChange={(event) => set({ link: event.target.value })}
                    className={INPUT_CLASSES}
                  />
                )}
              </Field>
            </div>
            {draft.link.trim() !== "" &&
              localized(
                "linkLabel",
                { en: text.linkLabelEn, az: text.linkLabelAz },
                { maxLength: 40 },
              )}
            <Field label={text.level}>
              {(props) => (
                <select
                  {...props}
                  value={draft.level}
                  onChange={(event) => set({ level: event.target.value as NotificationLevel })}
                  className={INPUT_CLASSES}
                >
                  {LEVELS.map((level) => (
                    <option key={level} value={level}>
                      {text.levels[level]}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label={text.audience}>
              {(props) => (
                <select
                  {...props}
                  value={draft.audience}
                  onChange={(event) =>
                    set({ audience: event.target.value as NotificationAudience })
                  }
                  className={INPUT_CLASSES}
                >
                  {AUDIENCES.map((audience) => (
                    <option key={audience} value={audience}>
                      {text.audiences[audience]}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            {draft.audience === "plan" && (
              <Field label={text.planCode}>
                {(props) => (
                  <input
                    {...props}
                    value={draft.planCode}
                    onChange={(event) => set({ planCode: event.target.value })}
                    className={INPUT_CLASSES}
                  />
                )}
              </Field>
            )}
            {draft.audience === "user" && (
              <Field label={text.userId} hint={text.userIdHint}>
                {(props) => (
                  <input
                    {...props}
                    value={draft.userId}
                    onChange={(event) => set({ userId: event.target.value })}
                    className={`${INPUT_CLASSES} timecode`}
                  />
                )}
              </Field>
            )}
            <Field label={text.starts}>
              {(props) => (
                <input
                  {...props}
                  type="datetime-local"
                  value={draft.starts}
                  onChange={(event) => set({ starts: event.target.value })}
                  className={INPUT_CLASSES}
                />
              )}
            </Field>
            <Field label={text.ends}>
              {(props) => (
                <input
                  {...props}
                  type="datetime-local"
                  value={draft.ends}
                  onChange={(event) => set({ ends: event.target.value })}
                  className={INPUT_CLASSES}
                />
              )}
            </Field>
          </div>
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={draft.isPopup}
              onChange={(event) => set({ isPopup: event.target.checked })}
            />
            <span className="flex flex-col gap-0.5">
              {text.isPopup}
              <span className="text-xs text-muted">{text.popupHint}</span>
            </span>
          </label>
          <div>
            <Button type="submit" variant="primary" disabled={!isDraftValid(draft)}>
              {text.publish}
            </Button>
          </div>
          {create.error && <ErrorAlert error={create.error} onDismiss={() => create.reset()} />}
        </form>
        <Preview draft={draft} />
      </div>
      <ConfirmDialog
        isOpen={isConfirming}
        title={text.publishTitle}
        confirmLabel={text.publish}
        confirmVariant="primary"
        isConfirming={create.isPending}
        onCancel={() => setIsConfirming(false)}
        onConfirm={publish}
      >
        {text.publishBody(
          audienceText(
            draft.audience,
            draft.audience === "plan" ? draft.planCode.trim() : draft.userId.trim(),
            messages,
          ),
        )}
      </ConfirmDialog>
    </Section>
  );
}

function NotificationRow({ item }: { item: AdminNotificationRead }) {
  const messages = useMessages();
  const text = messages.ops.notifications;
  const { locale } = useLocale();
  const { showToast } = useToast();
  const [isEnding, setIsEnding] = useState(false);
  const end = useNotificationChange(() => api.endNotification(item.id));
  const target = item.audience === "user" ? (item.user_email ?? item.user_id) : item.audience_value;
  return (
    <>
      <Tr>
        <Td className="max-w-80">
          <span className="block font-medium break-words">
            {item.title[locale] ?? item.title.en}
          </span>
          <span className="line-clamp-2 text-xs break-words text-muted">
            {item.body[locale] ?? item.body.en}
          </span>
        </Td>
        <Td className="whitespace-nowrap">
          {text.audiences[item.audience]}
          {target && <span className="block text-xs text-muted">{target}</span>}
        </Td>
        <Td>
          <Badge tone={LEVEL_TONES[item.level]}>{text.levels[item.level]}</Badge>
        </Td>
        <Td>{item.is_popup ? messages.common.yes : messages.common.no}</Td>
        <Td className="timecode text-xs whitespace-nowrap text-muted-strong">
          {formatDateTime(item.starts_at, locale)}
          {item.ends_at && <span className="block">– {formatDateTime(item.ends_at, locale)}</span>}
        </Td>
        <Td>
          <Badge tone={STATUS_TONES[item.status]}>{text.statuses[item.status]}</Badge>
        </Td>
        <Td className="timecode text-right">{item.seen_count}</Td>
        <Td className="timecode text-right">{item.read_count}</Td>
        <Td className="text-xs text-muted-strong">
          {item.created_by_email ?? messages.common.unknown}
        </Td>
        <Td className="whitespace-nowrap">
          {item.status !== "ended" && (
            <Button size="sm" variant="ghost" onClick={() => setIsEnding(true)}>
              {text.end}
            </Button>
          )}
        </Td>
      </Tr>
      {end.error && (
        <Tr>
          <Td colSpan={10}>
            <ErrorAlert error={end.error} onDismiss={() => end.reset()} />
          </Td>
        </Tr>
      )}
      <ConfirmDialog
        isOpen={isEnding}
        title={text.endTitle}
        confirmLabel={text.end}
        isConfirming={end.isPending}
        onCancel={() => setIsEnding(false)}
        onConfirm={() =>
          end.mutate(undefined, {
            onSuccess: () => showToast({ tone: "success", message: text.ended, duration: 3000 }),
            onSettled: () => setIsEnding(false),
          })
        }
      >
        {text.endBody}
      </ConfirmDialog>
    </>
  );
}

/** M51 C: announcements in the studio's bell (and pop-up), with how many saw and read them. */
export function NotificationsPage() {
  const messages = useMessages();
  const text = messages.ops.notifications;
  const notifications = useNotificationsAdmin();
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <Alert tone="info">
        <span className="flex flex-wrap items-center justify-between gap-2">
          <span>{text.whichToUse}</span>
          <Link href="/announcements" className={buttonClasses("ghost", "sm")}>
            {text.openAnnouncements}
          </Link>
        </span>
      </Alert>
      <Compose />
      <Section id="notifications" title={text.listTitle}>
        <QueryBody query={notifications}>
          {(data) =>
            data.length === 0 ? (
              <p className="px-4 py-6 text-sm text-muted">{text.empty}</p>
            ) : (
              <Table label={text.listTitle} minWidth="min-w-[64rem]">
                <TableHead>
                  <Th>{text.titleColumn}</Th>
                  <Th>{text.audience}</Th>
                  <Th>{text.level}</Th>
                  <Th>{text.popup}</Th>
                  <Th>{text.window}</Th>
                  <Th>{messages.ops.status}</Th>
                  <Th className="text-right">{text.seen}</Th>
                  <Th className="text-right">{text.read}</Th>
                  <Th>{text.author}</Th>
                  <Th>
                    <span className="sr-only">{messages.ops.actions}</span>
                  </Th>
                </TableHead>
                <tbody>
                  {data.map((item) => (
                    <NotificationRow key={item.id} item={item} />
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
