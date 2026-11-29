import { cookies } from "next/headers";

import { LOCALE_COOKIE, toLocale, type Locale } from "@/i18n/locales";
import { getMessages, type Messages } from "@/i18n/messages";

/** The language of this request, for server components (client components use `useLocale`). */
export async function getServerLocale(): Promise<Locale> {
  const cookieStore = await cookies();
  return toLocale(cookieStore.get(LOCALE_COOKIE)?.value);
}

export async function getServerMessages(): Promise<Messages> {
  return getMessages(await getServerLocale());
}
