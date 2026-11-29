import type { Metadata } from "next";

import { ContentPage } from "@/components/pages/ops/content-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.content };
}

export default function Page() {
  return <ContentPage />;
}
