import type { Metadata } from "next";

import { PageHeader, pageClasses } from "@/components/page-header";
import { SeriesTabIndex } from "@/components/series-tab-index";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  const messages = await getServerMessages();
  return { title: messages.musicIndex.title };
}

export default async function MusicIndexPage() {
  const messages = await getServerMessages();
  return (
    <main id="main" tabIndex={-1} className={pageClasses("narrow")}>
      <PageHeader title={messages.musicIndex.title} intro={messages.musicIndex.intro} />
      <SeriesTabIndex tab="music" emptyText={messages.musicIndex.empty} />
    </main>
  );
}
