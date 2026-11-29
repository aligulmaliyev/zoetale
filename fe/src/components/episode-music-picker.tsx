"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { InvalidationNotice } from "@/components/invalidation-notice";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { refreshProject } from "@/hooks/use-project";
import { useMusicLibrary } from "@/hooks/use-music";
import { useMessages } from "@/i18n/locale-provider";
import {
  updateProject,
  type EpisodeMusicRead,
  type InvalidationRead,
  type MusicMode,
  type MusicOwner,
  type ProjectRead,
  type ProjectUpdate,
} from "@/lib/api-client";
import {
  MUSIC_MODES,
  MUSIC_ROLES,
  NARRATION_MUSIC_MODES,
  pickableTracks,
  TRACK_FIELDS,
} from "@/lib/music";
import { queryKeys } from "@/lib/query-keys";

type Picks = Pick<
  EpisodeMusicRead,
  "music_intro_track_id" | "music_bed_track_id" | "music_outro_track_id"
>;

/** A project's music on its Render page. An episode: the series' tracks, none, or its own
 * picks from the series' library. A narration project: none, or its own picks from its own
 * library. */
export function EpisodeMusicPicker({
  project,
  music,
  isDisabled,
}: {
  project: ProjectRead;
  music: EpisodeMusicRead;
  isDisabled: boolean;
}) {
  const messages = useMessages();
  const isEpisode = project.format === "cartoon";
  const owner: MusicOwner = isEpisode
    ? { kind: "series", id: project.series_id ?? "" }
    : { kind: "project", id: project.id };
  const library = useMusicLibrary(owner);
  const modes = isEpisode ? MUSIC_MODES : NARRATION_MUSIC_MODES;
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<MusicMode>(music.music_mode);
  const [picks, setPicks] = useState<Picks>({
    music_intro_track_id: music.music_intro_track_id,
    music_bed_track_id: music.music_bed_track_id,
    music_outro_track_id: music.music_outro_track_id,
  });
  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const save = useMutation({
    mutationFn: (changes: ProjectUpdate) => updateProject(project.id, changes),
    onSuccess: (result) => {
      queryClient.setQueryData(queryKeys.project(project.id), result);
      setInvalidations(result.invalidations);
      return refreshProject(queryClient, project.id);
    },
  });
  const text = messages.music;
  const tracks = library.data?.tracks ?? [];
  const titles = new Map(tracks.map((track) => [track.id, track.title]));

  const changes: ProjectUpdate = {};
  if (mode !== music.music_mode) {
    changes.music_mode = mode;
  }
  if (mode === "custom") {
    for (const role of MUSIC_ROLES) {
      const field = TRACK_FIELDS[role];
      if (picks[field] !== music[field]) {
        changes[field] = picks[field];
      }
    }
  }
  const isDirty = Object.keys(changes).length > 0;
  const playing = MUSIC_ROLES.flatMap((role) => {
    const id = music[`playing_${role}_track_id`];
    return id ? [text.playing(text.roles[role], titles.get(id) ?? "…")] : [];
  });

  return (
    <section className="flex flex-col gap-4 border-y border-border py-5">
      <div className="flex flex-col gap-1">
        <h3 className="text-base font-semibold">{text.episodeTitle}</h3>
        <p className="text-sm text-muted-strong">
          {isEpisode ? text.episodeIntro : text.projectIntro}
        </p>
      </div>
      <fieldset className="flex flex-col gap-2" disabled={isDisabled || save.isPending}>
        <legend className="sr-only">{text.episodeTitle}</legend>
        <div className="flex flex-wrap gap-4">
          {modes.map((item) => (
            <label key={item} className="flex items-center gap-2 text-sm">
              <input
                type="radio"
                name={`music-mode-${project.id}`}
                value={item}
                checked={mode === item}
                onChange={() => setMode(item)}
                className="accent-accent"
              />
              {text.modes[item]}
            </label>
          ))}
        </div>
        {mode === "custom" && (
          <div className="grid gap-4 sm:grid-cols-3">
            {MUSIC_ROLES.map((role) => {
              const field = TRACK_FIELDS[role];
              return (
                <Field key={role} label={text.roles[role]}>
                  {(props) => (
                    <select
                      {...props}
                      value={picks[field] ?? ""}
                      onChange={(event) =>
                        setPicks((current) => ({ ...current, [field]: event.target.value || null }))
                      }
                      className={INPUT_CLASSES}
                    >
                      <option value="">{text.none}</option>
                      {pickableTracks(tracks, role).map((track) => (
                        <option key={track.id} value={track.id}>
                          {track.title}
                        </option>
                      ))}
                    </select>
                  )}
                </Field>
              );
            })}
          </div>
        )}
      </fieldset>
      {mode === "custom" &&
        library.data &&
        tracks.every((track) => track.status !== "approved") && (
          <p className="text-sm text-muted-strong">{text.noLibrary}</p>
        )}
      <p className="text-sm text-muted-strong">
        {playing.length > 0 ? playing.join(" · ") : text.playingNothing}
      </p>
      <div>
        <Button
          variant="secondary"
          onClick={() => save.mutate(changes)}
          isLoading={save.isPending}
          disabled={!isDirty || isDisabled}
        >
          {text.saveEpisode}
        </Button>
      </div>
      <InvalidationNotice invalidations={invalidations} onDismiss={() => setInvalidations([])} />
      {save.error && <ErrorAlert error={save.error} onDismiss={() => save.reset()} />}
    </section>
  );
}
