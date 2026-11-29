import { CharacterStudio } from "@/components/character-studio";

export default async function CharacterPage(
  props: PageProps<"/app/series/[seriesId]/characters/[characterId]">,
) {
  const { seriesId, characterId } = await props.params;
  return <CharacterStudio seriesId={seriesId} characterId={characterId} />;
}
