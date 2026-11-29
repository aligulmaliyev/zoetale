"use client";

import { useState } from "react";

import { PageHeader } from "@/components/page-header";
import { QueryBody } from "@/components/query-section";
import { ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { useEngines, useUpdateEngine } from "@/hooks/use-admin-ops";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { EngineSwitchRead } from "@/lib/admin-ops";

function EngineCard({ engine }: { engine: EngineSwitchRead }) {
  const messages = useMessages();
  const text = messages.ops.engines;
  const { locale } = useLocale();
  const { showToast } = useToast();
  const update = useUpdateEngine();
  const [reason, setReason] = useState("");
  const canTurnOff = reason.trim().length >= 3;

  function toggle() {
    update.mutate(
      {
        engine: engine.engine,
        is_enabled: !engine.is_enabled,
        reason: engine.is_enabled ? reason.trim() : "",
      },
      {
        onSuccess: () => {
          setReason("");
          showToast({ tone: "success", message: text.changed, duration: 3000 });
        },
      },
    );
  }

  return (
    <Card className="flex flex-col gap-3 p-4">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-base font-semibold">{messages.ops.engineNames[engine.engine]}</h2>
        <Badge tone={engine.is_enabled ? "success" : "danger"}>
          {engine.is_enabled ? text.on : text.off}
        </Badge>
      </div>
      <p className="timecode text-xs text-muted">
        {text.queued(engine.queued_jobs)} · {text.running(engine.running_jobs)}
      </p>
      {!engine.is_enabled && engine.reason && <p className="text-sm">{engine.reason}</p>}
      {engine.changed_at && engine.changed_by_email && (
        <p className="text-xs text-muted">
          {text.changedBy(engine.changed_by_email, formatDateTime(engine.changed_at, locale))}
        </p>
      )}
      {engine.is_enabled && (
        <Field label={messages.ops.reason} hint={messages.ops.reasonHint}>
          {(props) => (
            <input
              {...props}
              maxLength={200}
              placeholder={text.reasonPlaceholder}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
      )}
      <div>
        <Button
          size="sm"
          variant={engine.is_enabled ? "danger" : "primary"}
          isLoading={update.isPending}
          disabled={engine.is_enabled && !canTurnOff}
          onClick={toggle}
        >
          {engine.is_enabled ? text.turnOff : text.turnOn}
        </Button>
      </div>
      {update.error && <ErrorAlert error={update.error} onDismiss={() => update.reset()} />}
    </Card>
  );
}

export function EnginesPage() {
  const text = useMessages().ops.engines;
  const engines = useEngines();
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <QueryBody query={engines}>
        {(data) => (
          <div className="grid gap-4 md:grid-cols-3">
            {data.map((engine) => (
              <EngineCard key={engine.engine} engine={engine} />
            ))}
          </div>
        )}
      </QueryBody>
    </>
  );
}
