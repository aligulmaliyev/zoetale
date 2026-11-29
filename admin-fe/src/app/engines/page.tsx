import type { Metadata } from "next";

import { EnginesPage } from "@/components/pages/ops/engines-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.engines };
}

export default function Page() {
  return <EnginesPage />;
}
