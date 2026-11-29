"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useUser } from "@/hooks/use-admin";

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isUuid(value: string): boolean {
  return UUID_PATTERN.test(value.trim());
}

/**
 * Filters a list by one user: a user ID typed or pasted (applied once it is a whole ID), or
 * set by a link; the chosen user's email is shown with a button to show everyone again.
 */
export function UserFilter({
  label,
  placeholder,
  onlyLabel,
  clearLabel,
  userId,
  onChange,
}: {
  label: string;
  placeholder: string;
  onlyLabel: string;
  clearLabel: string;
  userId: string;
  onChange: (userId: string) => void;
}) {
  const [draft, setDraft] = useState(userId);
  const user = useUser(isUuid(userId) ? userId : null);

  if (userId !== "") {
    return (
      <div className="flex min-w-0 flex-col gap-2">
        <span className="text-sm font-medium">{label}</span>
        <div className="flex min-h-10 flex-wrap items-center gap-2 rounded-control border border-border bg-surface-subtle px-3 py-1.5 text-sm">
          <span className="text-muted-strong">{onlyLabel}</span>
          <span className="min-w-0 font-medium break-all">
            {user.data?.email ?? user.data?.display_name ?? (
              <span className="timecode text-xs">{userId}</span>
            )}
          </span>
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            onClick={() => {
              setDraft("");
              onChange("");
            }}
          >
            {clearLabel}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <Field label={label}>
      {(props) => (
        <input
          {...props}
          type="text"
          value={draft}
          spellCheck={false}
          placeholder={placeholder}
          onChange={(event) => {
            const next = event.target.value;
            setDraft(next);
            if (isUuid(next)) onChange(next.trim().toLowerCase());
          }}
          className={`${INPUT_CLASSES} timecode`}
        />
      )}
    </Field>
  );
}
