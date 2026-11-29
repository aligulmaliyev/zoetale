"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type { SceneRead, SceneUpdate } from "@/lib/api-client";

export type SceneField = "narration" | "image_prompt" | "motion_prompt";

const SCENE_FIELDS: readonly SceneField[] = ["narration", "image_prompt", "motion_prompt"];

function fieldLabel(field: SceneField, messages: Messages): string {
  const labels: Record<SceneField, string> = {
    narration: messages.scene.narration,
    image_prompt: messages.scene.imagePrompt,
    motion_prompt: messages.clip.motionPrompt,
  };
  return labels[field];
}

type SceneDraft = Partial<Record<SceneField, string>>;
type Drafts = Record<string, SceneDraft>;
type SceneChanges = Pick<SceneUpdate, SceneField>;

interface UseSceneDraftsOptions {
  scenes: SceneRead[];
  saveScene: (sceneId: string, changes: SceneChanges) => Promise<unknown>;
}

function changedFields(scene: SceneRead | undefined, draft: SceneDraft | undefined): SceneChanges {
  const changes: SceneChanges = {};
  if (!scene || !draft) {
    return changes;
  }
  for (const field of SCENE_FIELDS) {
    const value = draft[field];
    if (value !== undefined && value !== scene[field]) {
      changes[field] = value;
    }
  }
  return changes;
}

function withoutEmpty(drafts: Drafts, sceneId: string, draft: SceneDraft): Drafts {
  const next = { ...drafts };
  if (Object.keys(draft).length === 0) {
    delete next[sceneId];
  } else {
    next[sceneId] = draft;
  }
  return next;
}

/**
 * Local edits of scene text, kept apart from server data.
 *
 * - A field shows its draft while it differs from the server, so refetches (polling, other
 *   mutations) never overwrite unsaved text; clean fields always show fresh server data.
 * - Saves of one scene never overlap: `save` waits for a running save, then sends whatever is
 *   still unsaved. Approve / Continue call `save` / `flushAll` first, so they never act on old text.
 */
export function useSceneDrafts({ scenes, saveScene }: UseSceneDraftsOptions) {
  const messages = useMessages();
  const [drafts, setDrafts] = useState<Drafts>({});
  const [savingIds, setSavingIds] = useState<ReadonlySet<string>>(new Set());
  const [saveErrors, setSaveErrors] = useState<Record<string, unknown>>({});

  // Async saves read the latest values through refs, not a stale render closure.
  const draftsRef = useRef<Drafts>({});
  const scenesRef = useRef(new Map<string, SceneRead>());
  const saveSceneRef = useRef(saveScene);
  const inFlightSaves = useRef(new Map<string, Promise<void>>());

  useEffect(() => {
    scenesRef.current = new Map(scenes.map((scene) => [scene.id, scene]));
    saveSceneRef.current = saveScene;
  });

  const commitDrafts = useCallback((next: Drafts) => {
    draftsRef.current = next;
    setDrafts(next);
  }, []);

  const setSaveError = useCallback((sceneId: string, error: unknown) => {
    setSaveErrors((errors) => {
      const next = { ...errors };
      if (error === null) {
        delete next[sceneId];
      } else {
        next[sceneId] = error;
      }
      return next;
    });
  }, []);

  const setSaving = useCallback((sceneId: string, isSaving: boolean) => {
    setSavingIds((ids) => {
      const next = new Set(ids);
      if (isSaving) {
        next.add(sceneId);
      } else {
        next.delete(sceneId);
      }
      return next;
    });
  }, []);

  const setField = useCallback(
    (scene: SceneRead, field: SceneField, value: string) => {
      const draft = { ...draftsRef.current[scene.id] };
      if (value === scene[field]) {
        delete draft[field];
      } else {
        draft[field] = value;
      }
      commitDrafts(withoutEmpty(draftsRef.current, scene.id, draft));
      setSaveError(scene.id, null);
    },
    [commitDrafts, setSaveError],
  );

  const discard = useCallback(
    (sceneId: string) => {
      commitDrafts(withoutEmpty(draftsRef.current, sceneId, {}));
      setSaveError(sceneId, null);
    },
    [commitDrafts, setSaveError],
  );

  const save = useCallback(
    async (sceneId: string): Promise<void> => {
      let running = inFlightSaves.current.get(sceneId);
      while (running) {
        await running.catch(() => undefined);
        running = inFlightSaves.current.get(sceneId);
      }

      const changes = changedFields(scenesRef.current.get(sceneId), draftsRef.current[sceneId]);
      if (Object.keys(changes).length === 0) {
        return;
      }
      const emptyField = SCENE_FIELDS.find((field) => changes[field]?.trim() === "");
      if (emptyField) {
        const error = new Error(messages.scene.emptyField(fieldLabel(emptyField, messages)));
        setSaveError(sceneId, error);
        throw error;
      }

      const request = (async () => {
        setSaving(sceneId, true);
        setSaveError(sceneId, null);
        try {
          await saveSceneRef.current(sceneId, changes);
          // Drop only what was sent; text typed while the request ran stays a draft.
          const draft = { ...draftsRef.current[sceneId] };
          for (const field of SCENE_FIELDS) {
            if (changes[field] !== undefined && draft[field] === changes[field]) {
              delete draft[field];
            }
          }
          commitDrafts(withoutEmpty(draftsRef.current, sceneId, draft));
        } catch (error) {
          setSaveError(sceneId, error);
          throw error;
        } finally {
          inFlightSaves.current.delete(sceneId);
          setSaving(sceneId, false);
        }
      })();
      inFlightSaves.current.set(sceneId, request);
      return request;
    },
    [commitDrafts, messages, setSaveError, setSaving],
  );

  const dirtyIds = useMemo(
    () =>
      new Set(
        scenes
          .filter((scene) => Object.keys(changedFields(scene, drafts[scene.id])).length > 0)
          .map((scene) => scene.id),
      ),
    [scenes, drafts],
  );

  const flushAll = useCallback(async () => {
    const sceneIds = new Set([...Object.keys(draftsRef.current), ...inFlightSaves.current.keys()]);
    await Promise.all([...sceneIds].map((sceneId) => save(sceneId)));
  }, [save]);

  const getValue = useCallback(
    (scene: SceneRead, field: SceneField) => drafts[scene.id]?.[field] ?? scene[field],
    [drafts],
  );

  return {
    getValue,
    setField,
    save,
    flushAll,
    discard,
    isDirty: (sceneId: string) => dirtyIds.has(sceneId),
    isSaving: (sceneId: string) => savingIds.has(sceneId),
    getSaveError: (sceneId: string): unknown => saveErrors[sceneId] ?? null,
    hasUnsavedChanges: dirtyIds.size > 0 || savingIds.size > 0,
  };
}
