import type { Metadata } from "next";

import { SubscriptionDetailPage } from "@/components/pages/ops/subscription-detail-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).ops.nav.subscriptions };
}

export default async function SubscriptionDetail({
  params,
}: PageProps<"/subscriptions/[subscriptionId]">) {
  const { subscriptionId } = await params;
  return <SubscriptionDetailPage subscriptionId={subscriptionId} />;
}
