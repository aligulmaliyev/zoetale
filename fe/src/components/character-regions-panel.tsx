"use client";

import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

import { MediaFrame } from "@/components/media-frame";
import { Button } from "@/components/ui/button";
import { MediaImage } from "@/components/ui/media-image";
import { Spinner } from "@/components/ui/spinner";
import { useMessages } from "@/i18n/locale-provider";
import type { CharacterRead, CharacterRegionEdit, SceneRead } from "@/lib/api-client";
import {
  KEY_STEP,
  REGION_SCALE,
  boxPercent,
  defaultBox,
  hasRegions,
  missingSpeakers,
  moveBox,
  regionEdits,
  regionRows,
  resizeBox,
  sameBoxes,
  type Box,
  type RegionRow,
} from "@/lib/regions";

export interface CharacterRegionsPanelProps {
  scene: SceneRead;
  sceneNumber: number;
  /** The episode's cast: the names drawn on the boxes. */
  cast: readonly CharacterRead[];
  /** The image's `sizes` in the card's layout. */
  imageSizes: string;
  /** Lip-sync is the scene's source: a speaking character without a box blocks its clip. */
  isLipSync: boolean;
  /** The characters of this image are being found (a job, or the request starting it). */
  isDetecting: boolean;
  isSaving: boolean;
  isLocked: boolean;
  /** The scene has a finished lip-sync clip: other boxes send it back to draft. */
  hasFinishedClip: boolean;
  onDetect: () => void;
  /** Resolves when saved; the card shows a failure. */
  onSave: (regions: CharacterRegionEdit[]) => Promise<unknown>;
}

interface Drag {
  index: number;
  mode: "move" | "resize";
  startX: number;
  startY: number;
  startBox: Box;
  width: number;
  height: number;
}

/**
 * The characters shown in a lip-sync scene with several of them (M26): their boxes over the
 * image, with names, and a small editor (drag a box to move it, its corner to resize it; the
 * arrow keys do the same, Shift resizes). Each character's voice moves only the lips inside
 * its box. Shown whatever the scene's source, so the boxes can be found before lip-sync is
 * chosen; what is missing is "your turn" (amber) only on a lip-sync scene.
 */
