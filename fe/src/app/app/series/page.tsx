import type { Metadata } from "next";
import Link from "next/link";

import { PageHeader, pageClasses } from "@/components/page-header";
import { SeriesList } from "@/components/series-list";
import { buttonClasses } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { getServerMessages } from "@/i18n/server";
import { routes } from "@/lib/routes";

export async function generateMetadata(): Promise<Metadata> {
  const messages = await getServerMessages();
  return { title: messages.seriesList.title };
}

export default async function SeriesIndexPage() {
  const messages = await getServerMessages();
  return (
    <main id="main" tabIndex={-1} className={pageClasses()}>
      <PageHeader
        eyebrow={messages.nav.workspace}
        title={messages.seriesList.title}
        intro={messages.seriesList.intro}
        actions={
          <Link href={routes.newSeries} className={buttonClasses("primary")}>
            <Icon name="plus" />
            {messages.home.newSeries}
          </Link>
        }
      />
      <div className="pt-8">
        <SeriesList />
      </div>
    </main>
  );
}
