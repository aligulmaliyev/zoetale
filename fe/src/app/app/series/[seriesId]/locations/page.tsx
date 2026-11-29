import { SeriesLocations } from "@/components/series-locations";

export default async function LocationsPage(props: PageProps<"/app/series/[seriesId]/locations">) {
  const { seriesId } = await props.params;
  return <SeriesLocations seriesId={seriesId} />;
}
