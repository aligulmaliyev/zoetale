"use client";

import type { ReactNode } from "react";

import { AmountText } from "@/components/credits";
import { ErrorState } from "@/components/error-state";
import { ApprovalSummary } from "@/components/approval-summary";
import { GuardedLink } from "@/components/unsaved-changes";
import { EmptyState } from "@/components/ui/empty-state";
import { Button, INLINE_LINK_CLASSES, buttonClasses } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useProjectEstimates } from "@/hooks/use-project";
import { useStoredFlag } from "@/hooks/use-stored-flag";
import { useMessages } from "@/i18n/locale-provider";
import type { ProjectStage } from "@/lib/api-client";
import { routes } from "@/lib/routes";

interface StageHeaderProps {
  title: string;
  intro: string;
  /** Page-wide actions shown next to the title (e.g. "Approve all"). */
  actions?: ReactNode;
}

/** The heading block every stage page starts with. */
export function StageHeader({ title, intro, actions }: StageHeaderProps) {
  return (
    <header className="flex flex-col gap-5 border-b border-border pb-5 sm:flex-row sm:items-end sm:justify-between">
      <div className="max-w-3xl">
        <h2 className="font-display text-xl font-semibold tracking-tight sm:text-2xl">{title}</h2>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-muted-strong">{intro}</p>
      </div>
      {actions && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
    </header>
  );
}

/** Shown instead of a stage page when the project could not be loaded. */
/** The page's main data failed to load (M41: the page-level error card). */
export function StageLoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return <ErrorState error={error} onRetry={onRetry} />;
}

interface StageEmptyStateProps {
  title: string;
  body: string;
  /** The action that fills the page: a button, or a link to the stage to go to. */
  action: ReactNode;
}

export function StageEmptyState({ title, body, action }: StageEmptyStateProps) {
  return <EmptyState title={title} body={body} action={action} />;
}

interface StageLinkProps {
  projectId: string;
  stage: ProjectStage;
  variant?: "button" | "inline";
}

/** "Go to <stage>": the next step when this page cannot be used yet. */
export function StageLink({ projectId, stage, variant = "button" }: StageLinkProps) {
  const messages = useMessages();
  const target = stage === "completed" ? "render" : stage;
  return (
    <GuardedLink
      href={routes.project(projectId).page(target)}
      className={variant === "button" ? buttonClasses("primary") : INLINE_LINK_CLASSES}
    >
      {messages.common.goToStage(messages.stage[target])}
    </GuardedLink>
  );
}

/** The stages whose missing work is paid. */
export type CostStage = "storyboard" | "voiceover" | "animation";

/** M36: "To finish: $X", what the stage's missing work still costs (hidden when free). */
export function ToFinish({ projectId, stage }: { projectId: string; stage: CostStage }) {
  const messages = useMessages();
  const { data } = useProjectEstimates(projectId);
  const usd = data ? data[`${stage}_usd`] : 0;
  if (!usd) {
    return null;
  }
  return (
    <span className="timecode text-muted">
      <AmountText usd={usd}>{(amount) => messages.prices.toFinish(amount)}</AmountText>
    </span>
  );
}

interface ContinueBarProps {
  approvedCount: number;
  totalCount: number;
  label: string;
  busyLabel: string;
  isContinuing: boolean;
  isDisabled: boolean;
  onContinue: () => void;
  /** M36: next to the summary, e.g. what the stage still costs. */
  extra?: ReactNode;
}

/** The sticky footer of a stage: "7 of 9 approved" and the Continue button. */
export function ContinueBar({
  approvedCount,
  totalCount,
  label,
  busyLabel,
  isContinuing,
  isDisabled,
  onContinue,
  extra,
}: ContinueBarProps) {
  const isAllApproved = totalCount > 0 && approvedCount === totalCount;
  return (
    <div
      data-continue-bar
      className="fixed inset-x-0 bottom-0 z-10 border-t border-border bg-surface/90 pb-[env(safe-area-inset-bottom)] backdrop-blur-md lg:left-12"
    >
      <div className="mx-auto flex w-full max-w-[1400px] items-center justify-between gap-4 px-4 py-3 sm:px-6 lg:px-10">
        <ApprovalSummary approvedCount={approvedCount} totalCount={totalCount} />
        {extra && <span className="shrink-0 text-xs">{extra}</span>}
        <Button
          variant="primary"
          onClick={onContinue}
          isLoading={isContinuing}
          disabled={!isAllApproved || isDisabled}
          className="shrink-0"
        >
          {isContinuing ? busyLabel : label}
          {!isContinuing && <Icon name="arrowRight" />}
        </Button>
      </div>
    </div>
  );
}

/**
 * M36: "The project is at stage X; …" as one compact line under the stage bar, shown on a
 * project's pages until the viewer dismisses it once for that project (kept in the browser).
 */
export function PastStageNotice({ projectId, text }: { projectId: string; text: string }) {
  const messages = useMessages();
  const [isDismissed, setDismissed] = useStoredFlag(`past-stage-dismissed:${projectId}`, false);
  if (isDismissed) {
    return null;
  }
  return (
    <p
      role="status"
      className="flex items-center gap-2 rounded-control bg-info-surface px-2 py-1 text-xs text-info-strong"
    >
      <Icon name="info" className="size-3.5 shrink-0" />
      <span className="min-w-0 flex-1 break-words">{text}</span>
      <button
        type="button"
        onClick={() => setDismissed(true)}
        aria-label={messages.common.dismiss}
        className="-m-0.5 shrink-0 rounded-control p-0.5 opacity-70 hover:opacity-100 focus-visible:outline-2 focus-visible:outline-current"
      >
        <Icon name="close" className="size-3.5" />
      </button>
    </p>
  );
}
