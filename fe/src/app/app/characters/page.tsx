import type { Metadata } from "next";

import { LibraryMain, LibraryPage } from "@/components/library-page";
import { PageHeader } from "@/components/page-header";
import { getServerMessages } from "@/i18n/server";
import { toAddMode } from "@/lib/characters";

export async function generateMetadata(): Promise<Metadata> {
  const messages = await getServerMessages();
  return { title: messages.library.title };
}

export default async function CharacterLibraryPage(props: PageProps<"/app/characters">) {
  const messages = await getServerMessages();
  const { add } = await props.searchParams;
  return (
    <LibraryMain
      header={
        <PageHeader
          eyebrow={messages.nav.workspace}
          title={messages.library.title}
          intro={messages.library.intro}
        />
      }
    >
      <LibraryPage initialAdding={toAddMode(add)} />
    </LibraryMain>
  );
}
