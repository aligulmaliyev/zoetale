import type { Metadata } from "next";

import { ProvidersPage } from "@/components/pages/ops/providers-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.providers };
}

export default function Page() {
  return <ProvidersPage />;
}
