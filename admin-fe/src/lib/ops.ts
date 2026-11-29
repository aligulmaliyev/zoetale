/** M43: pure helpers of the business and product-control pages. */

/** Words or emails typed with commas or line breaks: trimmed, empty ones dropped, each once
 * (in the order first typed). */
export function parseList(text: string): string[] {
  const seen = new Set<string>();
  for (const part of text.split(/[\n,]/)) {
    const value = part.trim();
    if (value !== "") seen.add(value);
  }
  return [...seen];
}

/** A typed value as JSON: empty → null, true / false, a number, otherwise the text. */
export function parseValue(text: string): unknown {
  const value = text.trim();
  if (value === "") return null;
  if (value === "true") return true;
  if (value === "false") return false;
  if (/^-?\d+(\.\d+)?$/.test(value)) return Number(value);
  return value;
}

/** A value as the form shows it: empty for null. */
export function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "";
  return String(value);
}

/** `key=value` lines as an object; null when a line has no `=` or no key. */
export function parseKeyValueLines(text: string): Record<string, unknown> | null {
  const result: Record<string, unknown> = {};
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (line === "") continue;
    const separator = line.indexOf("=");
    if (separator <= 0) return null;
    const key = line.slice(0, separator).trim();
    if (key === "") return null;
    result[key] = parseValue(line.slice(separator + 1));
  }
  return result;
}

export function formatKeyValueLines(values: Record<string, unknown>): string {
  return Object.entries(values)
    .map(([key, value]) => `${key}=${formatValue(value)}`)
    .join("\n");
}

/** `name=on, other=off` as `{name: true, other: false}`; null when a part is not like that. */
export function parseToggles(text: string): Record<string, boolean> | null {
  const result: Record<string, boolean> = {};
  for (const part of parseList(text)) {
    const match = /^(.+?)\s*=\s*(on|off)$/i.exec(part);
    if (!match) return null;
    result[match[1]!.trim()] = match[2]!.toLowerCase() === "on";
  }
  return result;
}

export function formatToggles(values: Record<string, boolean>): string {
  return Object.entries(values)
    .map(([name, isOn]) => `${name}=${isOn ? "on" : "off"}`)
    .join(", ");
}

/** A share (0–1) as a percentage with one decimal: "12.5%". */
export function formatPercent(share: number): string {
  return `${(Math.round(share * 1000) / 10).toFixed(1)}%`;
}

/** A `datetime-local` input's value as an ISO time in UTC; null for an empty one. */
export function localToIso(value: string): string | null {
  if (value.trim() === "") return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/** An ISO time as a `datetime-local` value in the viewer's time zone; "" for null. */
export function isoToLocal(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  const pad = (number: number) => String(number).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

/** The invite link a new user opens on the studio. */
export function inviteLink(appUrl: string, code: string): string {
  return `${appUrl.replace(/\/$/, "")}/sign-in?invite=${encodeURIComponent(code)}`;
}
