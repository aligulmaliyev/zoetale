import { cookies } from "next/headers";

import { DENSITY_COOKIE, toDensity, type Density } from "@/lib/density";

/** The density of this request, for the root layout (client components use `useDensity`). */
export async function getServerDensity(): Promise<Density> {
  const cookieStore = await cookies();
  return toDensity(cookieStore.get(DENSITY_COOKIE)?.value);
}
