"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { JobStatusBadge } from "@/components/status-badge";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { AdminJobRead } from "@/lib/api-client";

const LINK_CLASSES =
  "rounded-control text-primary underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";

/** Jobs of any user: type, status, engine, owner, project, error, and an action per row. */
export function JobsTable({
  jobs,
  onFilterUser,
  renderAction,
  showOwner = true,
}: {
  jobs: AdminJobRead[];
  onFilterUser?: (userId: string) => void;
  renderAction?: (job: AdminJobRead) => ReactNode;
  showOwner?: boolean;
}) {
  const messages = useMessages();
  const text = messages.jobs;
  const { locale } = useLocale();
  return (
    <Table label={text.title} minWidth="min-w-[60rem]" isFixed>
      <TableHead>
        <Th className="w-36">{text.type}</Th>
        <Th className="w-32">{text.status}</Th>
        <Th className="w-26">{text.provider}</Th>
        {showOwner && <Th className="w-32">{text.owner}</Th>}
        <Th>{text.project}</Th>
        <Th className="w-28">{text.created}</Th>
        <Th className="w-20 text-right">{text.attempts}</Th>
        <Th>{text.error}</Th>
        {renderAction && (
          <Th className="w-24">
            <span className="sr-only">{text.actions}</span>
          </Th>
        )}
      </TableHead>
      <tbody>
        {jobs.map((job) => (
          <Tr key={job.id}>
            <Td className="timecode truncate text-xs" title={job.job_type}>
              {job.job_type}
            </Td>
            <Td>
              <JobStatusBadge status={job.status} />
            </Td>
            <Td className="truncate" title={messages.providers[job.provider]}>
              {messages.providers[job.provider]}
            </Td>
            {showOwner && (
              <Td>
                {onFilterUser ? (
                  <button
                    type="button"
                    title={text.filterByUser(job.owner_email ?? job.owner_id)}
                    aria-label={text.filterByUser(job.owner_email ?? job.owner_id)}
                    onClick={() => onFilterUser(job.owner_id)}
                    className={`block max-w-full truncate text-left ${LINK_CLASSES}`}
                  >
                    {job.owner_email ?? job.owner_id}
                  </button>
                ) : (
                  <span className="block truncate" title={job.owner_email ?? job.owner_id}>
                    {job.owner_email ?? job.owner_id}
                  </span>
                )}
              </Td>
            )}
            <Td>
              {job.project_id ? (
                <Link
                  href={`/projects/${job.project_id}`}
                  title={job.project_title ?? job.project_id}
                  className={`block truncate ${LINK_CLASSES}`}
                >
                  {job.project_title ?? job.project_id}
                </Link>
              ) : (
                <span className="text-faint">{text.noProject}</span>
              )}
            </Td>
            <Td className="text-xs text-muted-strong">{formatDateTime(job.created_at, locale)}</Td>
            <Td className="timecode text-right">{job.attempts}</Td>
            <Td
              className="text-xs break-words text-danger-strong"
              title={job.error_message ?? undefined}
            >
              <span className="line-clamp-3">{job.error_message}</span>
            </Td>
            {renderAction && <Td className="text-right whitespace-nowrap">{renderAction(job)}</Td>}
          </Tr>
        ))}
      </tbody>
    </Table>
  );
}
