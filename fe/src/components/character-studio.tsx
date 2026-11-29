"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";

import { PricedLabel } from "@/components/credits";
import { BackLink } from "@/components/back-link";
import { CharacterAvatar } from "@/components/character-avatar";
import { CharacterFrame } from "@/components/character-frame";
import { CharacterPhotosPanel } from "@/components/character-photos";
import { CharacterUsageList } from "@/components/character-usage";
import { CharacterVoicePanel } from "@/components/character-voice-panel";
import { DeletionSize } from "@/components/deletion-dialogs";
import { DesignVersionHistory, DesignViewCard } from "@/components/design-view-card";
import { ImageLightbox, type LightboxImage } from "@/components/image-lightbox";
import { InvalidationNotice, mergeInvalidations } from "@/components/invalidation-notice";
import { ReadinessIssues, ReadyBadge } from "@/components/ready-badge";
import { toAspectRatio } from "@/components/scene-image-card";
import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { StageLoadError } from "@/components/stage-layout";
import {
  WORKSPACE_MEDIA_QUERY,
  WarningBadge,
  WorkspaceCentre,
  WorkspaceInspector,
  type WorkspaceTab,
} from "@/components/stage-workspace";
import { VoiceDesignPanel } from "@/components/voice-design-panel";
import { VoiceSuggestionsPanel } from "@/components/voice-suggestions-panel";
import { VoiceReplacementNotice, replacedVoices } from "@/components/voice-replacement-notice";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useSaveToLibrary, useUpdateFromLibrary } from "@/hooks/use-library";
import { useMediaQuery } from "@/hooks/use-media-query";
import { usePendingIds } from "@/hooks/use-pending-ids";
import { useSeriesEstimates, useVoiceNames } from "@/hooks/use-project";
import {
  useApproveDesign,
  useDeleteCharacter,
  useGenerateTurnaround,
  useRegenerateDesign,
  useSeries,
  useSeriesJobPolling,
  useSetCharacterArchived,
  useUpdateCharacter,
  useVoiceReplacements,
} from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import type {
  CharacterChangeRead,
  CharacterRead,
  CharacterUpdate,
  CharacterView,
  InvalidationRead,
  JobRead,
  LibraryLook,
  SeriesRead,
} from "@/lib/api-client";
import { ApiError } from "@/lib/api-client";
import {
  TURNAROUND_VIEWS,
  currentDesign,
  isLookMissing,
  lookChangeSendsDesignsToDraft,
  turnaroundViewsToGenerate,
} from "@/lib/characters";
import { routes } from "@/lib/routes";

export function CharacterStudio({
  seriesId,
  characterId,
  isLibrary = false,
}: {
  seriesId: string;
  characterId: string;
  /** M29: a character of the user's library (its own style; no casts, no archive). */
  isLibrary?: boolean;
}) {
  const messages = useMessages();
  const basePath = isLibrary ? routes.characters : routes.series(seriesId).characters;
  const series = useSeries(seriesId);
  const { activeJobs } = useSeriesJobPolling(seriesId);

  if (series.isPending) {
    return (
      <div aria-hidden="true" className="flex flex-col gap-4 lg:p-4">
        <Card className="h-24 animate-pulse" />
        <Card className="h-80 animate-pulse" />
      </div>
    );
  }
  if (series.error) {
    return (
      <div className="lg:p-4">
        <StageLoadError error={series.error} onRetry={() => void series.refetch()} />
      </div>
    );
  }
  const character = series.data.characters.find((item) => item.id === characterId);
  if (!character) {
    return (
      <div className="flex flex-col items-start gap-3 lg:p-4">
        <ErrorAlert error={new ApiError(404, "not_found", messages.errors.notFound)} />
        <Link href={basePath} className={buttonClasses("primary")}>
          {isLibrary ? messages.library.back : messages.character.back}
        </Link>
      </div>
    );
  }
  return (
    <Studio
      series={series.data}
      character={character}
      activeJobs={activeJobs}
      isLibrary={isLibrary}
      basePath={basePath}
    />
  );
}

