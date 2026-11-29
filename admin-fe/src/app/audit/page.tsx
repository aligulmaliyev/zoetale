import type { Metadata } from "next";

import { AuditPage } from "@/components/pages/audit-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).nav.audit };
}

export default function Audit() {
  return <AuditPage />;
}
