import { SeriesMusic } from "@/components/series-music";

export default async function MusicPage(props: PageProps<"/app/series/[seriesId]/music">) {
  const { seriesId } = await props.params;
  return <SeriesMusic seriesId={seriesId} />;
}