export function CharacterRegionsPanel({
  scene,
  sceneNumber,
  cast,
  imageSizes,
  isLipSync,
  isDetecting,
  isSaving,
  isLocked,
  hasFinishedClip,
  onDetect,
  onSave,
}: CharacterRegionsPanelProps) {
  const messages = useMessages();
  const text = messages.characterRegions;
  const overlayRef = useRef<HTMLDivElement>(null);
  const dragRef = useRef<Drag | null>(null);
  const [draft, setDraft] = useState<RegionRow[] | null>(null);
  const image = scene.current_image;
  const saved = regionRows(scene, cast);
  const rows = draft ?? saved;
  const isEditing = draft !== null;
  const isKnown = hasRegions(scene);
  const missing = missingSpeakers(rows);
  const isBusy = isLocked || isDetecting || isSaving;
  const warningTone = isLipSync ? "text-accent-strong" : "text-muted-strong";

  if (!image?.file_url) {
    return null;
  }

  function updateBox(index: number, box: Box | null) {
    setDraft((current) =>
      current ? current.map((row, at) => (at === index ? { ...row, box } : row)) : current,
    );
  }

  function startDrag(event: PointerEvent<HTMLElement>, index: number, mode: Drag["mode"]) {
    const box = rows[index]?.box;
    const overlay = overlayRef.current;
    if (!isEditing || !box || !overlay || event.button !== 0) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    const rect = overlay.getBoundingClientRect();
    dragRef.current = {
      index,
      mode,
      startX: event.clientX,
      startY: event.clientY,
      startBox: box,
      width: rect.width,
      height: rect.height,
    };
  }

  function drag(event: PointerEvent<HTMLElement>) {
    const current = dragRef.current;
    if (!current || current.width === 0 || current.height === 0) {
      return;
    }
    const dx = ((event.clientX - current.startX) / current.width) * REGION_SCALE;
    const dy = ((event.clientY - current.startY) / current.height) * REGION_SCALE;
    const move = current.mode === "move" ? moveBox : resizeBox;
    updateBox(current.index, move(current.startBox, dy, dx));
  }

  function endDrag() {
    dragRef.current = null;
  }

  function handleKey(event: KeyboardEvent<HTMLElement>, index: number) {
    const box = rows[index]?.box;
    const step: Record<string, [number, number]> = {
      ArrowUp: [-KEY_STEP, 0],
      ArrowDown: [KEY_STEP, 0],
      ArrowLeft: [0, -KEY_STEP],
      ArrowRight: [0, KEY_STEP],
    };
    const delta = step[event.key];
    if (!box || !delta) {
      return;
    }
    event.preventDefault();
    updateBox(index, (event.shiftKey ? resizeBox : moveBox)(box, delta[0], delta[1]));
  }

  function save() {
    if (!draft) {
      return;
    }
    onSave(regionEdits(draft)).then(
      () => setDraft(null),
      () => undefined,
    );
  }

  return (
    <section
      aria-label={text.heading}
      className="flex flex-col gap-2 rounded-control border border-border bg-surface-subtle p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-medium">{text.heading}</h4>
        <div className="flex flex-wrap gap-2">
          {isEditing ? (
            <>
              <Button size="sm" variant="ghost" onClick={() => setDraft(null)} disabled={isSaving}>
                {messages.common.cancel}
              </Button>
              <Button
                size="sm"
                variant="primary"
                onClick={save}
                isLoading={isSaving}
                disabled={isBusy || sameBoxes(draft, saved)}
              >
                {isSaving ? messages.common.saving : text.save}
              </Button>
            </>
          ) : (
            <>
              <Button
                size="sm"
                variant="ghost"
                onClick={onDetect}
                disabled={isBusy}
                title={text.detectHint}
              >
                {isKnown ? text.detectAgain : text.detect}
              </Button>
              <Button size="sm" onClick={() => setDraft(saved)} disabled={isBusy}>
                {text.edit}
              </Button>
            </>
          )}
        </div>
      </div>

      <MediaFrame hasMarks={false} className="rounded-control">
        <MediaImage
          fileUrl={image.file_url}
          alt={text.imageAlt(sceneNumber)}
          sizes={imageSizes}
          className={`block h-auto w-full ${isDetecting ? "opacity-60" : ""}`}
        />
        <div ref={overlayRef} className="absolute inset-0">
          {rows.map((row, index) =>
            row.box ? (
              <RegionBox
                key={row.characterId}
                row={row}
                box={row.box}
                isEditing={isEditing}
                label={text.boxLabel(row.name)}
                onMoveStart={(event) => startDrag(event, index, "move")}
                onResizeStart={(event) => startDrag(event, index, "resize")}
                onDrag={drag}
                onDragEnd={endDrag}
                onKeyDown={(event) => handleKey(event, index)}
              />
            ) : null,
          )}
        </div>
        {isDetecting && (
          <div
            role="status"
            className="absolute inset-x-0 bottom-0 flex items-center justify-center gap-2 bg-media/70 px-2 py-2 text-xs text-media-foreground"
          >
            <Spinner />
            <span>{text.detecting}</span>
          </div>
        )}
      </MediaFrame>

      <ul className="flex flex-col gap-1">
        {rows.map((row, index) => (
          <li key={row.characterId} className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
            <span className="font-medium">{row.name}</span>
            <span className="text-xs text-muted">{row.isSpeaking ? text.speaks : text.silent}</span>
            {row.box === null && isKnown && (
              <span className={`text-xs ${row.isSpeaking ? warningTone : "text-muted-strong"}`}>
                {text.notVisible}
              </span>
            )}
            {isEditing && (
              <Button
                size="sm"
                variant="ghost"
                className="ml-auto"
                disabled={isSaving}
                aria-label={row.box ? text.removeBoxLabel(row.name) : text.addBoxLabel(row.name)}
                onClick={() => updateBox(index, row.box ? null : defaultBox(index, rows.length))}
              >
                {row.box ? text.removeBox : text.addBox}
              </Button>
            )}
          </li>
        ))}
      </ul>

      {!isDetecting && !isKnown && !isEditing && (
        <p className="text-xs text-muted-strong">{text.notDetected}</p>
      )}
      {!isDetecting && (isKnown || isEditing) && missing.length > 0 && (
        <p className={`text-xs ${warningTone}`}>
          {text.missingSpeakers(missing.map((row) => row.name).join(", "))}
        </p>
      )}
      <p className="text-xs text-muted">
        {isEditing ? text.editHint : isLipSync ? text.hint : text.hintOtherSource}
      </p>
      {isEditing && hasFinishedClip && <p className="text-xs text-muted">{text.clipGoesBack}</p>}
    </section>
  );
}

function RegionBox({
  row,
  box,
  isEditing,
  label,
  onMoveStart,
  onResizeStart,
  onDrag,
  onDragEnd,
  onKeyDown,
}: {
  row: RegionRow;
  box: Box;
  isEditing: boolean;
  label: string;
  onMoveStart: (event: PointerEvent<HTMLElement>) => void;
  onResizeStart: (event: PointerEvent<HTMLElement>) => void;
  onDrag: (event: PointerEvent<HTMLElement>) => void;
  onDragEnd: () => void;
  onKeyDown: (event: KeyboardEvent<HTMLElement>) => void;
}) {
  const frame = "absolute rounded-sm border-2 border-media-foreground ring-1 ring-media/60";
  const name = (
    <span className="pointer-events-none absolute top-0 left-0 max-w-full truncate bg-media/75 px-2 py-0.5 text-xs text-media-foreground">
      {row.name}
    </span>
  );
  if (!isEditing) {
    return (
      <div aria-hidden="true" className={frame} style={boxPercent(box)}>
        {name}
      </div>
    );
  }
  return (
    <div
      role="button"
      tabIndex={0}
      aria-label={label}
      className={`${frame} cursor-move touch-none bg-media-foreground/10 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-focus`}
      style={boxPercent(box)}
      onPointerDown={onMoveStart}
      onPointerMove={onDrag}
      onPointerUp={onDragEnd}
      onPointerCancel={onDragEnd}
      onKeyDown={onKeyDown}
    >
      {name}
      <span
        aria-hidden="true"
        className="absolute right-0.5 bottom-0.5 size-4 cursor-nwse-resize touch-none rounded-pill border-2 border-media bg-media-foreground"
        onPointerDown={onResizeStart}
        onPointerMove={onDrag}
        onPointerUp={onDragEnd}
        onPointerCancel={onDragEnd}
      />
    </div>
  );
}
