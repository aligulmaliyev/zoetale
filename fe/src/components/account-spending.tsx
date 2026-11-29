"use client";

import { Price, useCreditText } from "@/components/credits";
import { FOCUS_RING } from "@/components/ui/button";
import { formatMonth, formatMonthYear } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type {
  AccountSpendingRead,
  CostKind,
  MonthSpendingRead,
  RegenerationCountList,
} from "@/lib/api-client";

/** Columns' plotting height in px (the month labels sit under it). */
const CHART_HEIGHT_PX = 56;

/**
 * What the user spent: this month's total, what it went on (one bar per kind, largest
 * first, one hue), and the last months as columns, this month in the accent and the
 * earlier ones in the de-emphasis grey. Every value is also in a table for screen readers;
 * a column shows its month and amount on hover and keyboard focus.
 */
export function SpendingPanel({ spending }: { spending: AccountSpendingRead | undefined }) {
  const messages = useMessages();
  const text = messages.accountSpend;
  const current = spending?.months.at(-1);
  return (
    <div className="flex flex-col gap-3">
      <div>
        <p className="text-xs text-muted">{text.thisMonth}</p>
        <p className="timecode text-2xl font-medium">
          {spending ? <Price usd={spending.current_month_usd} size="lg" /> : "…"}
        </p>
      </div>
      {current && <KindBars month={current} />}
      {spending && spending.months.length > 1 && <MonthColumns months={spending.months} />}
      <p className="text-2xs text-muted">{text.note}</p>
      {spending && spending.unknown_price_kinds.length > 0 && (
        <p className="text-2xs text-faint">{messages.shell.spentUnknown}</p>
      )}
    </div>
  );
}

/** M33: how often the user regenerated with each reason (all time), most frequent first. */
export function RegenerationCounts({ counts }: { counts: RegenerationCountList | undefined }) {
  const text = useMessages().regenerateReason;
  if (!counts) {
    return null;
  }
  return (
    <section
      aria-label={text.countsTitle}
      className="flex flex-col gap-2 border-t border-divider pt-3"
    >
      <p className="text-2xs text-muted">{text.countsTitle}</p>
      {counts.reasons.length === 0 ? (
        <p className="text-xs text-muted">{text.countsEmpty}</p>
      ) : (
        <ul className="flex flex-col gap-1">
          {counts.reasons.map((item) => (
            <li key={item.code} className="flex items-center justify-between gap-2 text-xs">
              <span className="text-muted-strong">{text.codes[item.code]}</span>
              <span className="timecode">{item.count}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Ranked horizontal bars: what this month's money went on. */
function KindBars({ month }: { month: MonthSpendingRead }) {
  const messages = useMessages();
  const kinds = month.by_kind
    .filter((item) => item.spent_usd > 0)
    .sort((a, b) => b.spent_usd - a.spent_usd);
  if (kinds.length === 0) {
    return <p className="text-xs text-muted">{messages.accountSpend.nothingThisMonth}</p>;
  }
  const largest = kinds[0].spent_usd;
  return (
    <section aria-label={messages.accountSpend.byKind} className="flex flex-col gap-2">
      <p className="text-2xs text-muted">{messages.accountSpend.byKind}</p>
      <ul className="flex flex-col gap-2">
        {kinds.map((item) => (
          <li
            key={item.kind}
            className="grid grid-cols-[minmax(0,7rem)_minmax(0,1fr)_auto] items-center gap-2 text-xs"
          >
            <span className="truncate text-muted-strong">{kindLabel(item.kind, messages)}</span>
            <span aria-hidden="true" className="flex h-1.5 items-center">
              <span
                className="block h-full rounded-r-[4px] bg-primary"
                style={{ width: `${Math.max(2, (item.spent_usd / largest) * 100)}%` }}
              />
            </span>
            <Price usd={item.spent_usd} size="sm" className="justify-end" />
          </li>
        ))}
      </ul>
    </section>
  );
}

function kindLabel(kind: CostKind, messages: ReturnType<typeof useMessages>): string {
  return messages.spending.kinds[kind];
}

/** The last months as columns on one baseline; the hovered or focused one shows its value. */
function MonthColumns({ months }: { months: MonthSpendingRead[] }) {
  const messages = useMessages();
  const { locale } = useLocale();
  const text = messages.accountSpend;
  const creditText = useCreditText();
  const largest = Math.max(...months.map((month) => month.spent_usd));
  const lastIndex = months.length - 1;
  return (
    <section aria-label={text.lastMonths(months.length)} className="flex flex-col gap-2">
      <p className="text-2xs text-muted">{text.lastMonths(months.length)}</p>
      <ol className="flex gap-1 border-b border-divider" style={{ height: CHART_HEIGHT_PX }}>
        {months.map((month, index) => {
          const isCurrent = index === lastIndex;
          const heightPx =
            largest > 0 && month.spent_usd > 0
              ? Math.max(2, Math.round((month.spent_usd / largest) * (CHART_HEIGHT_PX - 16)))
              : 0;
          const amount = creditText(month.spent_usd);
          return (
            <li key={month.month} className="group relative flex flex-1">
              <button
                type="button"
                aria-label={text.monthValue(formatMonthYear(month.month, locale), amount)}
                className={`flex size-full items-end justify-center rounded-control ${FOCUS_RING}`}
              >
                <span
                  className={`block w-full max-w-6 rounded-t-[4px] transition-[filter] group-hover:brightness-125 group-focus-within:brightness-125 ${isCurrent ? "bg-primary" : "bg-faint"}`}
                  style={{ height: heightPx }}
                />
              </button>
              <span
                aria-hidden="true"
                className="timecode pointer-events-none absolute bottom-full left-1/2 z-10 mb-1 hidden -translate-x-1/2 rounded-control border border-border-strong bg-surface-raised px-2 py-0.5 text-2xs whitespace-nowrap shadow-mid group-focus-within:block group-hover:block"
              >
                <b className="font-medium text-foreground">
                  <Price usd={month.spent_usd} size="sm" />
                </b>{" "}
                <span className="text-muted">{formatMonth(month.month, locale)}</span>
              </span>
            </li>
          );
        })}
      </ol>
      <ol aria-hidden="true" className="flex gap-1">
        {months.map((month, index) => (
          <li
            key={month.month}
            className={`flex-1 text-center text-2xs ${index === lastIndex ? "text-foreground" : "text-faint"}`}
          >
            {formatMonth(month.month, locale)}
          </li>
        ))}
      </ol>
      <table className="sr-only">
        <caption>{text.tableCaption}</caption>
        <thead>
          <tr>
            <th scope="col">{text.month}</th>
            <th scope="col">{text.spent}</th>
          </tr>
        </thead>
        <tbody>
          {months.map((month) => (
            <tr key={month.month}>
              <th scope="row">{formatMonthYear(month.month, locale)}</th>
              <td>{creditText(month.spent_usd)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
