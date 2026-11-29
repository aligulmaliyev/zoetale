import { EpisodeList } from "@/components/episode-list";

export default async function EpisodesPage(props: PageProps<"/app/series/[seriesId]/episodes">) {
  const { seriesId } = await props.params;
  return <EpisodeList seriesId={seriesId} />;
}
