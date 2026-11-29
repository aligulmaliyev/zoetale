import type { Metadata } from "next";
import { Suspense } from "react";

import { EmailsPage } from "@/components/pages/ops/emails-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.emails };
}

export default function Page() {
  return (
    <Suspense>
      <EmailsPage />
    </Suspense>
  );
}
