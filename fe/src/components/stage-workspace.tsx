"use client";

import { useSearchParams } from "next/navigation";
import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from "react";

import { Button, FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { MediaImage } from "@/components/ui/media-image";
import { useActiveAccountJobs } from "@/hooks/use-activity";
import { useClipsEta } from "@/hooks/use-animation";
import { usePageCommands, type PageCommand } from "@/hooks/use-page-commands";
import { isTyping } from "@/hooks/use-review-shortcuts";
import { useStoredFlag } from "@/hooks/use-stored-flag";
import { useSubtitles } from "@/hooks/use-voiceover";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages/en";
import { formatEta, waitingLabel } from "@/lib/account-jobs";
import type { ContentStatus, ProjectRead, SceneRead } from "@/lib/api-client";
import {
  NARRATOR_LANE,
  formatTimecode,
  projectTimeline,
  rulerTicks,
  type Timeline,
} from "@/lib/timeline";

/** Wide enough for the scene list, the centre, and the inspector side by side. */
export const WORKSPACE_MEDIA_QUERY = "(min-width: 1024px)";

/** Per viewer (browser storage): the scene list folded to a strip of scene numbers. */
const SCENES_COLLAPSED_KEY = "workspace.scenes.collapsed";

/** One colour per state of a stage's item: a finished item sent back to draft is stale. */
export type WorkspaceTone = ContentStatus | "stale" | "none";

/** The tone of a versioned asset: none, its status, or stale (draft with a file). */
export function assetTone(
  asset: { status: ContentStatus; file_url?: string | null } | null | undefined,
): WorkspaceTone {
  if (!asset) {
    return "none";
  }
  return asset.status === "draft" && asset.file_url ? "stale" : asset.status;
}

/** The tone of several items shown as one (an episode scene's line audio): the most urgent. */
export function combinedTone(tones: readonly WorkspaceTone[]): WorkspaceTone {
  const order: WorkspaceTone[] = [
    "failed",
    "generating",
    "pending_approval",
    "stale",
    "draft",
    "none",
  ];
  if (tones.length === 0) {
    return "none";
  }
  if (tones.every((tone) => tone === "approved")) {
    return "approved";
  }
  return order.find((tone) => tones.includes(tone)) ?? "draft";
}

export const TONE_DOT_CLASSES: Record<WorkspaceTone, string> = {
  none: "bg-border-strong",
  draft: "bg-border-strong",
  generating: "bg-info motion-safe:animate-tally",
  pending_approval: "bg-accent",
  approved: "bg-success",
  failed: "bg-danger",
  stale: "bg-stale",
};

const TONE_BLOCK_CLASSES: Record<WorkspaceTone, string> = {
  none: "border border-dashed border-border-strong",
  draft: "border border-border-strong bg-surface-raised",
  generating: "border border-info/60 bg-info/20 motion-safe:animate-pulse",
  pending_approval: "border border-accent/70 bg-accent/25",
  approved: "border border-success/60 bg-success/20",
  failed: "border border-danger/70 bg-danger/20",
  stale: "border border-stale/70 bg-stale/20",
};

export function toneLabel(tone: WorkspaceTone, noneLabel: string, messages: Messages): string {
  if (tone === "none") {
    return noneLabel;
  }
  return tone === "stale" ? messages.workspace.staleLabel : messages.status[tone];
}

/** What a stage shows for one scene in the list. */
export interface WorkspaceRow {
  /** The first line of speech (or another short text). */
  text: string;
  /** Small facts under it: source, duration, version. */
  meta: ReactNode;
  /** Right column under the status dot, e.g. a cost. */
  trailing?: ReactNode;
}

/** A row's small facts: a label, the scene's length, the item's version. */
export function RowMeta({
  label,
  durationMs,
  version,
}: {
  label?: string;
  durationMs?: number;
  version?: number | null;
}) {
  return (
    <>
      {label && <span className="truncate">{label}</span>}
      {durationMs !== undefined && (
        <span className="timecode shrink-0">{(durationMs / 1000).toFixed(1)} s</span>
      )}
      {version ? <span className="timecode shrink-0">v{version}</span> : null}
    </>
  );
}

export interface WorkspaceSceneArgs {
  scene: SceneRead;
  index: number;
  isSelected: boolean;
  /** The inspector tab chosen last (kept across scenes). */
  tab: string;
  onTabChange: (tab: string) => void;
  /** The project's timeline, to place under the centre view. */
  lanes: ReactNode;
  selectOffset: (offset: 1 | -1) => void;
}

export interface StageWorkspaceProps {
  project: ProjectRead;
  /** Each scene's state in this stage, in scene order. */
  tones: readonly WorkspaceTone[];
  /** The status label of a scene without the stage's item. */
  noneLabel: string;
  /** A scene's row; `durationMs` is its length on the timeline. */
  row: (scene: SceneRead, index: number, durationMs: number | undefined) => WorkspaceRow;
  /** Under the scene list: the actions on every scene. */
  sceneActions?: ReactNode;
  actionsLabel: string;
  activeJobCount: number;
  /** More in the status bar (the running job's queue position and ETA). */
  statusExtra?: ReactNode;
  keysHint: string;
  /** A scene's planned length when it has no speech yet (the clip estimate). */
  neededMs?: (sceneId: string) => number | null;
  /** Keep every scene's editor mounted (hidden when not selected), so its local drafts
   * survive moving to another scene. */
  keepScenesMounted?: boolean;
  /** Told when another scene is selected (e.g. to move a preview there). */
  onSelect?: (sceneId: string) => void;
  /** A scene to show now (Play all moving on); null leaves the selection as it is. */
  followSceneId?: string | null;
  /** The selected scene's centre view and inspector (two grid cells). */
  renderScene: (args: WorkspaceSceneArgs) => ReactNode;
  /** M36: `summary` replaces the lane timeline with the scene count and words (Script). */
  timeline?: "lanes" | "summary";
}

/**
 * A stage on wide screens: the scenes on the left, the selected scene's item in the middle
 * over a read-only timeline of the whole project, its settings on the right with the main
 * actions always in reach, and a status bar. Each stage supplies its rows, tones, centre, and
 * inspector; the keys come from `useWorkspaceKeys`.
 */
export function StageWorkspace({
  project,
  tones,
  noneLabel,
  row,
  sceneActions,
  actionsLabel,
  activeJobCount,
  statusExtra,
  keysHint,
  neededMs,
  keepScenesMounted = false,
  onSelect,
  followSceneId = null,
  renderScene,
  timeline: timelineMode = "lanes",
}: StageWorkspaceProps) {
  const messages = useMessages();
  const scenes = project.scenes;
  // `?scene=` (a link from the jobs tray or Home) picks the scene; otherwise the first one
  // waiting for review.
  const requestedId = useSearchParams().get("scene");
  const [selectedId, setSelectedId] = useState<string | null>(
    () =>
      scenes.find((item) => item.id === requestedId)?.id ??
      scenes.find((_, index) => tones[index] === "pending_approval")?.id ??
      scenes[0]?.id ??
      null,
  );
  const [shownRequestId, setShownRequestId] = useState(requestedId);
  if (requestedId !== shownRequestId) {
    setShownRequestId(requestedId);
    if (requestedId !== null && scenes.some((item) => item.id === requestedId)) {
      setSelectedId(requestedId);
    }
  }
  const [tab, setTab] = useState("");
  const [followedId, setFollowedId] = useState(followSceneId);
  if (followSceneId !== followedId) {
    setFollowedId(followSceneId);
    if (followSceneId !== null) {
      setSelectedId(followSceneId);
    }
  }
  const [isCollapsed, setIsCollapsed] = useStoredFlag(SCENES_COLLAPSED_KEY, false);
  const listRef = useRef<HTMLOListElement>(null);
  const foundIndex = scenes.findIndex((scene) => scene.id === selectedId);
  const index = foundIndex === -1 ? 0 : foundIndex;
  const scene = scenes[index];
  const timeline = projectTimeline(project, neededMs);
  const shownId = scene?.id;

  // The selected row stays in view however it was chosen (list, timeline, J / K).
  useEffect(() => {
    if (shownId) {
      listRef.current
        ?.querySelector(`[data-scene-id="${shownId}"]`)
        ?.scrollIntoView({ block: "nearest" });
    }
  }, [shownId]);

  function select(sceneId: string) {
    setSelectedId(sceneId);
    onSelect?.(sceneId);
  }

  function selectOffset(offset: 1 | -1) {
    const next = scenes[Math.min(Math.max(index + offset, 0), scenes.length - 1)];
    if (next) {
      select(next.id);
    }
  }

  usePageCommands(
    scenes.map((item, itemIndex): PageCommand => ({
      id: `scene:${item.id}`,
      group: "project",
      label: messages.commands.goToScene(itemIndex + 1),
      icon: "list",
      detail: {
        kind: "text",
        text: row(item, itemIndex, timeline.scenes[itemIndex]?.durationMs).text,
      },
      run: () => select(item.id),
    })),
  );

  const approvedCount = tones.filter((tone) => tone === "approved").length;
  const staleCount = tones.filter((tone) => tone === "stale").length;
  const failedCount = tones.filter((tone) => tone === "failed").length;
  const lanes = !scene ? null : timelineMode === "summary" ? (
    <ScriptSummary project={project} />
  ) : (
    <WorkspaceLanes
      project={project}
      timeline={timeline}
      tones={tones}
      selectedId={scene.id}
      onSelect={select}
    />
  );

  function args(item: SceneRead, itemIndex: number): WorkspaceSceneArgs {
    return {
      scene: item,
      index: itemIndex,
      isSelected: item.id === scene?.id,
      tab,
      onTabChange: setTab,
      lanes: item.id === scene?.id ? lanes : null,
      selectOffset,
    };
  }

  return (
    <div className="workspace-height flex flex-col">
      <div
        className={`grid min-h-0 flex-1 ${
          isCollapsed
            ? "grid-cols-[44px_minmax(0,1fr)_340px]"
            : "grid-cols-[260px_minmax(0,1fr)_340px]"
        }`}
      >
        <aside
          aria-label={messages.workspace.sceneListLabel}
          className="flex min-h-0 flex-col border-r border-divider bg-panel"
        >
          <div
            className={`flex h-9 shrink-0 items-center gap-2 border-b border-divider ${
              isCollapsed ? "justify-center" : "pr-2 pl-3"
            }`}
          >
            {!isCollapsed && (
              <>
                <h2 className="text-xs font-semibold">{messages.workspace.scenesTitle}</h2>
                <span className="timecode text-2xs text-muted">{scenes.length}</span>
              </>
            )}
            <button
              type="button"
              onClick={() => setIsCollapsed(!isCollapsed)}
              aria-expanded={!isCollapsed}
              aria-label={
                isCollapsed ? messages.workspace.expandScenes : messages.workspace.collapseScenes
              }
              title={
                isCollapsed ? messages.workspace.expandScenes : messages.workspace.collapseScenes
              }
              className={`inline-flex rounded-control p-1 text-muted hover:text-foreground ${FOCUS_RING} ${
                isCollapsed ? "" : "ml-auto"
              }`}
            >
              <Icon name={isCollapsed ? "chevronRight" : "chevronLeft"} className="size-3.5" />
            </button>
          </div>
          <ol ref={listRef} className="min-h-0 flex-1 overflow-y-auto py-1">
            {scenes.map((item, itemIndex) => {
              const tone = tones[itemIndex] ?? "none";
              const label = toneLabel(tone, noneLabel, messages);
              const isCurrent = item.id === scene?.id;
              return isCollapsed ? (
                <li key={item.id} data-scene-id={item.id}>
                  <button
                    type="button"
                    onClick={() => select(item.id)}
                    aria-current={isCurrent ? "true" : undefined}
                    aria-label={`${messages.scene.heading(itemIndex + 1)}: ${label}`}
                    title={`${messages.scene.heading(itemIndex + 1)}: ${label}`}
                    className={`flex h-row w-full flex-col items-center justify-center gap-1 border-l-2 ${FOCUS_RING} ${
                      isCurrent
                        ? "border-l-primary bg-surface-pressed"
                        : "border-l-transparent hover:bg-surface-subtle"
                    }`}
                  >
                    <span className="timecode text-2xs">{itemIndex + 1}</span>
                    <span
                      aria-hidden="true"
                      className={`size-1.5 rounded-pill ${TONE_DOT_CLASSES[tone]}`}
                    />
                  </button>
                </li>
              ) : (
                <SceneRow
                  key={item.id}
                  project={project}
                  scene={item}
                  sceneNumber={itemIndex + 1}
                  row={row(item, itemIndex, timeline.scenes[itemIndex]?.durationMs)}
                  tone={tone}
                  statusLabel={label}
                  isSelected={isCurrent}
                  onSelect={() => select(item.id)}
                />
              );
            })}
          </ol>
          {!isCollapsed && sceneActions && (
            <section aria-label={actionsLabel} className="workspace-actions">
              {sceneActions}
            </section>
          )}
        </aside>

        {keepScenesMounted
          ? scenes.map((item, itemIndex) => (
              <div
                key={item.id}
                className={item.id === scene?.id ? "contents" : "hidden"}
                data-workspace-scene={item.id}
              >
                {renderScene(args(item, itemIndex))}
              </div>
            ))
          : scene && renderScene(args(scene, index))}
      </div>

      <footer className="flex h-6 shrink-0 items-center gap-3 border-t border-divider bg-bar px-3 text-2xs text-muted">
        <span className="timecode">
          {messages.workspace.approved(approvedCount, scenes.length)}
        </span>
        {staleCount > 0 && (
          <span className="timecode text-stale">{messages.workspace.stale(staleCount)}</span>
        )}
        {failedCount > 0 && (
          <span className="timecode text-danger">{messages.workspace.failed(failedCount)}</span>
        )}
        <span aria-hidden="true" className="h-3 w-px bg-divider" />
        <span className="timecode">
          {activeJobCount > 0
            ? messages.workspace.running(activeJobCount)
            : messages.workspace.nothingRunning}
        </span>
        <ProjectJobStatus projectId={project.id} />
        {statusExtra}
        <span className="ml-auto truncate">{keysHint}</span>
      </footer>
    </div>
  );
}

function SceneRow({
  project,
  scene,
  sceneNumber,
  row,
  tone,
  statusLabel,
  isSelected,
  onSelect,
}: {
  project: ProjectRead;
  scene: SceneRead;
  sceneNumber: number;
  row: WorkspaceRow;
  tone: WorkspaceTone;
  statusLabel: string;
  isSelected: boolean;
  onSelect: () => void;
}) {
  const messages = useMessages();
  const image = scene.current_image;
  const isPortrait = project.aspect_ratio === "9:16";
  return (
    <li data-scene-id={scene.id}>
      <button
        type="button"
        onClick={onSelect}
        aria-current={isSelected ? "true" : undefined}
        className={`flex h-row-lg w-full items-center gap-3 border-l-2 px-3 text-left ${FOCUS_RING} ${
          isSelected
            ? "border-l-primary bg-surface-pressed"
            : "border-l-transparent hover:bg-surface-subtle"
        }`}
      >
        <span
          className={`flex shrink-0 items-center justify-center overflow-hidden rounded-[4px] bg-media ${
            isPortrait ? "h-10 w-6" : "h-8 w-14"
          }`}
        >
          {image?.file_url ? (
            <MediaImage
              fileUrl={image.file_url}
              alt=""
              sizes="56px"
              isThumbnail
              isEager
              className="size-full object-cover"
            />
          ) : (
            <Icon name="image" className="size-3 text-media-foreground/40" />
          )}
        </span>
        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="flex min-w-0 items-center gap-2 text-xs">
            <b className="timecode font-semibold">{messages.workspace.sceneTitle(sceneNumber)}</b>
            <span className="truncate text-muted-strong">
              {row.text.split("\n")[0] || messages.workspace.noSpeech}
            </span>
          </span>
          <span className="flex min-w-0 items-center gap-2 text-2xs text-muted">{row.meta}</span>
        </span>
        <span className="flex shrink-0 flex-col items-end gap-1">
          <span
            title={statusLabel}
            className={`size-2 rounded-pill ${TONE_DOT_CLASSES[tone]}`}
            aria-hidden="true"
          />
          <span className="sr-only">{statusLabel}</span>
          {row.trailing}
        </span>
      </button>
    </li>
  );
}

/** Every spoken word of a scene: its narration, or its dialogue lines. */
export function sceneWordCount(scene: SceneRead): number {
  const text = [scene.narration, ...scene.lines.map((line) => line.text)].join(" ").trim();
  return text === "" ? 0 : text.split(/\s+/).length;
}

/** M36: under the Script editor instead of the timeline: "9 scenes · 412 words". */
function ScriptSummary({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const words = project.scenes.reduce((total, scene) => total + sceneWordCount(scene), 0);
  return (
    <p className="timecode shrink-0 border-t border-divider bg-panel px-3 py-2 text-xs text-muted">
      {messages.workspace.scriptSummary(
        messages.workspace.sceneCount(project.scenes.length),
        messages.workspace.wordCount(words),
      )}
    </p>
  );
}

/** The centre column: a toolbar, the stage's notices, the scene's main view, the timeline. */
export function WorkspaceCentre({
  heading,
  toolbar,
  notices,
  lanes,
  bodyRef,
  children,
}: {
  heading: string;
  toolbar: ReactNode;
  notices?: ReactNode;
  lanes: ReactNode;
  bodyRef?: RefObject<HTMLDivElement | null>;
  children: ReactNode;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="flex min-h-0 min-w-0 flex-col">
      <h2 id={headingId} className="sr-only">
        {heading}
      </h2>
      <div className="flex min-h-9 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-divider px-3 py-1">
        {toolbar}
      </div>
      <div ref={bodyRef} className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-3">
        {notices}
        {children}
      </div>
      {lanes}
    </section>
  );
}

export interface WorkspaceTab {
  id: string;
  label: string;
  /** Next to the label: a warning count, a version. */
  badge?: ReactNode;
  content: ReactNode;
}

/** The right column: the scene's heading, tabs, and the actions that stay in reach. */
export function WorkspaceInspector({
  title,
  subtitle,
  status,
  tabs,
  tab,
  onTabChange,
  footer,
}: {
  title: string;
  subtitle?: ReactNode;
  status?: ReactNode;
  tabs: readonly WorkspaceTab[];
  tab: string;
  onTabChange: (tab: string) => void;
  footer?: ReactNode;
}) {
  const messages = useMessages();
  const baseId = useId();
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const current = tabs.find((item) => item.id === tab) ?? tabs[0];

  function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    const offset = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (offset === 0 || !current) {
      return;
    }
    event.preventDefault();
    const position = tabs.indexOf(current);
    const next = tabs[(position + offset + tabs.length) % tabs.length];
    if (next) {
      onTabChange(next.id);
      tabRefs.current[next.id]?.focus();
    }
  }

  return (
    <aside
      aria-label={messages.workspace.inspectorLabel}
      className="flex min-h-0 flex-col border-l border-divider bg-panel"
    >
      <div className="flex h-9 shrink-0 items-center gap-2 border-b border-divider px-3">
        <h2 className="shrink-0 text-xs font-semibold">{title}</h2>
        {subtitle && <span className="min-w-0 truncate text-2xs text-muted">{subtitle}</span>}
        <span className="ml-auto shrink-0">{status}</span>
      </div>
      {tabs.length > 1 && (
        <div
          role="tablist"
          aria-label={messages.workspace.tabsLabel}
          className="flex min-h-9 shrink-0 flex-wrap items-center gap-0.5 border-b border-divider px-2 py-1"
        >
          {tabs.map((item) => (
            <button
              key={item.id}
              ref={(element) => {
                tabRefs.current[item.id] = element;
              }}
              type="button"
              role="tab"
              id={`${baseId}-${item.id}-tab`}
              aria-selected={current?.id === item.id}
              aria-controls={`${baseId}-panel`}
              tabIndex={current?.id === item.id ? 0 : -1}
              onClick={() => onTabChange(item.id)}
              onKeyDown={handleTabKeyDown}
              className={`flex h-control shrink-0 items-center gap-2 rounded-control px-3 text-xs font-medium whitespace-nowrap ${FOCUS_RING} ${
                current?.id === item.id
                  ? "bg-surface-pressed text-foreground"
                  : "text-muted hover:text-foreground"
              }`}
            >
              {item.label}
              {item.badge}
            </button>
          ))}
        </div>
      )}
      <div
        role={tabs.length > 1 ? "tabpanel" : undefined}
        id={`${baseId}-panel`}
        aria-labelledby={tabs.length > 1 ? `${baseId}-${current?.id}-tab` : undefined}
        tabIndex={0}
        className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-3 focus:outline-none"
      >
        {current?.content}
      </div>
      {footer && (
        <div className="flex shrink-0 flex-col gap-2 border-t border-divider bg-panel p-3">
          {footer}
        </div>
      )}
    </aside>
  );
}

/** A tab's warning count. */
export function WarningBadge({ count }: { count: number }) {
  return count > 0 ? (
    <span className="timecode rounded-pill bg-accent-surface px-2 text-2xs text-accent-foreground">
      {count}
    </span>
  ) : null;
}

/** A tab's current version. */
export function VersionBadge({ version }: { version: number | null | undefined }) {
  return version ? <span className="timecode text-2xs text-faint">v{version}</span> : null;
}

export interface WorkspaceNote {
  text: string;
  isWarning: boolean;
}

/** The Notes tab: what a card shows in passing, gathered. */
export function WorkspaceNotes({ notes }: { notes: readonly WorkspaceNote[] }) {
  const messages = useMessages();
  return notes.length > 0 ? (
    <ul className="flex flex-col gap-2">
      {notes.map((note) => (
        <li
          key={note.text}
          className={`rounded-control border border-border px-3 py-2 text-xs ${
            note.isWarning ? "text-accent-strong" : "text-muted-strong"
          }`}
        >
          {note.text}
        </li>
      ))}
    </ul>
  ) : (
    <p className="text-xs text-muted">{messages.workspace.notesEmpty}</p>
  );
}

export interface WorkspaceKeys {
  /** Only the selected scene's editor listens. */
  isActive: boolean;
  onMove: (offset: 1 | -1) => void;
  /** A: approve the current item (only when it can be approved). */
  onApprove?: () => void;
  /** R: regenerate the current item (asks first, with the price when it is paid). */
  onRegenerate?: () => void;
  /** Space plays or pauses the media in this element. */
  viewerRef?: RefObject<HTMLElement | null>;
}

/**
 * J / K scenes, A approve, R regenerate, Space play. Listens on the window before the
 * stage's own J / K / A (which move focus between cards); typing in a field is left alone.
 */
export function useWorkspaceKeys(keys: WorkspaceKeys) {
  const keysRef = useRef(keys);
  useEffect(() => {
    keysRef.current = keys;
  });

  const isActive = keys.isActive;
  useEffect(() => {
    if (!isActive) {
      return;
    }
    function handleKeyDown(event: globalThis.KeyboardEvent) {
      if (event.ctrlKey || event.metaKey || event.altKey || isTyping(event.target)) {
        return;
      }
      const current = keysRef.current;
      let isHandled = true;
      switch (event.key) {
        case "j":
        case "J":
          current.onMove(1);
          break;
        case "k":
        case "K":
          current.onMove(-1);
          break;
        case "a":
        case "A":
          current.onApprove?.();
          break;
        case "r":
        case "R":
          current.onRegenerate?.();
          break;
        case " ":
          // A focused button or link keeps Space for itself; so does a stage with no media.
          if (
            !current.viewerRef ||
            (event.target instanceof HTMLElement &&
              event.target.closest("button, a, summary, [role='tab']"))
          ) {
            isHandled = false;
          } else {
            togglePlayback(current.viewerRef.current);
          }
          break;
        default:
          isHandled = false;
      }
      if (isHandled) {
        event.preventDefault();
        event.stopPropagation();
      }
    }
    window.addEventListener("keydown", handleKeyDown, true);
    return () => window.removeEventListener("keydown", handleKeyDown, true);
  }, [isActive]);
}

/** Plays or pauses the viewer: a player's own button, else the plain video or audio. */
export function togglePlayback(viewer: HTMLElement | null) {
  const button = viewer?.querySelector<HTMLButtonElement>('[data-shortcut="play"]');
  if (button) {
    button.click();
    return;
  }
  const media = viewer?.querySelector<HTMLMediaElement>("video, audio");
  if (media) {
    if (media.paused) {
      void media.play().catch(() => undefined);
    } else {
      media.pause();
    }
  }
}

/** The whole project as the render cuts it: scene blocks in this stage's colours, each voice,
 * and the kept ambience. Read only; a block selects its scene. */
function WorkspaceLanes({
  project,
  timeline,
  tones,
  selectedId,
  onSelect,
}: {
  project: ProjectRead;
  timeline: Timeline;
  tones: readonly WorkspaceTone[];
  selectedId: string;
  onSelect: (sceneId: string) => void;
}) {
  const messages = useMessages();
  const total = Math.max(timeline.totalMs, 1);
  const percent = (ms: number) => `${(ms / total) * 100}%`;
  const castNames = new Map(project.cast.map((character) => [character.id, character.name]));
  const laneName = (lane: string) =>
    lane === NARRATOR_LANE ? messages.clip.narrator : (castNames.get(lane) ?? lane);
  const hasSubtitles = timeline.scenes.some((item) =>
    item.voices.some((voice) => voice.subtitleUrl !== null),
  );
  // What the next render plays (the project's own choice or the series'); the intro and outro
  // are their own segments before the first and after the last scene.
  const music =
    project.music &&
    (project.music.playing_intro_track_id ||
      project.music.playing_bed_track_id ||
      project.music.playing_outro_track_id)
      ? project.music
      : null;

  return (
    <section
      aria-label={messages.workspace.lanesLabel}
      className="shrink-0 border-t border-divider bg-panel px-3 pt-2 pb-2"
    >
      <div className="grid grid-cols-[5rem_minmax(0,1fr)] gap-x-2 gap-y-1 text-2xs">
        <span />
        <div className="relative h-4 text-faint">
          {rulerTicks(timeline.totalMs).map((tick) => (
            <span
              key={tick}
              className="timecode absolute top-0 -translate-x-1/2 first:translate-x-0"
              style={{ left: percent(tick) }}
            >
              {formatTimecode(tick)}
            </span>
          ))}
        </div>

        <LaneLabel>{messages.workspace.lanes.video}</LaneLabel>
        <div className="relative h-6">
          {timeline.scenes.map((item, index) => (
            <button
              key={item.sceneId}
              type="button"
              onClick={() => onSelect(item.sceneId)}
              aria-label={messages.scene.heading(index + 1)}
              aria-current={item.sceneId === selectedId ? "true" : undefined}
              className={`absolute inset-y-0 overflow-hidden rounded-[3px] px-1 text-left ${
                TONE_BLOCK_CLASSES[tones[index] ?? "none"]
              } ${FOCUS_RING} ${item.sceneId === selectedId ? "ring-1 ring-foreground" : ""}`}
              style={{
                left: `calc(${percent(item.startMs)} + 1px)`,
                width: `calc(${percent(item.durationMs)} - 2px)`,
              }}
            >
              <span className="timecode truncate text-2xs">
                {messages.workspace.sceneTitle(index + 1)}
              </span>
            </button>
          ))}
        </div>

        {timeline.voiceLanes.map((lane) => (
          <LaneRow key={lane} label={laneName(lane)}>
            {timeline.scenes.flatMap((item) =>
              item.voices
                .filter((voice) => voice.lane === lane)
                .map((voice) => (
                  <span
                    key={`${item.sceneId}-${voice.offsetMs}`}
                    className={`absolute inset-y-1 rounded-[2px] ${
                      voice.isApproved ? "bg-info/55" : "bg-border-strong"
                    }`}
                    style={{
                      left: percent(item.startMs + voice.offsetMs),
                      width: percent(voice.durationMs),
                    }}
                  />
                )),
            )}
          </LaneRow>
        ))}

        {hasSubtitles && (
          <LaneRow label={messages.workspace.lanes.subtitles}>
            {timeline.scenes.flatMap((item) =>
              item.voices
                .filter((voice) => voice.subtitleUrl !== null)
                .map((voice) => (
                  <SubtitleCues
                    key={`${item.sceneId}-${voice.offsetMs}`}
                    subtitleUrl={voice.subtitleUrl}
                    startMs={item.startMs + voice.offsetMs}
                    percent={percent}
                  />
                )),
            )}
          </LaneRow>
        )}

        {music && (
          <LaneRow label={messages.workspace.lanes.music}>
            {music.playing_bed_track_id && (
              <span className="absolute inset-y-0.5 right-px left-px flex items-center justify-center overflow-hidden rounded-[2px] bg-border-strong text-2xs leading-3 whitespace-nowrap text-muted-strong">
                {messages.music.roles.bed}
              </span>
            )}
            {music.playing_intro_track_id && (
              <MusicEdge side="start">{messages.music.roles.intro}</MusicEdge>
            )}
            {music.playing_outro_track_id && (
              <MusicEdge side="end">{messages.music.roles.outro}</MusicEdge>
            )}
          </LaneRow>
        )}

        <LaneRow label={messages.workspace.lanes.ambience}>
          {timeline.scenes
            .filter((item) => item.hasAmbience)
            .map((item) => (
              <span
                key={item.sceneId}
                className="absolute inset-y-1 rounded-[2px] bg-success/25"
                style={{
                  left: `calc(${percent(item.startMs)} + 1px)`,
                  width: `calc(${percent(item.durationMs)} - 2px)`,
                }}
              />
            ))}
        </LaneRow>
      </div>
    </section>
  );
}

/** One audio version's subtitle cues on the lane; the text shows on hover and when it fits. */
function SubtitleCues({
  subtitleUrl,
  startMs,
  percent,
}: {
  subtitleUrl: string | null;
  startMs: number;
  percent: (ms: number) => string;
}) {
  const cues = useSubtitles(subtitleUrl);
  return (cues.data ?? []).map((cue) => (
    <span
      key={cue.startMs}
      title={cue.text}
      className="absolute inset-y-0.5 overflow-hidden rounded-[2px] bg-surface-raised px-0.5 text-2xs leading-3 whitespace-nowrap text-muted-strong"
      style={{
        left: `calc(${percent(startMs + cue.startMs)} + 1px)`,
        width: `calc(${percent(cue.endMs - cue.startMs)} - 2px)`,
      }}
    >
      {cue.text}
    </span>
  ));
}

/** "Intro" before the first scene or "Outro" after the last, at the lane's edge. */
function MusicEdge({ side, children }: { side: "start" | "end"; children: ReactNode }) {
  return (
    <span
      className={`absolute inset-y-0.5 flex items-center rounded-[2px] bg-surface-raised px-1 text-2xs leading-3 text-foreground shadow-low ${
        side === "start" ? "left-px" : "right-px"
      }`}
    >
      {side === "start" ? `${children} ›` : `‹ ${children}`}
    </span>
  );
}

function LaneLabel({ children }: { children: ReactNode }) {
  return <span className="flex items-center truncate text-muted">{children}</span>;
}

function LaneRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <LaneLabel>{label}</LaneLabel>
      <div className="relative h-4 rounded-[3px] bg-surface-inset">{children}</div>
    </>
  );
}

