/**
 * Storage sizes for the admin panel. A "GB" is 1024³ bytes, as the server counts its default
 * quota (10 GB = 10 × 1024³); units stay "MB" / "GB" in every interface language.
 */
export const BYTES_PER_GB = 1024 ** 3;

const UNITS = ["B", "KB", "MB", "GB", "TB"] as const;

/** Whole bytes from a size in GB. */
export function gbToBytes(gb: number): number {
  return Math.round(gb * BYTES_PER_GB);
}

/** A size in GB, to at most two decimals ("10", "2.5", "0.01"), for a form field. */
export function bytesToGb(bytes: number): number {
  return Math.round((bytes / BYTES_PER_GB) * 100) / 100;
}

/** A typed size in GB ("2.5", "2,5", " 10 ") as a number; null when it is not a size of 0 or
 * more. */
export function parseGb(text: string): number | null {
  const normalized = text.trim().replace(",", ".");
  if (!/^\d+(\.\d+)?$/.test(normalized)) return null;
  return Number(normalized);
}

/** A whole number from `min` to `max` ("4"), or null. */
export function parseLimit(text: string, min: number, max: number): number | null {
  const normalized = text.trim();
  if (!/^\d+$/.test(normalized)) return null;
  const value = Number(normalized);
  return value >= min && value <= max ? value : null;
}

/** "0 B", "512 KB", "1.5 GB": a size in the largest unit that keeps it at 1 or more. */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) {
    return "—";
  }
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < UNITS.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const digits = unit === 0 || value >= 100 ? 0 : value >= 10 ? 1 : 2;
  const text = value
    .toFixed(digits)
    .replace(/\.0+$/, "")
    .replace(/(\.\d*?)0+$/, "$1");
  return `${text} ${UNITS[unit]}`;
}

/**
 * How full the quota is, in whole percent (it may pass 100); null when nothing was counted.
 * A quota of 0 is full as soon as anything is stored.
 */
export function storagePercent(usedBytes: number | null, quotaBytes: number): number | null {
  if (usedBytes === null) return null;
  if (quotaBytes <= 0) return usedBytes > 0 ? 100 : 0;
  return Math.round((usedBytes / quotaBytes) * 100);
}
