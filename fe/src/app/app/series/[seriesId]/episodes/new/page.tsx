import { NewEpisodeForm } from "@/components/new-episode-form";

export default async function NewEpisodePage(
  props: PageProps<"/app/series/[seriesId]/episodes/new">,
) {
  const { seriesId } = await props.params;
  return <NewEpisodeForm seriesId={seriesId} />;
}
