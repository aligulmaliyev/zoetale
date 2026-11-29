import type { Metadata } from "next";

import { SecurityPage } from "@/components/pages/security-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).security.title };
}

export default function Security() {
  return <SecurityPage />;
}
