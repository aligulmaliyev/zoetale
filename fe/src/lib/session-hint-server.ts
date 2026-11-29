import { cookies } from "next/headers";

/** The session cookie's names (`app/api/cookies.py`): development, and production. */
const SESSION_COOKIES = ["session", "__Host-session"];

/** M46: whether the browser sent a session cookie (not whether it is still valid). */
export async function hasSessionCookie(): Promise<boolean> {
  const cookieStore = await cookies();
  return SESSION_COOKIES.some((name) => cookieStore.has(name));
}
