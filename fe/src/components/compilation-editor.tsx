"use client";

import { useState, type FormEvent } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useMessages } from "@/i18n/locale-provider";
import { moveItem, type NumberedEpisode } from "@/lib/export";

export interface CompilationValues {
  title: string;
  project_ids: string[];
  has_title_cards: boolean;
  title_card_seconds: number;
}

interface CompilationEditorProps {
  /** Every episode of the series, numbered. */
  episodes: NumberedEpisode[];
  initial: CompilationValues;
  submitLabel: string;
  isSubmitting: boolean;
  onSubmit: (values: CompilationValues) => void;
  onCancel?: () => void;
}

const MIN_CARD_SECONDS = 1;
const MAX_CARD_SECONDS = 10;

/**
 * Title, episodes in order (drag, or the arrow buttons from the keyboard), and title cards.
 * Only completed episodes can be added; one already in the compilation that was reopened
 * stays, marked "Not completed".
 */
export function CompilationEditor({
  episodes,
  initial,
  submitLabel,
  isSubmitting,
  onSubmit,
  onCancel,
}: CompilationEditorProps) {
  const messages = useMessages();
  const [title, setTitle] = useState(initial.title);
  const [projectIds, setProjectIds] = useState(initial.project_ids);
  const [hasTitleCards, setHasTitleCards] = useState(initial.has_title_cards);
  const [cardSeconds, setCardSeconds] = useState(initial.title_card_seconds);
  const [draggedIndex, setDraggedIndex] = useState<number | null>(null);

  const byId = new Map(episodes.map((item) => [item.episode.id, item]));
  const selected = projectIds.flatMap((id) => {
    const item = byId.get(id);
    return item ? [item] : [];
  });
  const addable = episodes.filter(
    ({ episode }) => episode.stage === "completed" && !projectIds.includes(episode.id),
  );
  const isValid =
    title.trim().length > 0 &&
    selected.length > 0 &&
    cardSeconds >= MIN_CARD_SECONDS &&
    cardSeconds <= MAX_CARD_SECONDS;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!isValid) {
      return;
    }
    onSubmit({
      title: title.trim(),
      project_ids: selected.map(({ episode }) => episode.id),
      has_title_cards: hasTitleCards,
      title_card_seconds: cardSeconds,
    });
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <Field label={messages.export.titleLabel}>
        {(props) => (
          <input
            {...props}
            value={title}
            maxLength={200}
            required
            placeholder={messages.export.titlePlaceholder}
            onChange={(event) => setTitle(event.target.value)}
            className={INPUT_CLASSES}
          />
        )}
      </Field>

      <fieldset className="flex flex-col gap-2">
        <legend className="text-sm font-medium">{messages.export.episodesLabel}</legend>
        <p className="text-xs text-muted">{messages.export.episodesHint}</p>
        {selected.length > 0 && (
          <ol aria-label={messages.export.orderLabel} className="flex flex-col gap-2">
            {selected.map(({ number, episode }, index) => (
              <li
                key={episode.id}
                draggable
                onDragStart={() => setDraggedIndex(index)}
                onDragOver={(event) => event.preventDefault()}
                onDrop={(event) => {
                  event.preventDefault();
                  if (draggedIndex !== null) {
                    setProjectIds((ids) => moveItem(ids, draggedIndex, index));
                  }
                  setDraggedIndex(null);
                }}
                onDragEnd={() => setDraggedIndex(null)}
                className={`flex cursor-grab items-center gap-2 rounded-control border border-border bg-surface px-3 py-2 ${
                  draggedIndex === index ? "border-focus opacity-60" : "border-border"
                }`}
              >
                <span aria-hidden="true" className="text-muted select-none">
                  ⋮⋮
                </span>
                <span className="w-6 text-sm font-semibold text-muted tabular-nums">
                  {index + 1}.
                </span>
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate text-sm font-medium">{episode.title}</span>
                  <span className="text-xs text-muted">
                    {messages.export.episodeNumber(number)}
                  </span>
                </span>
                {episode.stage !== "completed" && (
                  <Badge tone="warning">{messages.export.notCompleted}</Badge>
                )}
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={messages.export.moveUp(episode.title)}
                  disabled={index === 0}
                  onClick={() => setProjectIds((ids) => moveItem(ids, index, index - 1))}
                >
                  ↑
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={messages.export.moveDown(episode.title)}
                  disabled={index === selected.length - 1}
                  onClick={() => setProjectIds((ids) => moveItem(ids, index, index + 1))}
                >
                  ↓
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={messages.export.remove(episode.title)}
                  onClick={() => setProjectIds((ids) => ids.filter((id) => id !== episode.id))}
                >
                  ✕
                </Button>
              </li>
            ))}
          </ol>
        )}
        {addable.length > 0 ? (
          <ul aria-label={messages.export.addLabel} className="flex flex-col gap-2">
            {addable.map(({ number, episode }) => (
              <li key={episode.id}>
                <label className="flex cursor-pointer items-center gap-3 rounded-control border border-border border-dashed px-3 py-2 hover:bg-surface-subtle has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-focus">
                  <input
                    type="checkbox"
                    checked={false}
                    onChange={() => setProjectIds((ids) => [...ids, episode.id])}
                    className="size-4 shrink-0 accent-accent"
                  />
                  <span className="min-w-0 flex-1 truncate text-sm">
                    {messages.export.episodeNumber(number)} · {episode.title}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        ) : (
          selected.length === 0 && (
            <p className="text-sm text-muted-strong">{messages.export.noCompletedEpisodes}</p>
          )
        )}
      </fieldset>

      <div className="flex flex-col gap-2">
        <label className="flex items-center gap-2 text-sm font-medium">
          <input
            type="checkbox"
            checked={hasTitleCards}
            onChange={(event) => setHasTitleCards(event.target.checked)}
            className="size-4 accent-accent"
          />
          {messages.export.titleCards}
        </label>
        <p className="text-xs text-muted">{messages.export.titleCardsHint}</p>
        {hasTitleCards && (
          <div className="max-w-40">
            <Field label={messages.export.titleCardSeconds}>
              {(props) => (
                <input
                  {...props}
                  type="number"
                  min={MIN_CARD_SECONDS}
                  max={MAX_CARD_SECONDS}
                  value={cardSeconds}
                  onChange={(event) => setCardSeconds(Number(event.target.value))}
                  className={INPUT_CLASSES}
                />
              )}
            </Field>
          </div>
        )}
      </div>
      <p className="text-xs text-muted">{messages.export.audioNote}</p>

      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" isLoading={isSubmitting} disabled={!isValid}>
          {submitLabel}
        </Button>
        {onCancel && (
          <Button onClick={onCancel} disabled={isSubmitting}>
            {messages.common.cancel}
          </Button>
        )}
      </div>
    </form>
  );
}
