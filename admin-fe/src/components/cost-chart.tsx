"use client";

import { useId, useState, type PointerEvent } from "react";

import { Button } from "@/components/ui/button";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { formatDay } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { DailyCost } from "@/lib/api-client";
import { chartScale, fillDays } from "@/lib/costs";
import { formatUsd } from "@/lib/money";

/** The plot's height in viewBox units; widths are one unit per day slot. */
const PLOT_HEIGHT = 100;
/** A bar fills this share of its day slot; the rest is the gap between bars. */
const BAR_SHARE = 0.72;

/**
 * Spend per day as bars (one series in reel, so no legend): a recessive grid with round
 * dollar ticks, a tooltip for the bar under the pointer, and the same numbers as a table.
 */
export function CostChart({ daily }: { daily: DailyCost[] }) {
  const messages = useMessages();
  const text = messages.costs;
  const { locale } = useLocale();
  const [isTable, setIsTable] = useState(false);
  const [hovered, setHovered] = useState<number | null>(null);
  const descriptionId = useId();
  const days = fillDays(daily);

  if (days.length === 0) {
    return <p className="px-4 py-6 text-sm text-muted">{text.noDays}</p>;
  }

  const scale = chartScale(Math.max(...days.map((day) => day.costUsd)));
  const slot = 1;
  const width = days.length * slot;
  const barWidth = slot * BAR_SHARE;
  const active = hovered === null ? null : days[hovered];
  const labelEvery = Math.max(1, Math.ceil(days.length / 6));

  function handlePointer(event: PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const index = Math.floor(((event.clientX - box.left) / box.width) * days.length);
    setHovered(Math.min(days.length - 1, Math.max(0, index)));
  }

  return (
    <div className="flex flex-col gap-3 p-4">
      <div className="flex justify-end">
        <Button size="sm" variant="ghost" onClick={() => setIsTable((value) => !value)}>
          {isTable ? text.showChart : text.showTable}
        </Button>
      </div>
      {isTable ? (
        <div className="max-h-80 overflow-y-auto rounded-control border border-divider">
          <Table label={text.chartTitle} minWidth="min-w-[16rem]">
            <TableHead>
              <Th>{text.day}</Th>
              <Th className="text-right">{text.amount}</Th>
            </TableHead>
            <tbody>
              {[...days].reverse().map((day) => (
                <Tr key={day.day}>
                  <Td className="timecode">{day.day}</Td>
                  <Td className="timecode text-right">{formatUsd(day.costUsd)}</Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        </div>
      ) : (
        <div className="flex gap-2">
          {/* The value axis: round amounts at the gridlines, top to bottom. */}
          <div
            aria-hidden="true"
            className="timecode relative h-48 w-14 shrink-0 text-right text-2xs text-muted"
          >
            {scale.ticks.map((tick) => (
              <span
                key={tick}
                className="absolute right-0 -translate-y-1/2"
                style={{ top: `${(1 - tick / scale.max) * 100}%` }}
              >
                {formatUsd(tick)}
              </span>
            ))}
          </div>
          <div className="min-w-0 flex-1">
            <div
              className="relative h-48 touch-none"
              onPointerMove={handlePointer}
              onPointerDown={handlePointer}
              onPointerLeave={() => setHovered(null)}
            >
              <svg
                role="img"
                aria-label={text.chartLabel}
                aria-describedby={descriptionId}
                viewBox={`0 0 ${width} ${PLOT_HEIGHT}`}
                preserveAspectRatio="none"
                className="block h-full w-full overflow-visible"
              >
                {scale.ticks.map((tick) => {
                  const y = PLOT_HEIGHT - (tick / scale.max) * PLOT_HEIGHT;
                  return (
                    <line
                      key={tick}
                      x1={0}
                      x2={width}
                      y1={y}
                      y2={y}
                      vectorEffect="non-scaling-stroke"
                      className={tick === 0 ? "stroke-border-strong" : "stroke-divider"}
                      strokeWidth={1}
                    />
                  );
                })}
                {days.map((day, index) => {
                  const height = (day.costUsd / scale.max) * PLOT_HEIGHT;
                  if (height <= 0) return null;
                  const x = index * slot + (slot - barWidth) / 2;
                  return (
                    <rect
                      key={day.day}
                      x={x}
                      y={PLOT_HEIGHT - height}
                      width={barWidth}
                      height={height}
                      className={
                        hovered === null || hovered === index ? "fill-info" : "fill-info/45"
                      }
                    />
                  );
                })}
              </svg>
              {active && hovered !== null && (
                <div
                  role="status"
                  className="pointer-events-none absolute top-0 z-10 -translate-x-1/2 rounded-control border border-border-strong bg-surface-raised px-2 py-1 text-xs whitespace-nowrap shadow-mid"
                  style={{
                    left: `${Math.min(88, Math.max(12, ((hovered + 0.5) / days.length) * 100))}%`,
                  }}
                >
                  <span className="text-muted-strong">{formatDay(active.day, locale)}</span>{" "}
                  <span className="timecode font-semibold text-foreground">
                    {formatUsd(active.costUsd)}
                  </span>
                </div>
              )}
            </div>
            {/* The day axis: a few dates, evenly spread. */}
            <div aria-hidden="true" className="relative mt-1 h-4 text-2xs text-muted">
              {days.map((day, index) =>
                index % labelEvery === 0 ? (
                  <span
                    key={day.day}
                    className="absolute -translate-x-1/2 whitespace-nowrap"
                    style={{ left: `${((index + 0.5) / days.length) * 100}%` }}
                  >
                    {formatDay(day.day, locale)}
                  </span>
                ) : null,
              )}
            </div>
          </div>
        </div>
      )}
      <p id={descriptionId} className="sr-only">
        {messages.chart.tooltip(
          `${formatDay(days[0].day, locale)} – ${formatDay(days[days.length - 1].day, locale)}`,
          formatUsd(days.reduce((total, day) => total + day.costUsd, 0)),
        )}
      </p>
    </div>
  );
}
