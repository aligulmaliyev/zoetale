"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { MAX_LOCATIONS, TEXTAREA_CLASSES } from "@/components/series-locations";
import { ErrorAlert } from "@/components/ui/alert";
import { Button, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Icon } from "@/components/ui/icon";
import { MediaImage } from "@/components/ui/media-image";
import { useToast } from "@/components/ui/toast";
import { useSaveSceneAsLocation } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import type { LocationRead, SceneRead } from "@/lib/api-client";
import { routes } from "@/lib/routes";

interface SceneLocationProps {
  seriesId: string;
  scene: SceneRead;
  locations: LocationRead[];
  isDisabled: boolean;
  /** Set the scene in a location (null: none). Its image goes back to draft. */
  onChange: (locationId: string | null) => Promise<void>;
}

/** An episode scene's location: pick one of the series', or save the approved image as one. */
export function SceneLocation({
  seriesId,
  scene,
  locations,
  isDisabled,
  onChange,
}: SceneLocationProps) {
  const messages = useMessages();
  const text = messages.locations;
  const [isChanging, setIsChanging] = useState(false);
  const [changeError, setChangeError] = useState<unknown>(null);
  const [isSaving, setIsSaving] = useState(false);
  const locationId = scene.location_id ?? null;
  const current = locations.find((location) => location.id === locationId) ?? null;
  const canSaveImage =
    scene.current_image?.status === "approved" && !isDisabled && locations.length < MAX_LOCATIONS;

  function change(value: string) {
    setChangeError(null);
    setIsChanging(true);
    onChange(value === "" ? null : value)
      .catch((error: unknown) => setChangeError(error))
      .finally(() => setIsChanging(false));
  }

  return (
    <div className="flex flex-col gap-2">
      {locations.length > 0 ? (
        <Field label={text.sceneLabel} hint={text.sceneHint}>
          {(props) => (
            <div className="flex items-center gap-2">
              {current && (
                <MediaImage
                  fileUrl={current.file_url}
                  alt={text.alt(current.name)}
                  sizes="40px"
                  className="size-10 shrink-0 rounded-control object-cover ring-1 ring-border"
                />
              )}
              <select
                {...props}
                value={locationId ?? ""}
                disabled={isDisabled || isChanging}
                onChange={(event) => change(event.target.value)}
                className={INPUT_CLASSES}
              >
                <option value="">{text.noLocation}</option>
                {locations.map((location) => (
                  <option key={location.id} value={location.id}>
                    {location.name}
                  </option>
                ))}
              </select>
            </div>
          )}
        </Field>
      ) : (
        <p className="text-xs text-muted">
          <Link href={routes.series(seriesId).locations} className={INLINE_LINK_CLASSES}>
            {text.manage}
          </Link>
        </p>
      )}
      {changeError !== null && (
        <ErrorAlert error={changeError} onDismiss={() => setChangeError(null)} />
      )}
      {isSaving ? (
        <SaveAsLocationForm
          seriesId={seriesId}
          sceneId={scene.id}
          onDone={() => setIsSaving(false)}
        />
      ) : (
        canSaveImage && (
          <Button
            size="sm"
            variant="ghost"
            className="self-start"
            onClick={() => setIsSaving(true)}
          >
            <Icon name="pin" />
            {text.saveFromScene}
          </Button>
        )
      )}
    </div>
  );
}

function SaveAsLocationForm({
  seriesId,
  sceneId,
  onDone,
}: {
  seriesId: string;
  sceneId: string;
  onDone: () => void;
}) {
  const messages = useMessages();
  const text = messages.locations;
  const save = useSaveSceneAsLocation(seriesId);
  const { showToast } = useToast();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    const trimmed = name.trim();
    if (trimmed === "") {
      return;
    }
    save.mutate(
      { scene_id: sceneId, name: trimmed, description: description.trim() },
      {
        onSuccess: (location) => {
          showToast({ tone: "success", message: text.saved(location.name) });
          onDone();
        },
      },
    );
  }

  return (
    <form
      onSubmit={submit}
      aria-label={text.saveFromSceneTitle}
      className="flex flex-col gap-3 rounded-control border border-border bg-surface-subtle p-3"
    >
      <p className="text-xs text-muted-strong">{text.saveFromSceneHint}</p>
      <Field label={text.name}>
        {(props) => (
          <input
            {...props}
            value={name}
            maxLength={80}
            onChange={(event) => setName(event.target.value)}
            className={INPUT_CLASSES}
          />
        )}
      </Field>
      <Field label={text.description} hint={text.descriptionHint}>
        {(props) => (
          <textarea
            {...props}
            value={description}
            maxLength={1000}
            onChange={(event) => setDescription(event.target.value)}
            className={TEXTAREA_CLASSES}
          />
        )}
      </Field>
      {save.error && <ErrorAlert error={save.error} onDismiss={() => save.reset()} />}
      <div className="flex flex-wrap gap-2">
        <Button
          type="submit"
          size="sm"
          variant="primary"
          isLoading={save.isPending}
          disabled={name.trim() === ""}
        >
          {save.isPending ? text.saving : text.saveFromScene}
        </Button>
        <Button size="sm" variant="ghost" disabled={save.isPending} onClick={onDone}>
          {text.cancel}
        </Button>
      </div>
    </form>
  );
}
