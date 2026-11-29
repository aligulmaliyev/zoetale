import { CharacterGallery } from "@/components/character-gallery";
import { toAddMode } from "@/lib/characters";

export default async function CharactersPage(
  props: PageProps<"/app/series/[seriesId]/characters">,
) {
  const { seriesId } = await props.params;
  const { add } = await props.searchParams;
  return <CharacterGallery seriesId={seriesId} initialAdding={toAddMode(add)} />;
}
