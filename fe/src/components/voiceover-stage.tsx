"use client";

import { useLibraryCharacters } from "@/components/narration-cast";
import { SpeechPaceChoice } from "@/components/speech-pace-choice";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useCallback, useState } from "react";

import { ApprovePendingButton } from "@/components/approve-pending-button";
import { EpisodeVoiceoverEditor } from "@/components/episode-voiceover-stage";
import { InvalidationNotice, mergeInvalidations } from "@/components/invalidation-notice";
import { NarrationStyleEditor } from "@/components/narration-style-editor";
import { PlayAllPlayer } from "@/components/play-all-player";
import { PronunciationEditor } from "@/components/pronunciation-editor";
import { SceneAudioRow, type SceneAudioRowProps } from "@/components/scene-audio-row";
import { SpeechFlag, isSpeechFlagged } from "@/components/speech-review-notes";
import { toAspectRatio } from "@/components/scene-image-card";
import {
  ContinueBar,
  ToFinish,
  StageEmptyState,
  StageHeader,
  StageLink,
  StageLoadError,
  PastStageNotice,
} from "@/components/stage-layout";
import { CardPage } from "@/components/stage-card-page";
import {
  RowMeta,
  StageWorkspace,
  WORKSPACE_MEDIA_QUERY,
  WorkspaceContinueButton,
  assetTone,
} from "@/components/stage-workspace";
import { useReportUnsavedChanges } from "@/components/unsaved-changes";
import { VoicePicker } from "@/components/voice-picker";
import { VoiceReplacementNotice, replacedVoices } from "@/components/voice-replacement-notice";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { PanelDialog } from "@/components/ui/panel-dialog";
import { useToast } from "@/components/ui/toast";
import { useApproveScriptAndResume } from "@/hooks/use-approve-script-and-resume";
import { useJobPolling } from "@/hooks/use-job-polling";
import { useMediaQuery } from "@/hooks/use-media-query";
import { usePageCommands } from "@/hooks/use-page-commands";
import { usePauseOtherAudio } from "@/hooks/use-pause-other-audio";
import { usePendingIds } from "@/hooks/use-pending-ids";
import {
  latestProjectAfterApprovals,
  useAdvanceProject,
  useProject,
  useSaveScene,
  useTtsProviders,
  useVoiceNames,
  useVoices,
} from "@/hooks/use-project";
import { useSceneDrafts } from "@/hooks/use-scene-drafts";
import { useVoiceReplacements } from "@/hooks/use-series";
import {
  useApproveAudio,
  useGenerateAudio,
  useRegenerateAudio,
  useUpdateNarrationStyle,
  useUpdatePronunciations,
  useUpdateSpeechPace,
  useUpdateVoice,
} from "@/hooks/use-voiceover";
import { useMessages } from "@/i18n/locale-provider";
import { unavailableText } from "@/lib/error-message";
import type {
  InvalidationRead,
  PronunciationEntry,
  ProjectRead,
  RegenerateReasonBody,
  SceneRead,
  SpeechPace,
} from "@/lib/api-client";
import { canMakeAudio, isStageBefore } from "@/lib/stage-gates";
import { providerLabel, type VoiceChoice } from "@/lib/tts-providers";
import {
  formatDuration,
  isAudioApproved,
  isNarratorGenderDifferent,
  needsAudio,
  voiceLabel,
} from "@/lib/voiceover";
import { routes } from "@/lib/routes";

type ChangedSetting = { kind: "voice"; voiceName: string } | { kind: "style" };

export function VoiceoverStage({ projectId }: { projectId: string }) {
  const { data: project, isPending, error: loadError, refetch } = useProject(projectId);

  if (isPending) {
    return <AudioSkeletons />;
  }
  if (loadError) {
    return <StageLoadError error={loadError} onRetry={() => void refetch()} />;
  }
  return project.format === "cartoon" ? (
    <EpisodeVoiceoverEditor project={project} />
  ) : (
    <VoiceoverEditor project={project} />
  );
}

