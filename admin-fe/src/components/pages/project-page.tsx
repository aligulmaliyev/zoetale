"use client";

import { CreditsOf } from "@/components/credits";
import { ErrorState } from "@/components/error-state";
import Link from "next/link";
import type { ReactNode } from "react";

import { JobsTable } from "@/components/jobs-table";
import { Loading } from "@/components/loading";
import { PageHeader, Section } from "@/components/page-header";
import { ContentStatusBadge } from "@/components/status-badge";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useProject } from "@/hooks/use-admin";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { formatUsd } from "@/lib/money";

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <dt className="slate">{label}</dt>
      <dd className="min-w-0 text-sm break-words">{children}</dd>
    </div>
  );
}

/** A user's project, read-only: what it is, where it stands, what it cost, its jobs. */
export function ProjectPage({ projectId }: { projectId: string }) {
  const messages = useMessages();
  const text = messages.project;
  const { locale } = useLocale();
  const project = useProject(projectId);

  const back = (
    <Link
      href="/jobs"
      className={`inline-flex items-center gap-1 rounded-control text-sm text-muted-strong hover:text-foreground ${FOCUS_RING}`}
    >
      <Icon name="chevronLeft" className="size-4" />
      {text.back}
    </Link>
  );

  if (!project.data) {
    return (
      <>
        {back}
        {project.error ? (
          <ErrorState
            error={project.error}
            onRetry={() => void project.refetch()}
            isRetrying={project.isFetching}
          />
        ) : (
          <Loading />
        )}
      </>
    );
  }

  const data = project.data;
  return (
    <>
      <PageHeader
        eyebrow={back}
        title={data.title}
        actions={
          <>
            <Badge tone="neutral">{messages.formats[data.format]}</Badge>
            <Badge tone={data.stage === "completed" ? "success" : "info"}>
              {messages.stages[data.stage]}
            </Badge>
          </>
        }
      />
      <Alert tone="info">{text.readOnly}</Alert>
      <Section id="project-details" title={messages.user.detailsTitle}>
        <dl className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-3">
          <Detail label={text.owner}>
            <Link
              href={`/users/${data.owner_id}`}
              className={`text-primary underline-offset-2 hover:underline ${FOCUS_RING}`}
            >
              {data.owner_email ?? data.owner_id}
            </Link>
          </Detail>
          {data.series_title && <Detail label={text.series}>{data.series_title}</Detail>}
          <Detail label={text.created}>{formatDateTime(data.created_at, locale)}</Detail>
          <Detail label={text.spend}>
            <span className="timecode">
              {formatUsd(data.spend_usd)} <CreditsOf usd={data.spend_usd} />
            </span>
          </Detail>
          <Detail label={text.render}>
            {data.render_status ? (
              <ContentStatusBadge status={data.render_status} />
            ) : (
              <span className="text-muted">{text.noRender}</span>
            )}
          </Detail>
        </dl>
      </Section>

      <Section id="project-scenes" title={text.scenesTitle}>
        {data.scenes.length === 0 ? (
          <p className="px-4 py-6 text-sm text-muted">{text.noScenes}</p>
        ) : (
          <Table label={text.scenesTitle} minWidth="min-w-[44rem]">
            <TableHead>
              <Th>{text.scene}</Th>
              <Th>{text.script}</Th>
              <Th>{text.image}</Th>
              <Th>{text.audio}</Th>
              <Th>{text.clip}</Th>
              <Th>{text.clipEngine}</Th>
            </TableHead>
            <tbody>
              {data.scenes.map((scene) => (
                <Tr key={scene.id}>
                  <Td className="timecode">{scene.position + 1}</Td>
                  <Td>
                    <ContentStatusBadge status={scene.script_status} />
                  </Td>
                  <Td>
                    <ContentStatusBadge status={scene.image_status} />
                  </Td>
                  <Td>
                    <ContentStatusBadge status={scene.audio_status} />
                  </Td>
                  <Td>
                    <ContentStatusBadge status={scene.clip_status} />
                  </Td>
                  <Td className="timecode text-xs text-muted-strong">
                    {scene.clip_provider ?? text.missing}
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        )}
      </Section>

      <Section id="project-jobs" title={text.jobsTitle}>
        {data.jobs.length === 0 ? (
          <p className="px-4 py-6 text-sm text-muted">{text.noJobs}</p>
        ) : (
          <JobsTable jobs={data.jobs} showOwner={false} />
        )}
      </Section>
    </>
  );
}
