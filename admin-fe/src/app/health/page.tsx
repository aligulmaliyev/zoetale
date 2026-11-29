import type { Metadata } from "next";

import { HealthPage } from "@/components/pages/ops/health-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.health };
}

export default function Page() {
  return <HealthPage />;
}
