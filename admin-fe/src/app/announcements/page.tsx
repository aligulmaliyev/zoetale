import type { Metadata } from "next";

import { AnnouncementsPage } from "@/components/pages/ops/announcements-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.announcements };
}

export default function Page() {
  return <AnnouncementsPage />;
}
