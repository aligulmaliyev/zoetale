import type { Metadata } from "next";

import { OverviewPage } from "@/components/pages/overview-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).nav.overview };
}

export default function Overview() {
  return <OverviewPage />;
}
