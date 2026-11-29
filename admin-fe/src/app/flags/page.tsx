import type { Metadata } from "next";

import { FlagsPage } from "@/components/pages/ops/flags-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.flags };
}

export default function Page() {
  return <FlagsPage />;
}
