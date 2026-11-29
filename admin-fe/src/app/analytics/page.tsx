import type { Metadata } from "next";

import { AnalyticsPage } from "@/components/pages/ops/analytics-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.analytics };
}

export default function Page() {
  return <AnalyticsPage />;
}
