"use client";

import { CreditsOf } from "@/components/credits";
import { ErrorState } from "@/components/error-state";
import Link from "next/link";
import { useState, type ReactNode } from "react";

import { Loading } from "@/components/loading";
import { PageHeader, Section } from "@/components/page-header";
import { UserProfileMain, UserProfileSide } from "@/components/pages/ops/user-profile-panels";
import { UserLimits } from "@/components/user-limits";
import { RoleBadge, UserStatusBadge } from "@/components/status-badge";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button, buttonClasses, FOCUS_RING } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Icon } from "@/components/ui/icon";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { useDeleteUser, useEndSessions, useUpdateUser, useUser } from "@/hooks/use-admin";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { ApiError, type AdminUserDetail, type CostKind, type KindSpend } from "@/lib/api-client";
import { formatUsd } from "@/lib/money";

type PendingAction = "disable" | "enable" | "makeAdmin" | "makeUser" | "endSessions";

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <dt className="slate">{label}</dt>
      <dd className="min-w-0 text-sm break-words">{children}</dd>
    </div>
  );
}

/** Month and all-time spend side by side, one row per kind that has either. */
function spendRows(month: KindSpend[], total: KindSpend[]) {
  const kinds = new Map<CostKind, { month: string | null; total: string | null }>();
  for (const line of total) kinds.set(line.kind, { month: null, total: line.cost_usd });
  for (const line of month) {
    kinds.set(line.kind, {
      month: line.cost_usd,
      total: kinds.get(line.kind)?.total ?? null,
    });
  }
  return [...kinds.entries()].sort((a, b) => Number(b[1].total ?? 0) - Number(a[1].total ?? 0));
}

function UserActions({ user }: { user: AdminUserDetail }) {
  const messages = useMessages();
  const text = messages.user;
  const { showToast } = useToast();
  const update = useUpdateUser(user.id);
  const endSessions = useEndSessions(user.id);
  const [pending, setPending] = useState<PendingAction | null>(null);
  const isLocked = user.is_self || user.status === "deleting";
  const isBusy = update.isPending || endSessions.isPending;

  const dialog: Record<PendingAction, { title: string; body: string; confirm: string }> = {
    disable: {
      title: text.disableTitle,
      body: text.disableBody,
      confirm: text.disable,
    },
    enable: {
      title: text.enableTitle,
      body: text.enableBody,
      confirm: text.enable,
    },
    makeAdmin: {
      title: text.makeAdminTitle,
      body: text.makeAdminBody,
      confirm: text.makeAdmin,
    },
    makeUser: {
      title: text.makeUserTitle,
      body: text.makeUserBody,
      confirm: text.makeUser,
    },
    endSessions: {
      title: text.endSessionsTitle,
      body: text.endSessionsBody,
      confirm: text.endSessions,
    },
  };

  function confirm() {
    if (pending === null) return;
    const done = () => setPending(null);
    if (pending === "endSessions") {
      endSessions.mutate(undefined, {
        onSuccess: () => {
          done();
          showToast({
            tone: "success",
            message: text.sessionsEnded,
            duration: 4000,
          });
        },
        onError: done,
      });
      return;
    }
    const isStatus = pending === "disable" || pending === "enable";
    const body = isStatus
      ? {
          status: pending === "disable" ? ("disabled" as const) : ("active" as const),
        }
      : {
          role: pending === "makeAdmin" ? ("admin" as const) : ("user" as const),
        };
    update.mutate(body, {
      onSuccess: () => {
        done();
        showToast({
          tone: "success",
          message: isStatus ? text.statusChanged : text.roleChanged,
          duration: 4000,
        });
      },
      onError: done,
    });
  }

  const error = update.error ?? endSessions.error;
  return (
    <Section id="user-actions" title={text.actionsTitle}>
      <div className="flex flex-col gap-4 p-4">
        {user.is_self && <Alert tone="info">{text.selfNote}</Alert>}
        {!user.is_self && user.status === "deleting" && (
          <Alert tone="info">{text.deletingNote}</Alert>
        )}
        <div className="flex flex-wrap gap-2">
          {user.status === "disabled" ? (
            <Button disabled={isLocked || isBusy} onClick={() => setPending("enable")}>
              {text.enable}
            </Button>
          ) : (
            <Button
              variant="danger"
              disabled={isLocked || isBusy}
              onClick={() => setPending("disable")}
            >
              {text.disable}
            </Button>
          )}
          {user.role === "admin" ? (
            <Button disabled={isLocked || isBusy} onClick={() => setPending("makeUser")}>
              {text.makeUser}
            </Button>
          ) : (
            <Button disabled={isLocked || isBusy} onClick={() => setPending("makeAdmin")}>
              {text.makeAdmin}
            </Button>
          )}
          <Button
            disabled={user.is_self || isBusy || user.session_count === 0}
            onClick={() => setPending("endSessions")}
          >
            {text.endSessions}
          </Button>
        </div>
        <div className="flex flex-wrap gap-2 border-t border-divider pt-4">
          <Link
            href={`/jobs?state=all&user_id=${user.id}`}
            className={buttonClasses("ghost", "sm")}
          >
            <Icon name="clock" className="size-4" />
            {text.openJobs}
          </Link>
          <Link href={`/costs?user_id=${user.id}`} className={buttonClasses("ghost", "sm")}>
            <Icon name="wallet" className="size-4" />
            {text.openCosts}
          </Link>
        </div>
        {error && (
          <ErrorAlert
            error={error}
            onDismiss={() => {
              update.reset();
              endSessions.reset();
            }}
          />
        )}
        <UserDeletion user={user} />
      </div>
      {pending !== null && (
        <ConfirmDialog
          isOpen
          title={dialog[pending].title}
          confirmLabel={dialog[pending].confirm}
          confirmVariant={pending === "disable" ? "danger" : "primary"}
          isConfirming={isBusy}
          onConfirm={confirm}
          onCancel={() => setPending(null)}
        >
          {dialog[pending].body}
        </ConfirmDialog>
      )}
    </Section>
  );
}

