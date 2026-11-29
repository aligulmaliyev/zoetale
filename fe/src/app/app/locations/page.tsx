import type { Metadata } from "next";

import { PageHeader, pageClasses } from "@/components/page-header";
import { SeriesTabIndex } from "@/components/series-tab-index";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  const messages = await getServerMessages();
  return { title: messages.locationsIndex.title };
}

export default async function LocationsIndexPage() {
  const messages = await getServerMessages();
  return (
    <main id="main" tabIndex={-1} className={pageClasses("narrow")}>
      <PageHeader title={messages.locationsIndex.title} intro={messages.locationsIndex.intro} />
      <SeriesTabIndex tab="locations" emptyText={messages.locationsIndex.empty} />
    </main>
  );
}
