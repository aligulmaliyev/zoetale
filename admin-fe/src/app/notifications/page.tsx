import type { Metadata } from "next";

import { NotificationsPage } from "@/components/pages/ops/notifications-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.notifications };
}

export default function Page() {
  return <NotificationsPage />;
}
