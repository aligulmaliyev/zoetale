import type { Metadata } from "next";
import { Suspense } from "react";

import { UnsubscribePage } from "@/components/unsubscribe-page";
import { getServerMessages } from "@/i18n/server";

/** M50: an email's unsubscribe link; never indexed (each link is one person's). */
export async function generateMetadata(): Promise<Metadata> {
  const messages = await getServerMessages();
  return { title: messages.unsubscribe.title, robots: { index: false, follow: false } };
}

export default function Unsubscribe() {
  return (
    <Suspense>
      <UnsubscribePage />
    </Suspense>
  );
}
