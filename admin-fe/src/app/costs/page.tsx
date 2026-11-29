import type { Metadata } from "next";
import { Suspense } from "react";

import { CostsPage } from "@/components/pages/costs-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).nav.costs };
}

export default function Costs() {
  return (
    <Suspense>
      <CostsPage />
    </Suspense>
  );
}