/** The toolbar's Continue: enabled once every scene's item is approved. */
export function WorkspaceContinueButton({
  label,
  busyLabel,
  isAllApproved,
  isContinuing,
  isDisabled = false,
  onContinue,
}: {
  label: string;
  busyLabel: string;
  isAllApproved: boolean;
  isContinuing: boolean;
  isDisabled?: boolean;
  onContinue: () => void;
}) {
  return (
    <Button
      size="sm"
      variant="primary"
      onClick={onContinue}
      isLoading={isContinuing}
      disabled={!isAllApproved || isDisabled}
      className="shrink-0"
    >
      {isContinuing ? busyLabel : label}
      {!isContinuing && <Icon name="arrowRight" />}
    </Button>
  );
}

/** The status bar's job of this project: the running one (else the first waiting), how far
 * it is or its place in the queue, and the time it may still take. */
function ProjectJobStatus({ projectId }: { projectId: string }) {
  const messages = useMessages();
  const { data: jobs } = useActiveAccountJobs();
  const own = (jobs ?? []).filter((job) => job.project_id === projectId);
  const job = own.find((item) => item.status === "running") ?? own[0];
  // M36: while clips are made, when the last one should be done.
  const hasClips = own.some((item) => item.job_type === "generate_clip");
  const eta = useClipsEta(projectId, hasClips).data?.eta_seconds;
  if (!job) {
    return null;
  }
  const percent = job.status === "running" ? job.progress_percent : null;
  const parts = [
    messages.generation.jobTypes[job.job_type],
    percent !== null && percent !== undefined
      ? `${percent}%`
      : job.status === "running"
        ? null
        : waitingLabel(job, messages),
    job.eta_seconds !== null && job.eta_seconds !== undefined
      ? formatEta(job.eta_seconds, messages)
      : null,
    hasClips && eta !== null && eta !== undefined
      ? messages.accountJobs.clipsLeft(formatEta(eta, messages))
      : null,
  ].filter((part) => part !== null);
  return (
    <span className="flex min-w-0 items-center gap-2 truncate text-info-strong">
      <span
        aria-hidden="true"
        className="size-1.5 shrink-0 rounded-pill bg-info motion-safe:animate-pulse"
      />
      <span className="truncate">{parts.join(" · ")}</span>
    </span>
  );
}
