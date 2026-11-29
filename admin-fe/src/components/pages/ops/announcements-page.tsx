"use client";

import { useState, type FormEvent } from "react";

import { PageHeader, Section } from "@/components/page-header";
import { QueryBody } from "@/components/query-section";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import {
  useAnnouncementChange,
  useAnnouncements,
  useMaintenance,
  useSetMaintenance,
} from "@/hooks/use-admin-ops";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import * as api from "@/lib/admin-ops";
import type {
  AnnouncementAdminRead,
  AnnouncementAudience,
  AnnouncementLevel,
  MaintenanceAdminRead,
} from "@/lib/admin-ops";
import { isoToLocal, localToIso } from "@/lib/ops";

const LEVELS: readonly AnnouncementLevel[] = ["info", "warning", "maintenance"];
const AUDIENCES: readonly AnnouncementAudience[] = ["all", "plan", "tag"];
const LEVEL_TONES: Record<AnnouncementLevel, BadgeTone> = {
  info: "info",
  warning: "warning",
  maintenance: "danger",
};

function Maintenance({ data }: { data: MaintenanceAdminRead }) {
  const messages = useMessages();
  const text = messages.ops.announcements;
  const { showToast } = useToast();
  const set = useSetMaintenance();
  const [messageEn, setMessageEn] = useState(data.message.en ?? "");
  const [messageAz, setMessageAz] = useState(data.message.az ?? "");
  const [isConfirming, setIsConfirming] = useState(false);

  function apply(isOn: boolean) {
    set.mutate(
      { is_on: isOn, message: { en: messageEn.trim(), az: messageAz.trim() } },
      {
        onSuccess: () =>
          showToast({ tone: "success", message: messages.ops.saved, duration: 3000 }),
        onSettled: () => setIsConfirming(false),
      },
    );
  }

  return (
    <Section id="maintenance" title={text.maintenanceTitle}>
      <div className="flex flex-col gap-3 p-4">
        <Alert tone={data.is_on ? "error" : "info"}>
          {data.is_on ? text.maintenanceOn : text.maintenanceOff}
        </Alert>
        <p className="text-sm text-muted-strong">{text.maintenanceBody}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={text.messageEn}>
            {(props) => (
              <input
                {...props}
                value={messageEn}
                onChange={(event) => setMessageEn(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
          <Field label={text.messageAz}>
            {(props) => (
              <input
                {...props}
                value={messageAz}
                onChange={(event) => setMessageAz(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
        </div>
        <div className="flex gap-2">
          {data.is_on ? (
            <>
              <Button variant="primary" isLoading={set.isPending} onClick={() => apply(false)}>
                {text.turnOff}
              </Button>
              <Button isLoading={set.isPending} onClick={() => apply(true)}>
                {messages.ops.save}
              </Button>
            </>
          ) : (
            <Button variant="danger" onClick={() => setIsConfirming(true)}>
              {text.turnOn}
            </Button>
          )}
        </div>
        {set.error && <ErrorAlert error={set.error} onDismiss={() => set.reset()} />}
      </div>
      <ConfirmDialog
        isOpen={isConfirming}
        title={text.turnOnTitle}
        confirmLabel={text.turnOn}
        isConfirming={set.isPending}
        onCancel={() => setIsConfirming(false)}
        onConfirm={() => apply(true)}
      >
        {text.maintenanceBody}
      </ConfirmDialog>
    </Section>
  );
}

function AnnouncementForm({
  initial,
  onDone,
}: {
  initial: AnnouncementAdminRead | null;
  onDone?: () => void;
}) {
  const messages = useMessages();
  const text = messages.ops.announcements;
  const { showToast } = useToast();
  const [level, setLevel] = useState<AnnouncementLevel>(initial?.level ?? "info");
  const [textEn, setTextEn] = useState(initial?.text.en ?? "");
  const [textAz, setTextAz] = useState(initial?.text.az ?? "");
  const [starts, setStarts] = useState(isoToLocal(initial?.starts_at ?? null));
  const [ends, setEnds] = useState(isoToLocal(initial?.ends_at ?? null));
  const [audience, setAudience] = useState<AnnouncementAudience>(initial?.audience ?? "all");
  const [audienceValue, setAudienceValue] = useState(initial?.audience_value ?? "");
  const [isActive, setIsActive] = useState(initial?.is_active ?? true);
  const save = useAnnouncementChange((body: api.AnnouncementWrite) =>
    initial ? api.updateAnnouncement(initial.id, body) : api.createAnnouncement(body),
  );

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate(
      {
        level,
        text: { en: textEn.trim(), az: textAz.trim() },
        starts_at: localToIso(starts),
        ends_at: localToIso(ends),
        audience,
        audience_value: audience === "all" ? "" : audienceValue.trim(),
        is_active: isActive,
      },
      {
        onSuccess: () => {
          if (!initial) {
            setTextEn("");
            setTextAz("");
          }
          showToast({ tone: "success", message: messages.ops.saved, duration: 3000 });
          onDone?.();
        },
      },
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 p-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={text.textEn}>
          {(props) => (
            <textarea
              {...props}
              rows={2}
              required
              value={textEn}
              onChange={(event) => setTextEn(event.target.value)}
              className={`${INPUT_CLASSES} h-auto py-2`}
            />
          )}
        </Field>
        <Field label={text.textAz}>
          {(props) => (
            <textarea
              {...props}
              rows={2}
              required
              value={textAz}
              onChange={(event) => setTextAz(event.target.value)}
              className={`${INPUT_CLASSES} h-auto py-2`}
            />
          )}
        </Field>
        <Field label={text.level}>
          {(props) => (
            <select
              {...props}
              value={level}
              onChange={(event) => setLevel(event.target.value as AnnouncementLevel)}
              className={INPUT_CLASSES}
            >
              {LEVELS.map((value) => (
                <option key={value} value={value}>
                  {text.levels[value]}
                </option>
              ))}
            </select>
          )}
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label={text.audience}>
            {(props) => (
              <select
                {...props}
                value={audience}
                onChange={(event) => setAudience(event.target.value as AnnouncementAudience)}
                className={INPUT_CLASSES}
              >
                {AUDIENCES.map((value) => (
                  <option key={value} value={value}>
                    {text.audiences[value]}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={text.audienceValue}>
            {(props) => (
              <input
                {...props}
                disabled={audience === "all"}
                value={audienceValue}
                onChange={(event) => setAudienceValue(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
        </div>
        <Field label={text.starts}>
          {(props) => (
            <input
              {...props}
              type="datetime-local"
              value={starts}
              onChange={(event) => setStarts(event.target.value)}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
        <Field label={text.ends}>
          {(props) => (
            <input
              {...props}
              type="datetime-local"
              value={ends}
              onChange={(event) => setEnds(event.target.value)}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={isActive}
          onChange={(event) => setIsActive(event.target.checked)}
        />
        {text.isActive}
      </label>
      <div className="flex gap-2">
        <Button type="submit" size="sm" variant="primary" isLoading={save.isPending}>
          {initial ? text.update : text.create}
        </Button>
        {onDone && (
          <Button size="sm" variant="ghost" onClick={onDone}>
            {messages.common.cancel}
          </Button>
        )}
      </div>
      {save.error && <ErrorAlert error={save.error} onDismiss={() => save.reset()} />}
    </form>
  );
}

function AnnouncementItem({ item }: { item: AnnouncementAdminRead }) {
  const messages = useMessages();
  const text = messages.ops.announcements;
  const { locale } = useLocale();
  const [isEditing, setIsEditing] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const remove = useAnnouncementChange(() => api.deleteAnnouncement(item.id));
  return (
    <li className="border-b border-divider last:border-b-0">
      <div className="flex flex-wrap items-start justify-between gap-3 p-4">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={LEVEL_TONES[item.level]}>{text.levels[item.level]}</Badge>
            <Badge tone={item.is_live ? "success" : "neutral"}>
              {item.is_live ? text.live : text.notLive}
            </Badge>
            <span className="text-xs text-muted">
              {text.audiences[item.audience]}
              {item.audience_value && ` · ${item.audience_value}`}
            </span>
          </div>
          <p className="text-sm">{item.text[locale] ?? item.text.en}</p>
          <p className="text-xs text-muted">
            {formatDateTime(item.starts_at, locale)}
            {item.ends_at && ` – ${formatDateTime(item.ends_at, locale)}`}
          </p>
        </div>
        <div className="flex gap-2">
          <Button size="sm" onClick={() => setIsEditing((value) => !value)}>
            {text.editTitle}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setIsDeleting(true)}>
            {text.delete}
          </Button>
        </div>
      </div>
      {isEditing && <AnnouncementForm initial={item} onDone={() => setIsEditing(false)} />}
      {remove.error && (
        <div className="px-4 pb-3">
          <ErrorAlert error={remove.error} onDismiss={() => remove.reset()} />
        </div>
      )}
      <ConfirmDialog
        isOpen={isDeleting}
        title={text.deleteTitle}
        confirmLabel={text.delete}
        isConfirming={remove.isPending}
        onCancel={() => setIsDeleting(false)}
        onConfirm={() => remove.mutate(undefined, { onSettled: () => setIsDeleting(false) })}
      >
        {item.text[locale] ?? item.text.en}
      </ConfirmDialog>
    </li>
  );
}

export function AnnouncementsPage() {
  const text = useMessages().ops.announcements;
  const maintenance = useMaintenance();
  const announcements = useAnnouncements();
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <QueryBody query={maintenance}>{(data) => <Maintenance data={data} />}</QueryBody>
      <Section id="new-announcement" title={text.newTitle}>
        <AnnouncementForm initial={null} />
      </Section>
      <Section id="announcements" title={text.title}>
        <QueryBody query={announcements}>
          {(data) =>
            data.length === 0 ? (
              <p className="px-4 py-6 text-sm text-muted">{text.empty}</p>
            ) : (
              <ul>
                {data.map((item) => (
                  <AnnouncementItem key={item.id} item={item} />
                ))}
              </ul>
            )
          }
        </QueryBody>
      </Section>
    </>
  );
}
