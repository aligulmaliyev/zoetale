"use client";

import { useId, useState, type PointerEvent } from "react";

import { Button } from "@/components/ui/button";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useMessages } from "@/i18n/locale-provider";
import { chartScale } from "@/lib/costs";

const PLOT_HEIGHT = 100;
const BAR_SHARE = 0.72;

export interface BarPoint {
  key: string;
  label: string;
  value: number;
}

/**
 * M43: one series of values as bars in reel (no legend: the section's title names it), a
 * recessive grid with round ticks, a tooltip for the bar under the pointer, and the same
 * numbers as a table. The cost chart's anatomy, for any count or amount.
 */
export function BarChart({
  points,
  title,
  labelHeading,
  valueHeading,
  formatValue = (value) => String(value),
  emptyText,
}: {
  points: BarPoint[];
  title: string;
  labelHeading: string;
  valueHeading: string;
  formatValue?: (value: number) => string;
  emptyText: string;
}) {
  const messages = useMessages();
  const [isTable, setIsTable] = useState(false);
  const [hovered, setHovered] = useState<number | null>(null);
  const descriptionId = useId();

  if (points.length === 0 || points.every((point) => point.value === 0)) {
    return <p className="px-4 py-6 text-sm text-muted">{emptyText}</p>;
  }

  const scale = chartScale(Math.max(...points.map((point) => point.value)));
  const width = points.length;
  const barWidth = BAR_SHARE;
  const active = hovered === null ? null : points[hovered];
  const labelEvery = Math.max(1, Math.ceil(points.length / 6));

  function handlePointer(event: PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const index = Math.floor(((event.clientX - box.left) / box.width) * points.length);
    setHovered(Math.min(points.length - 1, Math.max(0, index)));
  }

  return (
    <div className="flex flex-col gap-3 p-4">
      <div className="flex justify-end">
        <Button size="sm" variant="ghost" onClick={() => setIsTable((value) => !value)}>
          {isTable ? messages.costs.showChart : messages.costs.showTable}
        </Button>
      </div>
      {isTable ? (
        <div className="max-h-80 overflow-y-auto rounded-control border border-divider">
          <Table label={title} minWidth="min-w-[16rem]">
            <TableHead>
              <Th>{labelHeading}</Th>
              <Th className="text-right">{valueHeading}</Th>
            </TableHead>
            <tbody>
              {[...points].reverse().map((point) => (
                <Tr key={point.key}>
                  <Td className="timecode">{point.label}</Td>
                  <Td className="timecode text-right">{formatValue(point.value)}</Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        </div>
      ) : (
        <div className="flex gap-2">
          <div
            aria-hidden="true"
            className="timecode relative h-40 w-12 shrink-0 text-right text-2xs text-muted"
          >
            {scale.ticks.map((tick) => (
              <span
                key={tick}
                className="absolute right-0 -translate-y-1/2"
                style={{ top: `${(1 - tick / scale.max) * 100}%` }}
              >
                {formatValue(tick)}
              </span>
            ))}
          </div>
          <div className="min-w-0 flex-1">
            <div
              className="relative h-40 touch-none"
              onPointerMove={handlePointer}
              onPointerDown={handlePointer}
              onPointerLeave={() => setHovered(null)}
            >
              <svg
                role="img"
                aria-label={title}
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
                {points.map((point, index) => {
                  const height = (point.value / scale.max) * PLOT_HEIGHT;
                  if (height <= 0) return null;
                  return (
                    <rect
                      key={point.key}
                      x={index + (1 - barWidth) / 2}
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
                  style={{ left: `${((hovered + 0.5) / points.length) * 100}%` }}
                >
                  {messages.chart.tooltip(active.label, formatValue(active.value))}
                </div>
              )}
            </div>
            <div aria-hidden="true" className="timecode relative mt-1 h-4 text-2xs text-muted">
              {points.map((point, index) =>
                index % labelEvery === 0 ? (
                  <span
                    key={point.key}
                    className="absolute -translate-x-1/2 whitespace-nowrap"
                    style={{ left: `${((index + 0.5) / points.length) * 100}%` }}
                  >
                    {point.label}
                  </span>
                ) : null,
              )}
            </div>
            <p id={descriptionId} className="sr-only">
              {points.map((point) => `${point.label}: ${formatValue(point.value)}`).join("; ")}
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
