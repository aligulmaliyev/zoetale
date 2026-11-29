import type { Metadata } from "next";

import { NotFoundState } from "@/components/not-found-state";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  const messages = await getServerMessages();
  return { title: messages.errorStates.kinds.not_found.title };
}

/** M41: an unknown address, or something that is not this person's. */
export default function NotFound() {
  return <NotFoundState />;
}
