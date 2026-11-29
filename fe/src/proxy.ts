import { NextResponse, type NextRequest } from "next/server";

import { LOCALE_COOKIE, LOCALE_COOKIE_MAX_AGE_SECONDS, LOCALES, type Locale } from "@/i18n/locales";

/**
 * M44: a language by URL, for hreflang (`/?lang=az`). The interface language is the `locale`
 * cookie; a `lang` query sets it on this request (so this very render is in that language)
 * and on the response (so the visitor stays in it). Runs only when the URL has `lang`.
 */
export function proxy(request: NextRequest) {
  const lang = request.nextUrl.searchParams.get("lang");
  if (!LOCALES.includes(lang as Locale)) {
    return NextResponse.next();
  }
  request.cookies.set(LOCALE_COOKIE, lang as Locale);
  const headers = new Headers(request.headers);
  headers.set("cookie", request.cookies.toString());
  const response = NextResponse.next({ request: { headers } });
  response.cookies.set({
    name: LOCALE_COOKIE,
    value: lang as Locale,
    path: "/",
    maxAge: LOCALE_COOKIE_MAX_AGE_SECONDS,
    sameSite: "lax",
  });
  return response;
}

export const config = {
  matcher: [
    {
      source: "/((?!api|_next|brand|landing|favicon.ico).*)",
      has: [{ type: "query", key: "lang" }],
    },
  ],
};
