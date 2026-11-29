import type { Metadata } from "next";

import { CreditsPage } from "@/components/pages/ops/credits-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.credits };
}

export default function Page() {
  return <CreditsPage />;
}
