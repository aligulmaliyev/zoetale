"use client";

import { useState } from "react";

import { EmptyState } from "@/components/ui/empty-state";
import { DeletionSize } from "@/components/deletion-dialogs";
import { InvalidationNotice } from "@/components/invalidation-notice";
import { MusicGenerateForm, MusicUploadForm } from "@/components/music-add-forms";
import { StageLoadError } from "@/components/stage-layout";
import { StatusBadge } from "@/components/status-badge";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { useApproveMusicTrack, useDeleteMusicTrack, useMusicLibrary } from "@/hooks/use-music";
import { useSeries, useSeriesJobPolling, useUpdateSeries } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import {
  mediaUrl,
  type InvalidationRead,
  type MusicLibraryRead,
  type MusicOwner,
  type MusicTrackRead,
  type SeriesRead,
  type SeriesUpdate,
} from "@/lib/api-client";
import {
  isDefaultTrack,
  MUSIC_ROLES,
  ownerOf,
  pickableTracks,
  TRACK_FIELDS,
  tracksByRole,
} from "@/lib/music";
import { formatDuration } from "@/lib/voiceover";

/** The series Music tab: its default tracks, its library, and adding tracks. */
export function SeriesMusic({ seriesId }: { seriesId: string }) {
  const messages = useMessages();
  const { data: series } = useSeries(seriesId);
  const owner: MusicOwner = { kind: "series", id: seriesId };
  const library = useMusicLibrary(owner);
  useSeriesJobPolling(seriesId);

  if (library.error) {
    return <StageLoadError error={library.error} onRetry={() => void library.refetch()} />;
  }
  if (!library.data || !series) {
    return <div className="h-40 animate-pulse rounded-card bg-surface-subtle" />;
  }
  return (
    <div className="flex flex-col gap-8">
      <p className="text-sm text-muted-strong">{messages.music.intro}</p>
      <MusicDefaults series={series} library={library.data} />
      <MusicLibrary
        library={library.data}
        isPicked={(track) => isDefaultTrack(track, defaultsOf(series))}
      />
      <div className="grid gap-6 lg:grid-cols-2">
        <MusicUploadForm owner={owner} library={library.data} />
        <MusicGenerateForm owner={owner} library={library.data} />
      </div>
    </div>
  );
}

type Defaults = Record<(typeof TRACK_FIELDS)[keyof typeof TRACK_FIELDS], string | null>;

function defaultsOf(series: SeriesRead): Defaults {
  return {
    music_intro_track_id: series.music_intro_track_id,
    music_bed_track_id: series.music_bed_track_id,
    music_outro_track_id: series.music_outro_track_id,
  };
}

