import type { Metadata } from "next";

import { RevenuePage } from "@/components/pages/ops/revenue-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.revenue };
}

export default function Page() {
  return <RevenuePage />;
}
