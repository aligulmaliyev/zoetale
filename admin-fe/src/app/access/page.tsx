import type { Metadata } from "next";

import { AccessPage } from "@/components/pages/access-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).nav.access };
}

export default function Access() {
  return <AccessPage />;
}