/** M51 B: the user's jobs still running, from a 409 `jobs_in_progress`; null otherwise. */
function busyJobCount(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.details.reason !== "jobs_in_progress") return null;
  const count = error.details.job_count;
  return typeof count === "number" ? count : null;
}

/** M51 B: delete the user and all their data, after typing their email and a reason. */
function UserDeletion({ user }: { user: AdminUserDetail }) {
  const messages = useMessages();
  const text = messages.user;
  const { showToast } = useToast();
  const remove = useDeleteUser(user.id);
  const [isOpen, setIsOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [reason, setReason] = useState("");
  const userEmail = user.email ?? "";
  const isConfirmed =
    userEmail !== "" &&
    email.trim().toLowerCase() === userEmail.toLowerCase() &&
    reason.trim().length >= 3;
  const busy = busyJobCount(remove.error);

  function close() {
    setIsOpen(false);
    setEmail("");
    setReason("");
  }

  function confirm() {
    remove.mutate(
      { confirm_email: email.trim(), reason: reason.trim() },
      {
        onSuccess: () => showToast({ tone: "success", message: text.deleted, duration: 5000 }),
        onSettled: close,
      },
    );
  }

  return (
    <div className="flex flex-col gap-3 border-t border-divider pt-4">
      <div>
        <Button
          variant="danger"
          disabled={user.is_self || user.status === "deleting" || userEmail === ""}
          onClick={() => {
            remove.reset();
            setIsOpen(true);
          }}
        >
          {text.deleteUser}
        </Button>
      </div>
      {busy !== null ? (
        <Alert tone="error">
          <span className="flex flex-wrap items-center justify-between gap-2">
            <span>{text.deleteBusy(busy)}</span>
            <Link href={`/jobs?user_id=${user.id}`} className={buttonClasses("secondary", "sm")}>
              {text.cancelTheirJobs}
            </Link>
          </span>
        </Alert>
      ) : (
        remove.error && <ErrorAlert error={remove.error} onDismiss={() => remove.reset()} />
      )}
      <ConfirmDialog
        isOpen={isOpen}
        title={text.deleteTitle}
        confirmLabel={text.deleteUser}
        isConfirming={remove.isPending}
        isConfirmDisabled={!isConfirmed}
        onCancel={close}
        onConfirm={confirm}
      >
        <div className="flex flex-col gap-3">
          <p>{text.deleteBody}</p>
          <Field label={text.deleteEmailLabel} hint={text.deleteEmail(userEmail)}>
            {(props) => (
              <input
                {...props}
                type="email"
                autoComplete="off"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
          <Field label={text.deleteReason}>
            {(props) => (
              <textarea
                {...props}
                rows={2}
                maxLength={500}
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                className={`${INPUT_CLASSES} h-auto py-2`}
              />
            )}
          </Field>
        </div>
      </ConfirmDialog>
    </div>
  );
}

export function UserDetailPage({ userId }: { userId: string }) {
  const messages = useMessages();
  const text = messages.user;
  const usersText = messages.users;
  const { locale } = useLocale();
  const user = useUser(userId);

  const back = (
    <Link
      href="/users"
      className={`inline-flex items-center gap-1 rounded-control text-sm text-muted-strong hover:text-foreground ${FOCUS_RING}`}
    >
      <Icon name="chevronLeft" className="size-4" />
      {text.back}
    </Link>
  );

  if (!user.data) {
    return (
      <>
        {back}
        {user.error ? (
          <ErrorState
            error={user.error}
            onRetry={() => void user.refetch()}
            isRetrying={user.isFetching}
          />
        ) : (
          <Loading />
        )}
      </>
    );
  }

  const data = user.data;
  const rows = spendRows(data.spend_month_by_kind, data.spend_total_by_kind);
  return (
    <>
      <PageHeader
        eyebrow={back}
        title={data.email ?? data.display_name}
        intro={data.email ? data.display_name : undefined}
        actions={
          <>
            <RoleBadge role={data.role} />
            <UserStatusBadge status={data.status} />
          </>
        }
      />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          <Section id="user-details" title={text.detailsTitle}>
            <dl className="grid gap-4 p-4 sm:grid-cols-2 xl:grid-cols-3">
              <Detail label={text.id}>
                <span className="timecode text-xs break-all">{data.id}</span>
              </Detail>
              <Detail label={usersText.created}>{formatDateTime(data.created_at, locale)}</Detail>
              <Detail label={usersText.lastSignIn}>
                {data.last_login_at
                  ? formatDateTime(data.last_login_at, locale)
                  : messages.common.never}
              </Detail>
              <Detail label={usersText.geminiKey}>
                {data.has_api_key ? messages.common.yes : messages.common.no}
              </Detail>
              <Detail label={text.sessions}>
                <span className="timecode">{data.session_count}</span>
              </Detail>
              <Detail label={usersText.activeJobs}>
                <span className="timecode">{data.active_jobs}</span>
              </Detail>
              <Detail label={usersText.projects}>
                <span className="timecode">{data.project_count}</span>
              </Detail>
              <Detail label={usersText.series}>
                <span className="timecode">{data.series_count}</span>
              </Detail>
              <Detail label={`${usersText.spendMonth} · ${usersText.spendTotal}`}>
                <span className="timecode">
                  {formatUsd(data.spend_month_usd)} <CreditsOf usd={data.spend_month_usd} /> ·{" "}
                  {formatUsd(data.spend_total_usd)} <CreditsOf usd={data.spend_total_usd} />
                </span>
              </Detail>
            </dl>
          </Section>

          <Section id="user-spend" title={text.spendTitle}>
            {rows.length === 0 ? (
              <p className="px-4 py-6 text-sm text-muted">{text.noSpend}</p>
            ) : (
              <Table label={text.spendTitle} minWidth="min-w-[20rem]">
                <TableHead>
                  <Th>{text.kind}</Th>
                  <Th className="text-right">{text.month}</Th>
                  <Th className="text-right">{text.total}</Th>
                </TableHead>
                <tbody>
                  {rows.map(([kind, amounts]) => (
                    <Tr key={kind}>
                      <Td>{messages.costKinds[kind]}</Td>
                      <Td className="timecode text-right">
                        {formatUsd(amounts.month ?? "0")} <CreditsOf usd={amounts.month ?? "0"} />
                      </Td>
                      <Td className="timecode text-right">
                        {formatUsd(amounts.total ?? "0")} <CreditsOf usd={amounts.total ?? "0"} />
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Section>
          <UserProfileMain userId={data.id} />
        </div>

        <div className="flex min-w-0 flex-col gap-6">
          <UserActions user={data} />
          <UserLimits user={data} />
          <UserProfileSide userId={data.id} />
        </div>
      </div>
    </>
  );
}
