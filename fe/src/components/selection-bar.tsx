"use client";

import { Button, FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";
import { MAX_DELETION_ITEMS } from "@/lib/deletion";

/** "Select all", how many are chosen, and "Delete selected" above a list of cards. */
export function SelectionBar({
  selectedCount,
  totalCount,
  onToggleAll,
  onClear,
  onDelete,
}: {
  selectedCount: number;
  totalCount: number;
  onToggleAll: () => void;
  onClear: () => void;
  onDelete: () => void;
}) {
  const text = useMessages().deletion;
  const isAll = totalCount > 0 && selectedCount === totalCount;
  const isTooMany = selectedCount > MAX_DELETION_ITEMS;
  return (
    <div className="flex min-h-control flex-wrap items-center justify-between gap-3">
      <label className="inline-flex items-center gap-2 text-sm text-muted-strong">
        <input
          type="checkbox"
          checked={isAll}
          ref={(input) => {
            if (input) {
              input.indeterminate = selectedCount > 0 && !isAll;
            }
          }}
          onChange={onToggleAll}
          className={`size-4 accent-primary ${FOCUS_RING}`}
        />
        {text.selectAll}
      </label>
      {selectedCount > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="timecode text-xs text-muted">{text.selected(selectedCount)}</span>
          {isTooMany && (
            <span className="text-xs text-accent-foreground">
              {text.tooMany(MAX_DELETION_ITEMS)}
            </span>
          )}
          <Button size="sm" variant="ghost" onClick={onClear}>
            {text.clearSelection}
          </Button>
          <Button size="sm" variant="danger" disabled={isTooMany} onClick={onDelete}>
            <Icon name="close" className="size-3.5" />
            {text.deleteSelected}
          </Button>
        </div>
      )}
    </div>
  );
}

/** A card's own checkbox, above the card's stretched link. */
export function CardCheckbox({
  label,
  isChecked,
  onToggle,
}: {
  label: string;
  isChecked: boolean;
  onToggle: () => void;
}) {
  return (
    <label className="absolute top-2.5 left-3 z-10 flex size-7 cursor-pointer items-center justify-center rounded-control bg-media/70">
      <input
        type="checkbox"
        aria-label={label}
        checked={isChecked}
        onChange={onToggle}
        className={`size-4 cursor-pointer accent-primary ${FOCUS_RING}`}
      />
    </label>
  );
}
