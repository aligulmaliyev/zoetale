"use client";

import { useState } from "react";

import { PageHeader, Section } from "@/components/page-header";
import { QueryBody } from "@/components/query-section";
import { ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { useFlags, useUpdateFlag } from "@/hooks/use-admin-ops";
import { useMessages } from "@/i18n/locale-provider";
import type { FeatureFlagRead } from "@/lib/admin-ops";
import { formatToggles, parseToggles } from "@/lib/ops";

function FlagRow({ flag }: { flag: FeatureFlagRead }) {
  const messages = useMessages();
  const text = messages.ops.flags;
  const { showToast } = useToast();
  const update = useUpdateFlag();
  const [isEditing, setIsEditing] = useState(false);
  const [plans, setPlans] = useState(formatToggles(flag.plan_overrides));
  const [users, setUsers] = useState(
    formatToggles(
      Object.fromEntries(
        flag.user_overrides.map((row) => [row.email ?? row.user_id, row.is_enabled]),
      ),
    ),
  );
  const [isInvalid, setIsInvalid] = useState(false);

  function save(isEnabled: boolean, withOverrides: boolean) {
    const planValues = withOverrides ? parseToggles(plans) : flag.plan_overrides;
    const userValues = withOverrides
      ? parseToggles(users)
      : Object.fromEntries(
          flag.user_overrides.filter((row) => row.email).map((row) => [row.email!, row.is_enabled]),
        );
    if (planValues === null || userValues === null) {
      setIsInvalid(true);
      return;
    }
    setIsInvalid(false);
    update.mutate(
      {
        key: flag.key,
        body: {
          is_enabled: isEnabled,
          plan_overrides: planValues,
          user_overrides: Object.entries(userValues).map(([email, value]) => ({
            email,
            is_enabled: value,
          })),
        },
      },
      {
        onSuccess: () => {
          setIsEditing(false);
          showToast({ tone: "success", message: messages.ops.saved, duration: 3000 });
        },
      },
    );
  }

  const planCount = Object.keys(flag.plan_overrides).length;
  const userCount = flag.user_overrides.length;
  return (
    <li className="flex flex-col gap-3 border-b border-divider p-4 last:border-b-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="font-medium">{text.keys[flag.key]}</p>
          <p className="timecode text-xs text-muted">
            {flag.key}
            {flag.is_default && ` · ${text.byDefault}`}
            {planCount > 0 && ` · ${text.planOverrides}: ${formatToggles(flag.plan_overrides)}`}
            {userCount > 0 && ` · ${text.userOverrides}: ${userCount}`}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone={flag.is_enabled ? "success" : "neutral"}>
            {flag.is_enabled ? text.on : text.off}
          </Badge>
          <Button
            size="sm"
            isLoading={update.isPending && !isEditing}
            onClick={() => save(!flag.is_enabled, false)}
          >
            {flag.is_enabled ? text.off : text.on}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setIsEditing((value) => !value)}>
            {text.edit}
          </Button>
        </div>
      </div>
      {isEditing && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            label={text.planOverrides}
            hint={text.planOverridesHint}
            error={isInvalid ? text.invalid : undefined}
          >
            {(props) => (
              <input
                {...props}
                value={plans}
                onChange={(event) => setPlans(event.target.value)}
                className={`${INPUT_CLASSES} timecode`}
              />
            )}
          </Field>
          <Field label={text.userOverrides} hint={text.userOverridesHint}>
            {(props) => (
              <input
                {...props}
                value={users}
                onChange={(event) => setUsers(event.target.value)}
                className={`${INPUT_CLASSES} timecode`}
              />
            )}
          </Field>
          <div>
            <Button
              size="sm"
              variant="primary"
              isLoading={update.isPending}
              onClick={() => save(flag.is_enabled, true)}
            >
              {messages.ops.save}
            </Button>
          </div>
        </div>
      )}
      {update.error && <ErrorAlert error={update.error} onDismiss={() => update.reset()} />}
    </li>
  );
}

export function FlagsPage() {
  const text = useMessages().ops.flags;
  const flags = useFlags();
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <Section id="flags" title={text.global}>
        <QueryBody query={flags}>
          {(data) => (
            <ul>
              {data.map((flag) => (
                <FlagRow key={flag.key} flag={flag} />
              ))}
            </ul>
          )}
        </QueryBody>
      </Section>
    </>
  );
}