function Studio({
  series,
  character,
  activeJobs,
  isLibrary,
  basePath,
}: {
  series: SeriesRead;
  character: CharacterRead;
  activeJobs: JobRead[];
  isLibrary: boolean;
  basePath: string;
}) {
  const messages = useMessages();
  const router = useRouter();
  const aspectRatio = toAspectRatio(series.aspect_ratio);
  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const [viewErrors, setViewErrors] = useState<Partial<Record<CharacterView, unknown>>>({});
  const [lightbox, setLightbox] = useState<LightboxImage | null>(null);
  const [isConfirmingDelete, setIsConfirmingDelete] = useState(false);
  const voiceReplacements = useVoiceReplacements({ seriesId: series.id });
  const regenerate = useRegenerateDesign(series.id);
  const generateTurnaround = useGenerateTurnaround(series.id);
  // M36: one design view's price (0 with a free engine: no price shown).
  const viewUsd = useSeriesEstimates(series.id).data?.design_view_usd ?? null;
  const approve = useApproveDesign(series.id);
  const archive = useSetCharacterArchived(series.id);
  const deleteCharacter = useDeleteCharacter(series.id);
  const saveToLibrary = useSaveToLibrary();
  const updateFromLibrary = useUpdateFromLibrary(series.id);
  const regeneratingViews = usePendingIds();
  const approvingViews = usePendingIds();

  const main = currentDesign(character, "main");
  const isMainApproved = main?.status === "approved";
  const toGenerate = turnaroundViewsToGenerate(character);
  const ownReplacements = voiceReplacements.replacements.filter(
    (item) => item.character_id === character.id,
  );
  const voiceName = useVoiceNames(series.language, replacedVoices(ownReplacements));

  function addInvalidations(result: CharacterChangeRead) {
    setInvalidations((current) => mergeInvalidations(current, result.invalidations));
  }

  function setViewError(view: CharacterView, error: unknown) {
    setViewErrors((errors) => ({ ...errors, [view]: error }));
  }

  function handleRegenerate(view: CharacterView) {
    setViewError(view, null);
    regeneratingViews
      .run(view, () => regenerate.mutateAsync({ characterId: character.id, view }))
      .catch((error: unknown) => setViewError(view, error));
  }

  function handleApprove(view: CharacterView) {
    setViewError(view, null);
    approvingViews
      .run(view, () => approve.mutateAsync({ characterId: character.id, view }))
      .catch((error: unknown) => setViewError(view, error));
  }

  function enlarge(view: CharacterView) {
    const design = currentDesign(character, view);
    if (design?.file_url) {
      const viewName = messages.designView.names[view];
      setLightbox({
        fileUrl: design.file_url,
        alt: messages.designView.alt(character.name, viewName, design.version),
        title: `${character.name} · ${viewName}`,
      });
    }
  }

  function viewCard(view: CharacterView, { isReadOnly = false, isLocked = false } = {}) {
    const design = currentDesign(character, view);
    return (
      <DesignViewCard
        characterName={character.name}
        view={view}
        design={design}
        aspectRatio={aspectRatio}
        isReadOnly={isReadOnly}
        isLocked={isLocked || character.is_archived}
        isRegenerating={regeneratingViews.has(view)}
        isApproving={approvingViews.has(view)}
        error={viewErrors[view] ?? null}
        onRegenerate={() => handleRegenerate(view)}
        priceUsd={viewUsd}
        onApprove={() => handleApprove(view)}
        onEnlarge={() => enlarge(view)}
        versionHistory={
          isReadOnly ? null : (
            <DesignVersionHistory
              seriesId={series.id}
              characterId={character.id}
              characterName={character.name}
              view={view}
              current={design}
              isDisabled={isLocked || character.is_archived || design?.status === "generating"}
              onRestored={addInvalidations}
            />
          )
        }
      />
    );
  }

  const isWide = useMediaQuery(WORKSPACE_MEDIA_QUERY);
  const [tab, setTab] = useState("details");

  const archiveButton = !isLibrary && (
    <Button
      size={isWide ? "sm" : "md"}
      onClick={() =>
        archive.mutate({ characterId: character.id, isArchived: !character.is_archived })
      }
      isLoading={archive.isPending}
    >
      {character.is_archived
        ? archive.isPending
          ? messages.studio.unarchiving
          : messages.studio.unarchive
        : archive.isPending
          ? messages.studio.archiving
          : messages.studio.archive}
    </Button>
  );
  const deleteButton = (
    <Button size={isWide ? "sm" : "md"} variant="ghost" onClick={() => setIsConfirmingDelete(true)}>
      {messages.studio.delete}
    </Button>
  );
  const saveToLibraryButton = !isLibrary && (
    <Button
      size={isWide ? "sm" : "md"}
      onClick={() => saveToLibrary.mutate({ characterId: character.id, name: null })}
      isLoading={saveToLibrary.isPending}
      disabled={!isMainApproved}
      title={isMainApproved ? undefined : messages.library.saveNeedsMain}
    >
      {saveToLibrary.isPending ? messages.library.savingToLibrary : messages.library.saveToLibrary}
    </Button>
  );
  const generateMainButton = !main && (
    <Button
      variant="primary"
      size={isWide ? "sm" : "md"}
      onClick={() => handleRegenerate("main")}
      isLoading={regeneratingViews.has("main")}
      disabled={character.is_archived}
    >
      {<PricedLabel label={messages.studio.main.generate} usd={viewUsd} />}
    </Button>
  );
  const generateTurnaroundButton = isMainApproved && toGenerate.length > 0 && (
    <Button
      variant="primary"
      size={isWide ? "sm" : "md"}
      onClick={() => generateTurnaround.mutate(character.id)}
      isLoading={generateTurnaround.isPending}
      disabled={character.is_archived}
    >
      {generateTurnaround.isPending ? (
        messages.common.starting
      ) : (
        <PricedLabel
          label={messages.studio.turnaround.generate(toGenerate.length)}
          usd={viewUsd === null ? null : viewUsd * toGenerate.length}
        />
      )}
    </Button>
  );

  const savedToLibrary = (
    <>
      {saveToLibrary.data && (
        <Alert tone="success" onDismiss={() => saveToLibrary.reset()}>
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {messages.library.savedToLibrary(saveToLibrary.data.name)}
            <Link href={routes.character(saveToLibrary.data.id)} className="font-medium underline">
              {messages.library.openInLibrary}
            </Link>
          </span>
        </Alert>
      )}
      {saveToLibrary.error && (
        <ErrorAlert error={saveToLibrary.error} onDismiss={() => saveToLibrary.reset()} />
      )}
    </>
  );
  const libraryChanged = (
    <>
      {character.is_library_changed && (
        <Alert tone="info" title={messages.library.changedTitle}>
          <div className="flex flex-col gap-2">
            <p>{messages.library.changedBody(character.name)}</p>
            <div className="flex flex-wrap gap-2">
              {(
                [
                  ["series_style", messages.library.updateSeriesStyle],
                  ["library", messages.library.updateLibrary],
                ] as [LibraryLook, string][]
              ).map(([look, label]) => (
                <Button
                  key={look}
                  size="sm"
                  onClick={() => updateFromLibrary.mutate({ characterId: character.id, look })}
                  isLoading={
                    updateFromLibrary.isPending && updateFromLibrary.variables.look === look
                  }
                  disabled={updateFromLibrary.isPending || character.is_archived}
                >
                  {label}
                </Button>
              ))}
            </div>
          </div>
        </Alert>
      )}
      {updateFromLibrary.error && (
        <ErrorAlert error={updateFromLibrary.error} onDismiss={() => updateFromLibrary.reset()} />
      )}
    </>
  );
  const studioNotices = (
    <>
      {character.is_archived && <Alert tone="info">{messages.studio.archivedNotice}</Alert>}
      {archive.error && <ErrorAlert error={archive.error} onDismiss={() => archive.reset()} />}
      {deleteCharacter.error && (
        <ErrorAlert error={deleteCharacter.error} onDismiss={() => deleteCharacter.reset()} />
      )}
      <VoiceReplacementNotice
        replacements={ownReplacements}
        isDismissing={voiceReplacements.isDismissing}
        dismissError={voiceReplacements.dismissError}
        onDismiss={voiceReplacements.dismiss}
        voiceName={voiceName}
      />
      <InvalidationNotice invalidations={invalidations} onDismiss={() => setInvalidations([])} />
    </>
  );
  const photosPanel = (
    <CharacterPhotosPanel
      seriesId={series.id}
      character={character}
      activeJobs={activeJobs}
      isDisabled={character.is_archived}
      onChanged={addInvalidations}
    />
  );
  const voicePanels = (
    <>
      <CharacterVoicePanel
        series={series}
        character={character}
        isDisabled={character.is_archived}
        onChanged={addInvalidations}
      />
      <VoiceSuggestionsPanel
        series={series}
        character={character}
        activeJobs={activeJobs}
        isDisabled={character.is_archived}
        onChanged={addInvalidations}
      />
      {series.tts_provider === "gemini" && (
        // Voice Design makes Gemini voices (M28: not offered to an ElevenLabs series).
        <VoiceDesignPanel
          series={series}
          character={character}
          activeJobs={activeJobs}
          isDisabled={character.is_archived}
          onChanged={addInvalidations}
        />
      )}
    </>
  );
  const turnaroundErrors = (
    <>
      {!isMainApproved && <Alert tone="info">{messages.studio.turnaround.locked}</Alert>}
      {generateTurnaround.error && (
        <ErrorAlert error={generateTurnaround.error} onDismiss={() => generateTurnaround.reset()} />
      )}
    </>
  );
  const dialogs = (
    <>
      <ImageLightbox image={lightbox} onClose={() => setLightbox(null)} />
      <ConfirmDialog
        isOpen={isConfirmingDelete}
        title={messages.studio.deleteTitle}
        confirmLabel={messages.common.delete}
        isConfirming={deleteCharacter.isPending}
        onConfirm={() =>
          deleteCharacter.mutate(character.id, {
            onSuccess: () => router.push(basePath),
            onSettled: () => setIsConfirmingDelete(false),
          })
        }
        onCancel={() => setIsConfirmingDelete(false)}
      >
        {messages.studio.deleteBody(character.name)}
        <DeletionSize item={{ type: "character", id: character.id }} isOpen={isConfirmingDelete} />
      </ConfirmDialog>
    </>
  );

  if (isWide) {
    const frame = messages.studio.frame;
    const tabs: WorkspaceTab[] = [
      {
        id: "details",
        label: frame.tabs.details,
        content: (
          <DetailsForm
            series={series}
            character={character}
            activeJobs={activeJobs}
            isLibrary={isLibrary}
            isInInspector
            onChanged={addInvalidations}
          />
        ),
      },
      { id: "voice", label: frame.tabs.voice, content: voicePanels },
      { id: "photos", label: frame.tabs.photos, content: photosPanel },
      ...(isLibrary
        ? [
            {
              id: "usage",
              label: frame.tabs.usage,
              content: <CharacterUsageList characterId={character.id} />,
            },
          ]
        : [
            {
              id: "library",
              label: frame.tabs.library,
              badge: character.is_library_changed ? <WarningBadge count={1} /> : undefined,
              content: (
                <div className="flex flex-col gap-3">
                  {character.library_character_id && (
                    <p className="text-xs text-muted-strong">{messages.library.fromLibrary}</p>
                  )}
                  {libraryChanged}
                  <p className="text-xs text-muted">{frame.libraryIntro}</p>
                  <div>{saveToLibraryButton}</div>
                  {!isMainApproved && (
                    <p className="text-2xs text-muted">{messages.library.saveNeedsMain}</p>
                  )}
                  {savedToLibrary}
                </div>
              ),
            },
          ]),
    ];
    const isPortrait = aspectRatio === "9:16";
    return (
      <CharacterFrame
        series={series}
        basePath={basePath}
        isLibrary={isLibrary}
        selectedId={character.id}
      >
        <div className="grid min-h-0 grid-cols-[minmax(0,1fr)_360px]">
          <WorkspaceCentre
            heading={character.name}
            lanes={null}
            toolbar={
              <>
                <CharacterAvatar character={character} size="xs" />
                <span className="min-w-0 truncate text-sm font-semibold">{character.name}</span>
                <ReadyBadge character={character} />
                {character.is_archived && (
                  <Badge tone="neutral">{messages.character.archived}</Badge>
                )}
                <span className="ml-auto flex flex-wrap items-center gap-2">
                  {generateMainButton}
                  {generateTurnaroundButton}
                  {archiveButton}
                  {deleteButton}
                </span>
              </>
            }
            notices={
              <>
                {studioNotices}
                {/* The library notice stays in view; the Library tab repeats it with the rest. */}
                {tab !== "library" && libraryChanged}
              </>
            }
          >
            <ReadinessIssues character={character} />
            <div
              className={`grid items-start gap-4 ${
                isPortrait
                  ? "grid-cols-[minmax(0,15rem)_minmax(0,1fr)]"
                  : "grid-cols-[minmax(0,5fr)_minmax(0,7fr)]"
              }`}
            >
              <section aria-labelledby="studio-main-heading" className="flex flex-col gap-2">
                <h3 id="studio-main-heading" className="text-xs font-semibold">
                  {messages.studio.main.title}
                </h3>
                {viewCard("main")}
                <p className="text-2xs text-muted">{messages.studio.main.intro}</p>
              </section>
              <section aria-labelledby="studio-turnaround-heading" className="flex flex-col gap-2">
                <h3 id="studio-turnaround-heading" className="text-xs font-semibold">
                  {messages.studio.turnaround.title}
                </h3>
                {turnaroundErrors}
                <ul className="grid grid-cols-3 gap-2">
                  {TURNAROUND_VIEWS.map((view) => (
                    <li key={view}>{viewCard(view, { isLocked: !isMainApproved })}</li>
                  ))}
                </ul>
                <p className="text-2xs text-muted">{messages.studio.turnaround.intro}</p>
              </section>
            </div>
          </WorkspaceCentre>
          <WorkspaceInspector
            title={character.name}
            subtitle={voiceName(character.voice_name)}
            tabs={tabs}
            tab={tab}
            onTabChange={setTab}
          />
        </div>
        {dialogs}
      </CharacterFrame>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      <BackLink
        href={basePath}
        label={isLibrary ? messages.library.back : messages.character.back}
      />

      <header className="flex flex-col gap-4 sm:flex-row sm:items-start">
        <div className="flex min-w-0 flex-1 items-center gap-4">
          <CharacterAvatar character={character} size="lg" />
          <div className="flex min-w-0 flex-col items-start gap-2">
            <h2 className="max-w-full text-xl font-semibold tracking-tight break-words">
              {character.name}
            </h2>
            <div className="flex flex-wrap items-center gap-2">
              <ReadyBadge character={character} />
              {character.is_archived && <Badge tone="neutral">{messages.character.archived}</Badge>}
            </div>
            <ReadinessIssues character={character} />
          </div>
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          {saveToLibraryButton}
          {archiveButton}
          {deleteButton}
        </div>
      </header>

      {studioNotices}
      {savedToLibrary}
      {libraryChanged}

      <DetailsForm
        series={series}
        character={character}
        activeJobs={activeJobs}
        isLibrary={isLibrary}
        onChanged={addInvalidations}
      />

      {isLibrary && <CharacterUsageList characterId={character.id} />}

      <StudioStep number={1} title={messages.studio.main.title} intro={messages.studio.main.intro}>
        {photosPanel}
        <div className={main ? "sm:max-w-md" : "grid gap-4 sm:grid-cols-2"}>
          {viewCard("main")}
          {!main && (
            <div className="flex flex-col items-start justify-center gap-3">
              {generateMainButton}
            </div>
          )}
        </div>
      </StudioStep>

      <StudioStep
        number={2}
        title={messages.studio.turnaround.title}
        intro={messages.studio.turnaround.intro}
        isLocked={!isMainApproved}
        action={generateTurnaroundButton || null}
      >
        {turnaroundErrors}
        <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <li>{viewCard("main", { isReadOnly: true })}</li>
          {TURNAROUND_VIEWS.map((view) => (
            <li key={view}>{viewCard(view, { isLocked: !isMainApproved })}</li>
          ))}
        </ul>
      </StudioStep>

      <StudioStep
        number={3}
        title={messages.studio.voice.title}
        intro={messages.studio.voice.intro}
      >
        {voicePanels}
      </StudioStep>

      {dialogs}
    </div>
  );
}

interface StudioStepProps {
  number: number;
  title: string;
  intro: string;
  isLocked?: boolean;
  action?: ReactNode;
  children: ReactNode;
}

function StudioStep({ number, title, intro, isLocked = false, action, children }: StudioStepProps) {
  const messages = useMessages();
  const headingId = `studio-step-${number}`;
  return (
    <section aria-labelledby={headingId} className="border-y border-border py-6">
      <div className="flex flex-col gap-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
          <div className="flex min-w-0 flex-1 items-start gap-3">
            <span
              aria-hidden="true"
              className={`flex size-8 shrink-0 items-center justify-center rounded-pill text-xs font-semibold ${
                isLocked ? "border border-border text-muted" : "bg-primary text-primary-foreground"
              }`}
            >
              {number}
            </span>
            <div className="min-w-0">
              <h3 id={headingId} className="text-lg font-semibold tracking-tight">
                <span className="sr-only">{messages.studio.step(number)}: </span>
                {title}
              </h3>
              <p className="mt-1 max-w-2xl text-sm leading-6 text-muted-strong">{intro}</p>
            </div>
          </div>
          {action && <div className="shrink-0">{action}</div>}
        </div>
        <div className={`flex flex-col gap-4 ${isLocked ? "opacity-70" : ""}`}>{children}</div>
      </div>
    </section>
  );
}

function DetailsForm({
  series,
  character,
  activeJobs,
  isLibrary,
  isInInspector = false,
  onChanged,
}: {
  series: SeriesRead;
  character: CharacterRead;
  activeJobs: JobRead[];
  isLibrary: boolean;
  /** In the studio's inspector tab: no section frame, the fields stacked. */
  isInInspector?: boolean;
  onChanged: (result: CharacterChangeRead) => void;
}) {
  const messages = useMessages();
  const update = useUpdateCharacter(series.id);
  const [name, setName] = useState<string | null>(null);
  const [look, setLook] = useState<string | null>(null);
  const [personality, setPersonality] = useState<string | null>(null);
  const [stylePrompt, setStylePrompt] = useState<string | null>(null);
  const [isConfirmingLook, setIsConfirmingLook] = useState(false);
  const fields = messages.characterFields;
  const hasMainDesign = currentDesign(character, "main") !== null;
  const isDescribingLook = activeJobs.some(
    (job) => job.job_type === "describe_character_design" && job.target_id === character.id,
  );

  const values = {
    name: (name ?? character.name).trim(),
    visual_description: (look ?? character.visual_description).trim(),
    personality: (personality ?? character.personality).trim(),
    // M29: only a library character has a style of its own.
    ...(isLibrary ? { style_prompt: (stylePrompt ?? character.style_prompt ?? "").trim() } : {}),
  };
  const changes: CharacterUpdate = Object.fromEntries(
    Object.entries(values).filter(
      ([key, value]) => (character[key as keyof typeof values] ?? "") !== value,
    ),
  );
  const hasChanges = Object.keys(changes).length > 0;
  const isLookChanged = "visual_description" in changes;
  // M34b: with a main design the look may stay empty (it is written from the design); a
  // look that was there cannot be cleared.
  const isLookInvalid = values.visual_description === "" && (!hasMainDesign || isLookChanged);
  const isInvalid = values.name === "" || isLookInvalid;

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!hasChanges || isInvalid) {
      return;
    }
    if (isLookChanged && lookChangeSendsDesignsToDraft(character)) {
      setIsConfirmingLook(true);
      return;
    }
    save();
  }

  function save() {
    update.mutate(
      { characterId: character.id, changes },
      {
        onSuccess: (result) => {
          setName(null);
          setLook(null);
          setPersonality(null);
          setStylePrompt(null);
          onChanged(result);
        },
        onSettled: () => setIsConfirmingLook(false),
      },
    );
  }

  return (
    <section
      aria-labelledby="character-details-heading"
      className={isInInspector ? "" : "border-y border-border py-6"}
    >
      <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-5">
        <div
          className={
            isInInspector
              ? "flex flex-col gap-4"
              : "grid gap-6 lg:grid-cols-[14rem_minmax(0,1fr)] lg:gap-10"
          }
        >
          <h3
            id="character-details-heading"
            className={isInInspector ? "text-xs font-semibold" : "text-base font-semibold"}
          >
            {messages.studio.detailsTitle}
          </h3>
          <div className="flex flex-col gap-4">
            <Field label={fields.name} error={values.name === "" ? fields.nameRequired : undefined}>
              {(props) => (
                <input
                  {...props}
                  value={name ?? character.name}
                  onChange={(event) => setName(event.target.value)}
                  maxLength={60}
                  disabled={update.isPending}
                  className={`${INPUT_CLASSES} ${isInInspector ? "" : "sm:max-w-sm"}`}
                />
              )}
            </Field>
            <Field
              label={fields.visualDescription}
              hint={`${fields.visualDescriptionHint} ${
                hasMainDesign && isLookMissing(values.visual_description)
                  ? messages.studio.lookFromDesignHint
                  : messages.studio.lookChangeHint
              }`}
              error={isLookInvalid ? fields.lookRequired : undefined}
            >
              {(props) => (
                <textarea
                  {...props}
                  value={look ?? character.visual_description}
                  onChange={(event) => setLook(event.target.value)}
                  maxLength={2000}
                  disabled={update.isPending}
                  rows={3}
                  className={`${TEXTAREA_CLASSES} min-h-20`}
                />
              )}
            </Field>
            {isDescribingLook && (
              <p role="status" className="-mt-2 text-xs text-muted-strong">
                {messages.studio.lookDescribing}
              </p>
            )}
            {isLibrary && (
              <Field label={messages.library.stylePrompt} hint={messages.library.stylePromptHint}>
                {(props) => (
                  <textarea
                    {...props}
                    value={stylePrompt ?? character.style_prompt ?? ""}
                    onChange={(event) => setStylePrompt(event.target.value)}
                    maxLength={2000}
                    disabled={update.isPending}
                    rows={2}
                    className={`${TEXTAREA_CLASSES} min-h-16`}
                  />
                )}
              </Field>
            )}
            <Field label={fields.personality} hint={fields.personalityHint}>
              {(props) => (
                <textarea
                  {...props}
                  value={personality ?? character.personality}
                  onChange={(event) => setPersonality(event.target.value)}
                  maxLength={2000}
                  disabled={update.isPending}
                  rows={2}
                  className={`${TEXTAREA_CLASSES} min-h-16`}
                />
              )}
            </Field>
          </div>
        </div>
        {update.error && <ErrorAlert error={update.error} onDismiss={() => update.reset()} />}
        <div className="flex justify-end">
          <Button type="submit" isLoading={update.isPending} disabled={!hasChanges || isInvalid}>
            {update.isPending ? messages.studio.saving : messages.studio.save}
          </Button>
        </div>
      </form>
      <ConfirmDialog
        isOpen={isConfirmingLook}
        title={messages.studio.lookConfirmTitle}
        confirmLabel={messages.studio.lookConfirm}
        confirmVariant="primary"
        isConfirming={update.isPending}
        onConfirm={save}
        onCancel={() => setIsConfirmingLook(false)}
      >
        {messages.studio.lookConfirmBody}
      </ConfirmDialog>
    </section>
  );
}
