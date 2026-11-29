import { SeriesSettings } from "@/components/series-settings";

export default async function SettingsPage(props: PageProps<"/app/series/[seriesId]/settings">) {
  const { seriesId } = await props.params;
  return <SeriesSettings seriesId={seriesId} />;
}
