import { SeriesExport } from "@/components/series-export";

export default async function ExportPage(props: PageProps<"/app/series/[seriesId]/export">) {
  const { seriesId } = await props.params;
  return <SeriesExport seriesId={seriesId} />;
}
