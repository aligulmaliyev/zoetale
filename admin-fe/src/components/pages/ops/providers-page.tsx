"use client";

import { useState, type FormEvent } from "react";

import { CreditsOf } from "@/components/credits";
import { PageHeader, Section } from "@/components/page-header";
import { Detail, QueryBody } from "@/components/query-section";
import { ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { useProviders, useSetSpendAlerts, useSpendAlerts } from "@/hooks/use-admin-ops";
import { useMessages } from "@/i18n/locale-provider";
import type { EngineName, ProviderRead, SpendAlerts } from "@/lib/admin-ops";
import { formatUsd } from "@/lib/money";

const ENGINES: readonly EngineName[] = ["gemini", "elevenlabs", "runpod"];

function ProviderCard({ provider }: { provider: ProviderRead }) {
  const messages = useMessages();
  const text = messages.ops.providers;
  return (
    <Card className="flex flex-col gap-4 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold">{messages.ops.engineNames[provider.provider]}</h2>
        <div className="flex gap-2">
          {!provider.is_enabled && <Badge tone="danger">{text.paused}</Badge>}
          {provider.is_over_alert && <Badge tone="warning">{text.overAlert}</Badge>}
        </div>
      </div>
      <dl className="grid grid-cols-2 gap-4">
        <Detail label={text.today}>
          <span className="timecode">{formatUsd(provider.spend_today_usd)}</span>{" "}
          <CreditsOf usd={provider.spend_today_usd} />
          <span className="block text-xs text-muted">{text.requests(provider.requests_today)}</span>
        </Detail>
        <Detail label={text.month}>
          <span className="timecode">{formatUsd(provider.spend_month_usd)}</span>{" "}
          <CreditsOf usd={provider.spend_month_usd} />
          <span className="block text-xs text-muted">{text.requests(provider.requests_month)}</span>
        </Detail>
        <Detail label={text.throttled}>
          <span className={`timecode ${provider.throttled_today > 0 ? "text-accent" : ""}`}>
            {provider.throttled_today}
          </span>
        </Detail>
        <Detail label={text.running}>
          <span className="timecode">
            {provider.running_jobs} / {provider.cap > 0 ? provider.cap : text.noCap}
          </span>
        </Detail>
      </dl>
    </Card>
  );
}

function AlertsForm({ data }: { data: SpendAlerts }) {
  const messages = useMessages();
  const text = messages.ops.providers;
  const { showToast } = useToast();
  const set = useSetSpendAlerts();
  const [values, setValues] = useState<Record<EngineName, string>>({
    gemini: data.gemini ?? "",
    elevenlabs: data.elevenlabs ?? "",
    runpod: data.runpod ?? "",
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    const body = Object.fromEntries(
      ENGINES.map((engine) => [
        engine,
        values[engine].trim() === "" ? null : values[engine].trim(),
      ]),
    ) as Record<EngineName, string | null>;
    set.mutate(body, {
      onSuccess: () => showToast({ tone: "success", message: messages.ops.saved, duration: 3000 }),
    });
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-3 p-4">
      <p className="text-sm text-muted-strong">{text.alertsIntro}</p>
      <div className="grid gap-3 sm:grid-cols-3">
        {ENGINES.map((engine) => (
          <Field key={engine} label={text.alertFor(messages.ops.engineNames[engine])}>
            {(props) => (
              <input
                {...props}
                type="number"
                min="0"
                step="0.01"
                placeholder={text.noAlert}
                value={values[engine]}
                onChange={(event) =>
                  setValues((current) => ({ ...current, [engine]: event.target.value }))
                }
                className={INPUT_CLASSES}
              />
            )}
          </Field>
        ))}
      </div>
      <div>
        <Button type="submit" size="sm" variant="primary" isLoading={set.isPending}>
          {messages.ops.save}
        </Button>
      </div>
      {set.error && <ErrorAlert error={set.error} onDismiss={() => set.reset()} />}
    </form>
  );
}

export function ProvidersPage() {
  const text = useMessages().ops.providers;
  const providers = useProviders();
  const alerts = useSpendAlerts();
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <QueryBody query={providers}>
        {(data) => (
          <div className="grid gap-4 md:grid-cols-3">
            {data.providers.map((provider) => (
              <ProviderCard key={provider.provider} provider={provider} />
            ))}
          </div>
        )}
      </QueryBody>
      <Section id="spend-alerts" title={text.alertsTitle}>
        <QueryBody query={alerts}>{(data) => <AlertsForm data={data} />}</QueryBody>
      </Section>
    </>
  );
}
