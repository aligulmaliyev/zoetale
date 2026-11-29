import { cookies } from "next/headers";

import { THEME_COOKIE, toTheme, type Theme } from "@/lib/theme";

/** The colour theme of this request, for the root layout (client components use `useTheme`). */
export async function getServerTheme(): Promise<Theme> {
  const cookieStore = await cookies();
  return toTheme(cookieStore.get(THEME_COOKIE)?.value);
}
