import type { Metadata } from "next";
import { Suspense } from "react";

import { TransactionsPage } from "@/components/pages/ops/transactions-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.transactions };
}

export default function Page() {
  return (
    <Suspense>
      <TransactionsPage />
    </Suspense>
  );
}
