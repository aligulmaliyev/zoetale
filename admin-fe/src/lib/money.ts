/**
 * Dollars as the ledger reports them (decimal strings): two decimals, or up to four for a
 * fraction of a cent, so a $0.0004 text call never reads as $0.00. Money stays `$1.20` in
 * every interface language.
 */
export function formatUsd(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  const amount = Number(value);
  if (!Number.isFinite(amount)) {
    return "—";
  }
  const sign = amount < 0 ? "-" : "";
  const absolute = Math.abs(amount);
  if (absolute > 0 && absolute < 0.01) {
    const text = absolute.toFixed(4).replace(/0+$/, "");
    return `${sign}$${text}`;
  }
  return `${sign}$${absolute.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

/** The sum of decimal strings, for totals the API does not give. */
export function sumUsd(values: readonly (string | null)[]): number {
  return values.reduce((total, value) => total + (value === null ? 0 : Number(value) || 0), 0);
}