function VoiceoverEditor({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const projectId = project.id;
  const scenes = project.scenes;
  const aspectRatio = toAspectRatio(project.aspect_ratio);
  const queryClient = useQueryClient();
  const router = useRouter();

  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const { dismissToast, showToast } = useToast();
  const [pageError, setPageError] = useState<unknown>(null);
  const [voiceError, setVoiceError] = useState<unknown>(null);
  const [styleError, setStyleError] = useState<unknown>(null);
  const [sceneErrors, setSceneErrors] = useState<Record<string, unknown>>({});
  // What changed since the existing audio was made; offers "Regenerate all audio".
  const [changedSetting, setChangedSetting] = useState<ChangedSetting | null>(null);
  const [isConfirmingRegenerateAll, setIsConfirmingRegenerateAll] = useState(false);
  const [playingSceneId, setPlayingSceneId] = useState<string | null>(null);
  const [isContinuing, setIsContinuing] = useState(false);
  const [isNarratorOpen, setIsNarratorOpen] = useState(false);

  usePauseOtherAudio();
  const { activeJobs, isPolling } = useJobPolling(projectId);
  const isWide = useMediaQuery(WORKSPACE_MEDIA_QUERY);
  const providers = useTtsProviders();
  const projectProvider = providers.data?.find(
    (provider) => provider.name === project.tts_provider,
  );
  const isProjectProviderAvailable = projectProvider?.is_available ?? true;
  const voices = useVoices(project.tts_provider, project.language, {
    enabled: isProjectProviderAvailable,
  });
  // M37: the narrator's voice against the only cast member's (a hint, nothing blocked).
  const { characters: libraryCharacters } = useLibraryCharacters();
  const onlyMember = project.library_cast.length === 1 ? project.library_cast[0] : null;
  const onlyMemberVoice = onlyMember
    ? (libraryCharacters.find((character) => character.id === onlyMember.id)?.voice_name ?? null)
    : null;
  const narratorHint =
    onlyMember && isNarratorGenderDifferent(voices.data ?? [], project.voice_name, onlyMemberVoice)
      ? messages.voiceover.narratorGender(onlyMember.name)
      : null;
  const generateAudio = useGenerateAudio(projectId);
  const regenerateAudio = useRegenerateAudio(projectId);
  const approveAudio = useApproveAudio(projectId);
  const updateVoice = useUpdateVoice(projectId);
  const voiceReplacements = useVoiceReplacements({ projectId });
  const replacedVoiceName = useVoiceNames(
    project.language,
    replacedVoices(voiceReplacements.replacements),
  );
  const updateNarrationStyle = useUpdateNarrationStyle(projectId);
  const updatePronunciations = useUpdatePronunciations(projectId);
  const updatePace = useUpdateSpeechPace(projectId);
  const approveScriptAndResume = useApproveScriptAndResume(projectId);
  const advance = useAdvanceProject(projectId);
  const saveScene = useSaveScene(projectId);
  const approvingIds = usePendingIds();
  const regeneratingIds = usePendingIds();
  const confirmingIds = usePendingIds();

  const addInvalidations = useCallback((added: InvalidationRead[]) => {
    setInvalidations((current) => mergeInvalidations(current, added));
  }, []);

  const drafts = useSceneDrafts({
    scenes,
    saveScene: async (sceneId, changes) => {
      const result = await saveScene(sceneId, changes);
      addInvalidations(result.invalidations);
    },
  });
  useReportUnsavedChanges(drafts.hasUnsavedChanges);

  const isStageReached = canMakeAudio(project.stage);
  const lackingCount = scenes.filter(needsAudio).length;
  const approvedCount = scenes.filter(isAudioApproved).length;
  const isAnyAudioGenerating = scenes.some((scene) => scene.current_audio?.status === "generating");
  const hasAnyAudio = scenes.some((scene) => scene.current_audio !== null);

  function setSceneError(sceneId: string, error: unknown) {
    setSceneErrors((errors) => ({ ...errors, [sceneId]: error }));
  }

  function handleGenerate() {
    setPageError(null);
    generateAudio.mutate(false, {
      onSuccess: (jobs) =>
        showToast({
          id: "voiceover-stage-notice",
          tone: "info",
          message: messages.voiceover.queued(jobs.length),
          duration: 0,
        }),
      onError: (error) => setPageError(error),
    });
  }

  function handleRegenerate(sceneId: string, reason?: RegenerateReasonBody) {
    setSceneError(sceneId, null);
    regeneratingIds
      .run(sceneId, () => regenerateAudio.mutateAsync({ sceneId, reason }))
      .catch((error: unknown) => setSceneError(sceneId, error));
  }

  function handleApprove(sceneId: string) {
    setSceneError(sceneId, null);
    approvingIds
      .run(sceneId, () => approveAudio.mutateAsync(sceneId))
      .catch((error: unknown) => setSceneError(sceneId, error));
  }

  function handleConfirmText(sceneId: string) {
    setSceneError(sceneId, null);
    dismissToast("voiceover-stage-notice");
    confirmingIds
      .run(sceneId, async () => {
        try {
          // Unsaved text is saved first, so the approval never applies to old text.
          await drafts.save(sceneId);
        } catch {
          return;
        }
        const stage = await approveScriptAndResume.mutateAsync({
          sceneId,
          resumeStage: "voiceover",
        });
        if (stage !== null) {
          showToast({
            id: "voiceover-stage-notice",
            tone: "info",
            message:
              stage === "voiceover"
                ? messages.voiceover.textConfirmed
                : messages.voiceover.stillAtStage(messages.stage[stage]),
            duration: 0,
          });
        }
      })
      .catch((error: unknown) => setSceneError(sceneId, error));
  }

  function handleSaveVoice(choice: VoiceChoice) {
    setVoiceError(null);
    updateVoice.mutate(choice, {
      onSuccess: (result) => {
        addInvalidations(result.invalidations);
        if (hasAnyAudio) {
          setChangedSetting({ kind: "voice", voiceName: choice.voiceName });
        }
      },
      onError: (error) => setVoiceError(error),
    });
  }

  function handleSaveNarrationStyle(narrationStyle: string) {
    setStyleError(null);
    updateNarrationStyle.mutate(narrationStyle, {
      onSuccess: (result) => {
        addInvalidations(result.invalidations);
        // A voice change already offers regeneration; its prompt covers the style too.
        if (hasAnyAudio && changedSetting?.kind !== "voice") {
          setChangedSetting({ kind: "style" });
        }
      },
      onError: (error) => setStyleError(error),
    });
  }

  function handleSavePace(pace: SpeechPace) {
    updatePace.mutate(pace, {
      onSuccess: (result) => {
        addInvalidations(result.invalidations);
        if (hasAnyAudio && changedSetting?.kind !== "voice") {
          setChangedSetting({ kind: "style" });
        }
      },
    });
  }

  function handleSavePronunciations(pronunciations: PronunciationEntry[]) {
    updatePronunciations.mutate(pronunciations, {
      onSuccess: (result) => addInvalidations(result.invalidations),
    });
  }

  function handleRegenerateAll() {
    setPageError(null);
    generateAudio.mutate(true, {
      onSuccess: (jobs) => {
        setChangedSetting(null);
        showToast({
          id: "voiceover-stage-notice",
          tone: "info",
          message: messages.voiceover.queued(jobs.length),
          duration: 0,
        });
      },
      onError: (error) => setPageError(error),
      onSettled: () => setIsConfirmingRegenerateAll(false),
    });
  }

  async function handleContinue() {
    setIsContinuing(true);
    setPageError(null);
    dismissToast("voiceover-stage-notice");
    try {
      await drafts.flushAll();
      // A saved narration edit invalidates its audio; check the latest data, not this render's.
      const latest = await latestProjectAfterApprovals(queryClient, projectId);
      if (!latest || latest.scenes.length === 0 || !latest.scenes.every(isAudioApproved)) {
        showToast({
          id: "voiceover-stage-notice",
          tone: "info",
          message: messages.voiceover.continueNeedsReview,
          duration: 0,
        });
        return;
      }
      await advance.mutateAsync();
      router.push(routes.project(projectId).animation);
    } catch (error) {
      setPageError(error);
    } finally {
      setIsContinuing(false);
    }
  }

  const changedNotice = (() => {
    if (changedSetting === null) {
      return null;
    }
    if (changedSetting.kind === "style") {
      return {
        title: messages.narrationStyle.changedTitle,
        body: messages.narrationStyle.changedBody,
        action: messages.narrationStyle.regenerateAll,
      };
    }
    const voice = voices.data?.find((item) => item.short_name === changedSetting.voiceName);
    return {
      title: messages.voice.changedTitle(voice ? voiceLabel(voice) : changedSetting.voiceName),
      body: messages.voice.changedBody,
      action: messages.voice.regenerateAll,
    };
  })();

  function rowProps(scene: SceneRead, index: number): SceneAudioRowProps {
    return {
      scene,
      sceneNumber: index + 1,
      aspectRatio,
      narration: drafts.getValue(scene, "narration"),
      isDirty: drafts.isDirty(scene.id),
      isSaving: drafts.isSaving(scene.id),
      isApproving: approvingIds.has(scene.id),
      isRegenerating: regeneratingIds.has(scene.id),
      isConfirmingText: confirmingIds.has(scene.id),
      isLocked: !isStageReached,
      isPlaying: playingSceneId === scene.id,
      error: drafts.getSaveError(scene.id) ?? sceneErrors[scene.id] ?? null,
      onNarrationChange: (value) => drafts.setField(scene, "narration", value),
      onSaveNarration: () => void drafts.save(scene.id).catch(() => undefined),
      onDiscardNarration: () => drafts.discard(scene.id),
      onConfirmText: () => handleConfirmText(scene.id),
      onApprove: () => handleApprove(scene.id),
      onRegenerate: (reason) => handleRegenerate(scene.id, reason),
    };
  }

  const approvePending = (
    <ApprovePendingButton project={project} kind="audio" isDisabled={drafts.hasUnsavedChanges} />
  );
  const notices = (
    <>
      {project.stage === "script" && hasAnyAudio && (
        <Alert tone="warning">
          <p>{messages.voiceover.movedBackToScript}</p>
        </Alert>
      )}
      {!isStageReached && scenes.length > 0 && !(project.stage === "script" && hasAnyAudio) && (
        <Alert tone="warning">
          <p>{messages.voiceover.notReached}</p>
          <div className="mt-1">
            <StageLink projectId={projectId} stage={project.stage} variant="inline" />
          </div>
        </Alert>
      )}
      {project.stage === "storyboard" && <Alert tone="info">{messages.voiceover.parallel}</Alert>}
      {!isStageBefore(project.stage, "voiceover") && project.stage !== "voiceover" && (
        <PastStageNotice
          projectId={project.id}
          text={messages.voiceover.pastStage(messages.stage[project.stage])}
        />
      )}
      {pageError !== null && <ErrorAlert error={pageError} onDismiss={() => setPageError(null)} />}
      <VoiceReplacementNotice
        replacements={voiceReplacements.replacements}
        isDismissing={voiceReplacements.isDismissing}
        dismissError={voiceReplacements.dismissError}
        onDismiss={voiceReplacements.dismiss}
        voiceName={replacedVoiceName}
      />
      {changedNotice !== null && (
        <Alert tone="info" title={changedNotice.title} onDismiss={() => setChangedSetting(null)}>
          <p>{changedNotice.body}</p>
          <Button
            size="sm"
            variant="primary"
            className="mt-2"
            onClick={() => setIsConfirmingRegenerateAll(true)}
            disabled={
              !isStageReached ||
              !isProjectProviderAvailable ||
              isAnyAudioGenerating ||
              drafts.hasUnsavedChanges ||
              generateAudio.isPending
            }
          >
            {changedNotice.action}
          </Button>
        </Alert>
      )}
      <InvalidationNotice invalidations={invalidations} onDismiss={() => setInvalidations([])} />
    </>
  );
  const voiceSettings = (
    <>
      {projectProvider && !projectProvider.is_available && (
        <Alert
          tone="warning"
          title={messages.ttsProvider.projectUnavailableTitle(
            providerLabel(project.tts_provider, messages),
          )}
        >
          <p>
            {messages.ttsProvider.projectUnavailableBody(
              unavailableText(projectProvider, messages),
            )}
          </p>
        </Alert>
      )}
      {narratorHint && <p className="text-xs text-muted-strong">{narratorHint}</p>}
      <VoicePicker
        language={project.language}
        voiceName={project.voice_name}
        provider={project.tts_provider}
        switchBody={messages.ttsProvider.switchProjectBody}
        isSaving={updateVoice.isPending}
        error={voiceError}
        onSave={handleSaveVoice}
      />
      <NarrationStyleEditor
        narrationStyle={project.narration_style}
        isSaving={updateNarrationStyle.isPending}
        error={styleError}
        onSave={handleSaveNarrationStyle}
      />
      <SpeechPaceChoice
        value={
          updatePace.isPending ? (updatePace.variables ?? project.speech_pace) : project.speech_pace
        }
        onChange={handleSavePace}
        isDisabled={updatePace.isPending}
      />
      {updatePace.error && <ErrorAlert error={updatePace.error} />}
      <PronunciationEditor
        entries={project.pronunciations}
        isSaving={updatePronunciations.isPending}
        error={updatePronunciations.error}
        onSave={handleSavePronunciations}
        provider={project.tts_provider}
      />
    </>
  );
  const narratorButton = (
    <Button size="sm" onClick={() => setIsNarratorOpen(true)}>
      <Icon name="mic" className="size-3.5" />
      {messages.narratorDialog.button}
    </Button>
  );
  const narratorDialog = isNarratorOpen && (
    <PanelDialog
      title={messages.narratorDialog.title}
      intro={messages.narratorDialog.intro}
      onClose={() => setIsNarratorOpen(false)}
    >
      {voiceSettings}
    </PanelDialog>
  );
  const generateButton = (
    <Button
      variant="primary"
      onClick={handleGenerate}
      isLoading={generateAudio.isPending}
      disabled={drafts.hasUnsavedChanges}
    >
      {generateAudio.isPending
        ? messages.common.starting
        : messages.voiceover.generateButton(lackingCount)}
    </Button>
  );
  const canGenerate = isStageReached && lackingCount > 0;
  usePageCommands(
    canGenerate && !drafts.hasUnsavedChanges && !generateAudio.isPending
      ? [
          {
            id: "generate-audio",
            group: "actions",
            label: messages.voiceover.generateButton(lackingCount),
            icon: "mic",
            run: handleGenerate,
          },
        ]
      : [],
  );
  const dialogs = (
    <>
      {narratorDialog}
      <ConfirmDialog
        isOpen={isConfirmingRegenerateAll}
        title={messages.voice.regenerateAllTitle}
        confirmLabel={messages.voice.regenerateAllConfirm}
        confirmVariant="primary"
        isConfirming={generateAudio.isPending}
        onConfirm={handleRegenerateAll}
        onCancel={() => setIsConfirmingRegenerateAll(false)}
      >
        {messages.voice.regenerateAllBody(scenes.length)}
      </ConfirmDialog>
    </>
  );

  if (isWide && isStageReached && scenes.length > 0) {
    const toolbar = (
      <>
        <p className="min-w-0 flex-1 truncate text-xs text-muted">{messages.voiceover.intro}</p>
        {narratorButton}
        {project.stage === "voiceover" && (
          <WorkspaceContinueButton
            label={messages.voiceover.continue}
            busyLabel={messages.voiceover.continuing}
            isAllApproved={approvedCount === scenes.length}
            isContinuing={isContinuing}
            isDisabled={isPolling}
            onContinue={() => void handleContinue()}
          />
        )}
      </>
    );
    return (
      <>
        <StageWorkspace
          project={project}
          tones={scenes.map((scene) => assetTone(scene.current_audio))}
          noneLabel={messages.workspace.noAudio}
          row={(scene) => ({
            text: scene.narration,
            meta: (
              <RowMeta
                label={
                  scene.current_audio?.duration_ms
                    ? formatDuration(scene.current_audio.duration_ms)
                    : undefined
                }
                version={scene.current_audio?.version}
              />
            ),
            trailing: <SpeechFlag isFlagged={isSpeechFlagged(scene.current_audio)} />,
          })}
          sceneActions={
            <>
              <PlayAllPlayer scenes={scenes} onPlayingSceneChange={setPlayingSceneId} isCompact />
              {canGenerate && (
                <>
                  <p className="text-xs text-muted-strong">
                    {messages.voiceover.generateBody(lackingCount)}
                  </p>
                  {generateButton}
                </>
              )}
              {approvePending}
            </>
          }
          actionsLabel={messages.workspace.actions.voiceover}
          activeJobCount={activeJobs.length}
          statusExtra={<ToFinish projectId={project.id} stage="voiceover" />}
          keysHint={messages.workspace.keysHints.voiceover}
          followSceneId={playingSceneId}
          renderScene={(args) => (
            <SceneAudioRow
              key={args.scene.id}
              {...rowProps(args.scene, args.index)}
              workspace={{
                args,
                toolbar,
                notices,
                onInvalidations: addInvalidations,
              }}
            />
          )}
        />
        {dialogs}
      </>
    );
  }

  return (
    <CardPage isWide={isWide} project={project} activeJobs={activeJobs}>
      <div className="flex flex-col gap-6 pb-28">
        <StageHeader
          title={messages.voiceover.heading}
          intro={messages.voiceover.intro}
          actions={
            <>
              {narratorButton}
              {approvePending}
            </>
          }
        />

        {notices}

        {canGenerate && (
          <Card className="flex flex-wrap items-center gap-3 p-4">
            <div className="min-w-0 flex-1">
              <h3 className="text-base font-semibold">{messages.voiceover.generateTitle}</h3>
              <p className="text-sm text-muted-strong">
                {messages.voiceover.generateBody(lackingCount)}
              </p>
            </div>
            {generateButton}
          </Card>
        )}

        {scenes.length > 0 && (
          <PlayAllPlayer scenes={scenes} onPlayingSceneChange={setPlayingSceneId} />
        )}

        {scenes.length === 0 ? (
          <StageEmptyState
            title={messages.voiceover.noScenesTitle}
            body={messages.voiceover.noScenesBody}
            action={<StageLink projectId={projectId} stage="script" />}
          />
        ) : (
          <ol className="flex flex-col gap-4">
            {scenes.map((scene, index) => (
              <li key={scene.id}>
                <SceneAudioRow {...rowProps(scene, index)} />
              </li>
            ))}
          </ol>
        )}

        {scenes.length > 0 && project.stage === "voiceover" && (
          <ContinueBar
            approvedCount={approvedCount}
            totalCount={scenes.length}
            label={messages.voiceover.continue}
            busyLabel={messages.voiceover.continuing}
            isContinuing={isContinuing}
            isDisabled={isPolling}
            onContinue={() => void handleContinue()}
            extra={<ToFinish projectId={project.id} stage="voiceover" />}
          />
        )}

        {dialogs}
      </div>
    </CardPage>
  );
}

function AudioSkeletons() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-4">
      {[0, 1, 2].map((index) => (
        <Card key={index} className="flex animate-pulse gap-4 p-4">
          <div className="aspect-video w-32 rounded-control bg-surface-subtle" />
          <div className="flex flex-1 flex-col gap-3">
            <div className="h-4 w-24 rounded-control bg-surface-subtle" />
            <div className="h-10 rounded-control bg-surface-subtle" />
          </div>
        </Card>
      ))}
    </div>
  );
}
