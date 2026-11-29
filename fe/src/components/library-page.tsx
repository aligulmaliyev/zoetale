"use client";

import type { ReactNode } from "react";

import { CharacterGallery } from "@/components/character-gallery";
import { CharacterStudio } from "@/components/character-studio";
import { pageClasses } from "@/components/page-header";
import { StageLoadError } from "@/components/stage-layout";
import { WORKSPACE_MEDIA_QUERY } from "@/components/stage-workspace";
import { ErrorAlert } from "@/components/ui/alert";
import { EmptyState } from "@/components/ui/empty-state";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useCreateLibrary, useLibrary } from "@/hooks/use-library";
import { useMediaQuery } from "@/hooks/use-media-query";
import { useMessages } from "@/i18n/locale-provider";
import type { AddMode } from "@/lib/characters";

function LibraryLoading() {
  return (
    <div aria-hidden="true" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 lg:p-4">
      {[0, 1, 2].map((index) => (
        <Card key={index} className="h-40 animate-pulse" />
      ))}
    </div>
  );
}

/**
 * The library's page column: on wide screens a slim title bar over the full-height character
 * frame, otherwise the page column with its header.
 */
export function LibraryMain({ header, children }: { header?: ReactNode; children: ReactNode }) {
  const messages = useMessages();
  const isWide = useMediaQuery(WORKSPACE_MEDIA_QUERY);
  if (!isWide) {
    return (
      <main id="main" tabIndex={-1} className={pageClasses()}>
        {header}
        <div className={header ? "pt-8" : ""}>{children}</div>
      </main>
    );
  }
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="sticky top-10 z-10 flex h-10 shrink-0 items-center gap-2 border-b border-divider bg-panel px-3">
        <h1 className="truncate text-sm font-semibold">{messages.library.title}</h1>
      </header>
      <main id="main" tabIndex={-1} className="flex min-h-0 flex-1 flex-col focus:outline-none">
        {children}
      </main>
    </div>
  );
}

/** The user's character library (M29): a gallery of their own characters. */
export function LibraryPage({ initialAdding = null }: { initialAdding?: AddMode | null }) {
  const messages = useMessages();
  const library = useLibrary();
  const create = useCreateLibrary();

  if (library.isPending) {
    return <LibraryLoading />;
  }
  if (library.error) {
    return (
      <div className="lg:p-4">
        <StageLoadError error={library.error} onRetry={() => void library.refetch()} />
      </div>
    );
  }
  const series = library.data.series;
  if (!series) {
    return (
      <div className="lg:p-4">
        <EmptyState
          hasZoe
          body={messages.library.emptyIntro}
          action={
            <div className="flex flex-col items-center gap-3">
              {create.error && <ErrorAlert error={create.error} onDismiss={() => create.reset()} />}
              <Button
                variant="primary"
                onClick={() => create.mutate()}
                isLoading={create.isPending}
              >
                {create.isPending ? messages.library.starting : messages.library.start}
              </Button>
            </div>
          }
        />
      </div>
    );
  }
  return (
    <CharacterGallery
      seriesId={series.id}
      library={{ maxCharacters: library.data.max_characters }}
      initialAdding={initialAdding}
    />
  );
}

/** A library character's studio: the series studio in library mode. */
export function LibraryCharacterPage({ characterId }: { characterId: string }) {
  const library = useLibrary();
  if (library.isPending) {
    return <LibraryLoading />;
  }
  if (library.error) {
    return (
      <div className="lg:p-4">
        <StageLoadError error={library.error} onRetry={() => void library.refetch()} />
      </div>
    );
  }
  const series = library.data.series;
  if (!series) {
    return <LibraryPage />;
  }
  return <CharacterStudio seriesId={series.id} characterId={characterId} isLibrary />;
}
