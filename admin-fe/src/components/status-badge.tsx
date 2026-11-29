"use client";

import { Badge, type BadgeTone } from "@/components/ui/badge";
import { useMessages } from "@/i18n/locale-provider";
import type { JobStatus, UserRole, UserStatus, WaitlistStatus } from "@/lib/api-client";
import { contentStatusTone, JOB_STATUS_TONES } from "@/lib/jobs";

export function JobStatusBadge({ status }: { status: JobStatus }) {
  const messages = useMessages();
  return <Badge tone={JOB_STATUS_TONES[status]}>{messages.jobStatuses[status]}</Badge>;
}

const USER_STATUS_TONES: Record<UserStatus, BadgeTone> = {
  active: "success",
  disabled: "danger",
  deleting: "neutral",
};

export function UserStatusBadge({ status }: { status: UserStatus }) {
  const messages = useMessages();
  return <Badge tone={USER_STATUS_TONES[status]}>{messages.userStatuses[status]}</Badge>;
}

export function RoleBadge({ role }: { role: UserRole }) {
  const messages = useMessages();
  return <Badge tone={role === "admin" ? "accent" : "neutral"}>{messages.roles[role]}</Badge>;
}

const WAITLIST_TONES: Record<WaitlistStatus, BadgeTone> = {
  pending: "warning",
  approved: "success",
  dismissed: "neutral",
};

export function WaitlistStatusBadge({ status }: { status: WaitlistStatus }) {
  const messages = useMessages();
  return <Badge tone={WAITLIST_TONES[status]}>{messages.waitlistStatuses[status]}</Badge>;
}

/** A scene's, image's, speech's, clip's, or render's status; a dash when there is none. */
export function ContentStatusBadge({ status }: { status: string | null }) {
  const messages = useMessages();
  if (status === null) {
    return <span className="text-faint">{messages.project.missing}</span>;
  }
  return (
    <Badge tone={contentStatusTone(status)}>{messages.contentStatuses[status] ?? status}</Badge>
  );
}
