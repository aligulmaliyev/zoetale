import type { Metadata } from "next";

import { CatalogPage } from "@/components/pages/ops/catalog-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.catalog };
}

export default function Page() {
  return <CatalogPage />;
}
