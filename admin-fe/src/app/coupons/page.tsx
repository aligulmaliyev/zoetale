import type { Metadata } from "next";

import { CouponsPage } from "@/components/pages/ops/coupons-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.coupons };
}

export default function Page() {
  return <CouponsPage />;
}
