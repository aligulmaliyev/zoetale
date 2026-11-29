import type { Metadata } from "next";

import { GiftsPage } from "@/components/pages/ops/gifts-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.gifts };
}

export default function Page() {
  return <GiftsPage />;
}
