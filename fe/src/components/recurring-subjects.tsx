"use client";

import { useState } from "react";

import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useSaveScene, useUpdateRecurringSubjects } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import type {
  InvalidationRead,
  ProjectRead,
  RecurringSubjectRead,
  RecurringSubjectUpdate,
  SceneRead,
} from "@/lib/api-client";
import { sendsImageToDraft } from "@/lib/version-reuse";

/** Mirrors `MAX_RECURRING_SUBJECTS` (backend). */
const MAX_SUBJECTS = 4;
const MAX_NAME_LENGTH = 40;
const MAX_DESCRIPTION_LENGTH = 400;

interface Draft {
  key: string;
  id: string | null;
  name: string;
  description: string;
}

function toDrafts(subjects: RecurringSubjectRead[]): Draft[] {
  return subjects.map((subject) => ({ ...subject, key: subject.id }));
}

function isSameList(drafts: Draft[], subjects: RecurringSubjectRead[]): boolean {
  return (
    drafts.length === subjects.length &&
    drafts.every(
      (draft, index) =>
        draft.id === subjects[index].id &&
        draft.name.trim() === subjects[index].name &&
        draft.description.trim() === subjects[index].description,
    )
  );
}

interface RecurringSubjectsProps {
  project: ProjectRead;
  isDisabled: boolean;
  onInvalidations: (items: InvalidationRead[]) => void;
}

/**
 * M33, narration projects: the people, animals, places, or objects that recur, each drawn from
 * one fixed English description, and which scenes show each one. A change sends the images of
 * the scenes showing it back to draft.
 */
