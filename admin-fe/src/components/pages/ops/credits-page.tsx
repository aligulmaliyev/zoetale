"use client";

import { useState, type FormEvent } from "react";

import { PageHeader, Section } from "@/components/page-header";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { useBulkGrant, useCheckLedger } from "@/hooks/use-admin-ops";
import { useMessages } from "@/i18n/locale-provider";
import { csvUrl } from "@/lib/admin-ops";
import { parseList } from "@/lib/ops";

const MAX_EMAILS = 500;

function BulkGrant() {
  const messages = useMessages();
  const text = messages.ops.credits;
  const { showToast } = useToast();
  const grant = useBulkGrant();
  const [emails, setEmails] = useState("");
  const [credits, setCredits] = useState("");
  const [reason, setReason] = useState("");
  const list = parseList(emails);
  const isValid =
    list.length > 0 &&
    list.length <= MAX_EMAILS &&
    Number.isInteger(Number(credits)) &&
    Number(credits) > 0 &&
    reason.trim().length >= 3;

  function submit(event: FormEvent) {
    event.preventDefault();
    grant.mutate(
      { emails: list, credits: Number(credits), reason: reason.trim() },
      {
        onSuccess: (result) => {
          showToast({
            tone: "success",
            message: text.bulkDone(result.granted, result.skipped.length),
            duration: 6000,
          });
          setEmails(result.skipped.join("\n"));
        },
      },
    );
  }

  return (
    <Section id="bulk-grant" title={text.bulkTitle}>
      <form onSubmit={submit} className="flex flex-col gap-3 p-4">
        <Field label={text.emails} hint={text.emailsHint}>
          {(props) => (
            <textarea
              {...props}
              rows={5}
              value={emails}
              onChange={(event) => setEmails(event.target.value)}
              className={`${INPUT_CLASSES} h-auto py-2`}
            />
          )}
        </Field>
        <div className="grid gap-3 sm:grid-cols-[10rem_minmax(0,1fr)]">
          <Field label={text.credits}>
            {(props) => (
              <input
                {...props}
                type="number"
                min={1}
                value={credits}
                onChange={(event) => setCredits(event.target.value)}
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
        <div>
          <Button type="submit" variant="primary" isLoading={grant.isPending} disabled={!isValid}>
            {grant.isPending ? text.granting : text.grant}
          </Button>
        </div>
        {grant.data && grant.data.skipped.length > 0 && (
          <Alert tone="warning" title={text.skippedTitle}>
            <span className="break-all">{grant.data.skipped.join(", ")}</span>
          </Alert>
        )}
        {grant.error && <ErrorAlert error={grant.error} onDismiss={() => grant.reset()} />}
      </form>
    </Section>
  );
}

function LedgerCheck() {
  const messages = useMessages();
  const text = messages.ops.credits;
  const check = useCheckLedger();
  return (
    <Section id="ledger-check" title={text.checkTitle}>
      <div className="flex flex-col gap-3 p-4">
        <p className="text-sm text-muted-strong">{text.checkBody}</p>
        <div>
          <Button isLoading={check.isPending} onClick={() => check.mutate()}>
            {check.isPending ? text.checking : text.check}
          </Button>
        </div>
        {check.error && <ErrorAlert error={check.error} onDismiss={() => check.reset()} />}
        {check.data &&
          (check.data.drift.length === 0 ? (
            <Alert tone="success">{text.noDrift(check.data.checked)}</Alert>
          ) : (
            <>
              <Alert tone="error">{text.driftFound(check.data.drift.length)}</Alert>
              <Table label={text.checkTitle} minWidth="min-w-[40rem]">
                <TableHead>
                  <Th>{messages.ops.user}</Th>
                  <Th className="text-right">{`${text.monthly} · ${text.cached}`}</Th>
                  <Th className="text-right">{`${text.monthly} · ${text.ledger}`}</Th>
                  <Th className="text-right">{`${text.lasting} · ${text.cached}`}</Th>
                  <Th className="text-right">{`${text.lasting} · ${text.ledger}`}</Th>
                </TableHead>
                <tbody>
                  {check.data.drift.map((row) => (
                    <Tr key={row.user_id}>
                      <Td>{row.email ?? row.user_id}</Td>
                      <Td className="timecode text-right">{row.cached_monthly}</Td>
                      <Td className="timecode text-right">{row.ledger_monthly}</Td>
                      <Td className="timecode text-right">{row.cached_lasting}</Td>
                      <Td className="timecode text-right">{row.ledger_lasting}</Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            </>
          ))}
      </div>
    </Section>
  );
}

function LedgerExport() {
  const messages = useMessages();
  const text = messages.ops.credits;
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  return (
    <Section id="ledger-export" title={text.exportTitle}>
      <div className="flex flex-col gap-3 p-4">
        <p className="text-sm text-muted-strong">{text.exportBody}</p>
        <div className="flex flex-wrap items-end gap-3">
          <Field label={messages.ops.from}>
            {(props) => (
              <input
                {...props}
                type="date"
                value={from}
                onChange={(event) => setFrom(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
          <Field label={messages.ops.to}>
            {(props) => (
              <input
                {...props}
                type="date"
                value={to}
                onChange={(event) => setTo(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
          <a
            href={csvUrl("/admin/credits.csv", { date_from: from, date_to: to })}
            className={buttonClasses("secondary", "md")}
          >
            {messages.ops.csv}
          </a>
        </div>
      </div>
    </Section>
  );
}

export function CreditsPage() {
  const text = useMessages().ops.credits;
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <BulkGrant />
      <div className="grid gap-6 lg:grid-cols-2">
        <LedgerCheck />
        <LedgerExport />
      </div>
    </>
  );
}
