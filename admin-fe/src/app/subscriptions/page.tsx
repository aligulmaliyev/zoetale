import type { Metadata } from "next";
import { Suspense } from "react";

import { SubscriptionsPage } from "@/components/pages/ops/subscriptions-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.subscriptions };
}

export default function Page() {
  return (
    <Suspense>
      <SubscriptionsPage />
    </Suspense>
  );
}
