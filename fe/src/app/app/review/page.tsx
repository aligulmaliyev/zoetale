import type { Metadata } from "next";

import { PageHeader, pageClasses } from "@/components/page-header";
import { ReviewQueue } from "@/components/review-queue";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  const messages = await getServerMessages();
  return { title: messages.reviewPage.title };
}

export default async function ReviewPage() {
  const messages = await getServerMessages();
  return (
    <main id="main" tabIndex={-1} className={pageClasses("narrow")}>
      <PageHeader title={messages.reviewPage.title} intro={messages.reviewPage.intro} />
      <ReviewQueue emptyText={messages.reviewPage.empty} />
    </main>
  );
}