export function RecurringSubjects({
  project,
  isDisabled,
  onInvalidations,
}: RecurringSubjectsProps) {
  const messages = useMessages();
  const text = messages.recurringSubjects;
  const update = useUpdateRecurringSubjects(project.id);
  const saveScene = useSaveScene(project.id);
  const [drafts, setDrafts] = useState<Draft[]>(() => toDrafts(project.recurring_subjects));
  const [savedFrom, setSavedFrom] = useState(project.recurring_subjects);
  const [togglingKey, setTogglingKey] = useState<string | null>(null);
  const [toggleError, setToggleError] = useState<unknown>(null);
  // M36: a toggle that would send a finished image to draft asks first.
  const [pendingToggle, setPendingToggle] = useState<{
    subjectId: string;
    scene: SceneRead;
  } | null>(null);
  if (savedFrom !== project.recurring_subjects) {
    // The server's list changed (a new script, another tab): start again from it.
    setSavedFrom(project.recurring_subjects);
    setDrafts(toDrafts(project.recurring_subjects));
  }

  const isChanged = !isSameList(drafts, project.recurring_subjects);
  const isValid = drafts.every((draft) => draft.name.trim() && draft.description.trim());
  const names = drafts.map((draft) => draft.name.trim().toLocaleLowerCase());
  const hasDuplicateName = new Set(names).size !== names.length;

  function change(key: string, field: "name" | "description", value: string) {
    setDrafts((current) =>
      current.map((draft) => (draft.key === key ? { ...draft, [field]: value } : draft)),
    );
  }

  function save() {
    const body: RecurringSubjectUpdate[] = drafts.map((draft) => ({
      id: draft.id,
      name: draft.name.trim(),
      description: draft.description.trim(),
    }));
    update.mutate(body, { onSuccess: (result) => onInvalidations(result.invalidations) });
  }

  async function toggle(subjectId: string, sceneId: string, subjectIds: string[]) {
    const isShown = subjectIds.includes(subjectId);
    setTogglingKey(`${subjectId}:${sceneId}`);
    setToggleError(null);
    try {
      const result = await saveScene(sceneId, {
        subject_ids: isShown
          ? subjectIds.filter((item) => item !== subjectId)
          : [...subjectIds, subjectId],
      });
      onInvalidations(result.invalidations);
    } catch (error) {
      setToggleError(error);
    } finally {
      setTogglingKey(null);
    }
  }

  return (
    <Card className="flex flex-col gap-4 p-4 sm:p-5">
      <header>
        <h2 className="text-base font-semibold">{text.title}</h2>
        <p className="mt-1 text-sm text-muted-strong">{text.intro}</p>
      </header>
      {drafts.length === 0 && <p className="text-sm text-muted">{text.empty}</p>}
      <ul className="flex flex-col gap-4">
        {drafts.map((draft, index) => (
          <li key={draft.key} className="flex flex-col gap-2 border-t border-divider pt-3">
            <div className="flex items-end gap-2">
              <div className="min-w-0 flex-1">
                <Field label={text.name(index + 1)}>
                  {(props) => (
                    <input
                      {...props}
                      className={INPUT_CLASSES}
                      value={draft.name}
                      maxLength={MAX_NAME_LENGTH}
                      disabled={isDisabled}
                      onChange={(event) => change(draft.key, "name", event.target.value)}
                    />
                  )}
                </Field>
              </div>
              <Button
                variant="ghost"
                size="sm"
                disabled={isDisabled}
                aria-label={text.removeLabel(draft.name.trim() || text.name(index + 1))}
                onClick={() =>
                  setDrafts((current) => current.filter((item) => item.key !== draft.key))
                }
              >
                {text.remove}
              </Button>
            </div>
            <Field label={text.description} hint={text.descriptionHint}>
              {(props) => (
                <textarea
                  {...props}
                  lang="en"
                  rows={2}
                  className={TEXTAREA_CLASSES}
                  value={draft.description}
                  maxLength={MAX_DESCRIPTION_LENGTH}
                  disabled={isDisabled}
                  onChange={(event) => change(draft.key, "description", event.target.value)}
                />
              )}
            </Field>
            {draft.id !== null && project.scenes.length > 0 && (
              <fieldset className="flex flex-col gap-2">
                <legend className="text-xs text-muted">{text.shownIn}</legend>
                <div className="flex flex-wrap gap-2">
                  {project.scenes.map((scene, sceneIndex) => {
                    const subjectId = draft.id as string;
                    const isShown = scene.subject_ids.includes(subjectId);
                    const isBusy = togglingKey === `${subjectId}:${scene.id}`;
                    return (
                      <Button
                        key={scene.id}
                        size="sm"
                        variant={isShown ? "primary" : "secondary"}
                        aria-pressed={isShown}
                        aria-label={text.sceneToggle(sceneIndex + 1)}
                        isLoading={isBusy}
                        disabled={isDisabled || togglingKey !== null}
                        onClick={() =>
                          sendsImageToDraft(scene)
                            ? setPendingToggle({ subjectId, scene })
                            : void toggle(subjectId, scene.id, scene.subject_ids)
                        }
                        className="min-w-8 font-mono tabular-nums"
                      >
                        {sceneIndex + 1}
                      </Button>
                    );
                  })}
                </div>
              </fieldset>
            )}
          </li>
        ))}
      </ul>
      {toggleError !== null && (
        <ErrorAlert error={toggleError} onDismiss={() => setToggleError(null)} />
      )}
      {pendingToggle && (
        <ConfirmDialog
          isOpen
          title={messages.sceneImageInputs.confirmTitle(pendingToggle.scene.position + 1)}
          confirmLabel={messages.sceneImageInputs.confirm}
          onConfirm={() => {
            const { subjectId, scene } = pendingToggle;
            setPendingToggle(null);
            void toggle(subjectId, scene.id, scene.subject_ids);
          }}
          onCancel={() => setPendingToggle(null)}
        >
          <p>{messages.sceneImageInputs.confirmBody(pendingToggle.scene.position + 1)}</p>
        </ConfirmDialog>
      )}
      {update.error && <ErrorAlert error={update.error} onDismiss={() => update.reset()} />}
      {hasDuplicateName && <p className="text-xs font-medium text-danger">{text.duplicateName}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          disabled={isDisabled || drafts.length >= MAX_SUBJECTS}
          onClick={() =>
            setDrafts((current) => [
              ...current,
              { key: crypto.randomUUID(), id: null, name: "", description: "" },
            ])
          }
        >
          {text.add}
        </Button>
        <Button
          size="sm"
          variant="primary"
          disabled={isDisabled || !isChanged || !isValid || hasDuplicateName}
          isLoading={update.isPending}
          onClick={save}
        >
          {update.isPending ? text.saving : text.save}
        </Button>
        {isChanged && <span className="text-xs text-muted">{text.saveHint}</span>}
      </div>
    </Card>
  );
}
