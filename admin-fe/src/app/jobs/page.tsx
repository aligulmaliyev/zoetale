import type { Metadata } from "next";
import { Suspense } from "react";

import { JobsPage } from "@/components/pages/jobs-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).nav.jobs };
}

export default function Jobs() {
  return (
    <Suspense>
      <JobsPage />
    </Suspense>
  );
}
