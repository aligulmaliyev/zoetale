import type { Metadata } from "next";

import { LibraryCharacterPage, LibraryMain } from "@/components/library-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  const messages = await getServerMessages();
  return { title: messages.library.title };
}

export default async function LibraryCharacterRoute(
  props: PageProps<"/app/characters/[characterId]">,
) {
  const { characterId } = await props.params;
  return (
    <LibraryMain>
      <LibraryCharacterPage characterId={characterId} />
    </LibraryMain>
  );
}
