import { NewSeriesForm } from "@/components/series-form";
import { BackLink } from "@/components/back-link";
import { PageHeader, pageClasses } from "@/components/page-header";
import { getServerMessages } from "@/i18n/server";
import { routes } from "@/lib/routes";

export default async function NewSeriesPage() {
  const messages = await getServerMessages();
  return (
    <main id="main" tabIndex={-1} className={pageClasses("narrow")}>
      <BackLink href={routes.allSeries} label={messages.series.allSeries} />
      <PageHeader title={messages.newSeries.title} intro={messages.newSeries.intro} />
      <NewSeriesForm />
    </main>
  );
}