function MusicDefaults({ series, library }: { series: SeriesRead; library: MusicLibraryRead }) {
  const messages = useMessages();
  const update = useUpdateSeries(series.id);
  const [picks, setPicks] = useState<Defaults>(() => defaultsOf(series));
  const [hasIntroOutro, setHasIntroOutro] = useState(series.has_music_intro_outro);
  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const { dismissToast, showToast } = useToast();
  const text = messages.music;
  const saved = defaultsOf(series);
  const changes: SeriesUpdate = {};
  for (const role of MUSIC_ROLES) {
    const field = TRACK_FIELDS[role];
    if (picks[field] !== saved[field]) {
      changes[field] = picks[field];
    }
  }
  if (hasIntroOutro !== series.has_music_intro_outro) {
    changes.has_music_intro_outro = hasIntroOutro;
  }
  const isDirty = Object.keys(changes).length > 0;

  function save() {
    dismissToast("series-music-saved");
    update.mutate(changes, {
      onSuccess: (result) => {
        setInvalidations(result.invalidations);
        showToast({
          id: "series-music-saved",
          tone: "success",
          message: text.saved,
          duration: 0,
        });
      },
    });
  }

  return (
    <section
      aria-labelledby="music-defaults"
      className="flex flex-col gap-4 border-y border-border py-5"
    >
      <div className="flex flex-col gap-1">
        <h2 id="music-defaults" className="text-lg font-semibold">
          {text.defaultsTitle}
        </h2>
        <p className="text-sm text-muted-strong">{text.defaultsIntro}</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        {MUSIC_ROLES.map((role) => {
          const field = TRACK_FIELDS[role];
          const hint =
            role === "bed" ? text.roleHints.bed : text.roleHints[role](library.intro_max_seconds);
          return (
            <Field key={role} label={text.roles[role]} hint={hint}>
              {(props) => (
                <select
                  {...props}
                  value={picks[field] ?? ""}
                  disabled={update.isPending}
                  onChange={(event) => {
                    dismissToast("series-music-saved");
                    setPicks((current) => ({ ...current, [field]: event.target.value || null }));
                  }}
                  className={INPUT_CLASSES}
                >
                  <option value="">{text.none}</option>
                  {pickableTracks(library.tracks, role).map((track) => (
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
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          checked={hasIntroOutro}
          disabled={update.isPending}
          onChange={(event) => {
            dismissToast("series-music-saved");
            setHasIntroOutro(event.target.checked);
          }}
          className="mt-0.5 size-4 shrink-0 accent-accent"
        />
        <span className="flex flex-col gap-0.5">
          <span className="font-medium">{text.introOutro}</span>
          <span className="text-xs text-muted">{text.introOutroHint}</span>
        </span>
      </label>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" onClick={save} isLoading={update.isPending} disabled={!isDirty}>
          {text.saveDefaults}
        </Button>
      </div>
      <InvalidationNotice invalidations={invalidations} onDismiss={() => setInvalidations([])} />
      {update.error && <ErrorAlert error={update.error} onDismiss={() => update.reset()} />}
    </section>
  );
}

/** A library's tracks by role, each playable, approvable, and deletable. `isPicked`: the
 * track plays by default (a series) or is picked (a narration project). */
export function MusicLibrary({
  library,
  isPicked,
}: {
  library: MusicLibraryRead;
  isPicked: (track: MusicTrackRead) => boolean;
}) {
  const messages = useMessages();
  const grouped = tracksByRole(library.tracks);
  const text = messages.music;
  return (
    <section aria-labelledby="music-library" className="flex flex-col gap-4">
      <h2 id="music-library" className="text-lg font-semibold">
        {text.libraryTitle}
      </h2>
      {library.tracks.length === 0 ? (
        <EmptyState hasZoe body={text.empty} />
      ) : (
        MUSIC_ROLES.filter((role) => grouped[role].length > 0).map((role) => (
          <div key={role} className="flex flex-col gap-2">
            <h3 className="text-sm font-semibold text-muted-strong">{text.roles[role]}</h3>
            <ul className="flex flex-col gap-2">
              {grouped[role].map((track) => (
                <li key={track.id}>
                  <TrackRow track={track} isDefault={isPicked(track)} />
                </li>
              ))}
            </ul>
          </div>
        ))
      )}
    </section>
  );
}

function TrackRow({ track, isDefault }: { track: MusicTrackRead; isDefault: boolean }) {
  const messages = useMessages();
  const approve = useApproveMusicTrack(ownerOf(track));
  const remove = useDeleteMusicTrack(ownerOf(track));
  const [isConfirming, setIsConfirming] = useState(false);
  const text = messages.music;
  const error = approve.error ?? remove.error;
  const busyLabel = track.source === "upload" ? text.checking : text.generating;

  return (
    <Card
      className={`flex flex-col gap-2 p-4 ${
        track.status === "pending_approval" ? "border-l-4 border-l-accent" : ""
      }`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="min-w-0 flex-1 truncate font-medium">{track.title}</span>
        <Badge tone="neutral">{text.source[track.source]}</Badge>
        {isDefault && <Badge tone="accent">{text.isDefault}</Badge>}
        <StatusBadge status={track.status} />
        {track.duration_ms !== null && (
          <span className="text-xs tabular-nums">{formatDuration(track.duration_ms)}</span>
        )}
      </div>
      {track.status === "generating" && (
        <p role="status" className="text-xs text-muted-strong">
          {busyLabel}
        </p>
      )}
      {track.status === "failed" && <Alert tone="error">{text.failed(track.error_message)}</Alert>}
      {track.file_url && track.status !== "generating" && track.status !== "failed" && (
        <audio
          controls
          preload="none"
          src={mediaUrl(track.file_url)}
          aria-label={text.playerLabel(track.title)}
          className="w-full"
        />
      )}
      {track.rights_confirmed_at && <p className="text-xs text-muted">{text.rightsConfirmed}</p>}
      <div className="flex flex-wrap gap-2">
        {track.status === "pending_approval" && (
          <Button
            size="sm"
            variant="accent"
            onClick={() => approve.mutate(track.id)}
            isLoading={approve.isPending}
          >
            {text.approve}
          </Button>
        )}
        {track.status !== "generating" && (
          <Button
            size="sm"
            variant="ghost"
            aria-label={text.deleteLabel(track.title)}
            onClick={() => setIsConfirming(true)}
            disabled={isDefault}
          >
            {text.delete}
          </Button>
        )}
      </div>
      {error && (
        <ErrorAlert
          error={error}
          onDismiss={() => {
            approve.reset();
            remove.reset();
          }}
        />
      )}
      <ConfirmDialog
        isOpen={isConfirming}
        title={text.deleteTitle}
        confirmLabel={text.delete}
        isConfirming={remove.isPending}
        onConfirm={() => remove.mutate(track.id, { onSettled: () => setIsConfirming(false) })}
        onCancel={() => setIsConfirming(false)}
      >
        {text.deleteBody}
        <DeletionSize item={{ type: "music_track", id: track.id }} isOpen={isConfirming} />
      </ConfirmDialog>
    </Card>
  );
}
