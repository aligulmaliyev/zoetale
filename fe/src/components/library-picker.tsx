"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { CharacterAvatar } from "@/components/character-avatar";
import { ErrorAlert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { useAddFromLibrary, useLibrary } from "@/hooks/use-library";
import { useMessages } from "@/i18n/locale-provider";
import type { CharacterRead, LibraryLook } from "@/lib/api-client";
import { currentDesign } from "@/lib/characters";
import { routes } from "@/lib/routes";

/** Library characters with an approved main design can be copied into a series. */
function canCopy(character: CharacterRead): boolean {
  return currentDesign(character, "main")?.status === "approved";
}

/** Copy a character of the user's library into this series (M29). */
export function AddFromLibraryForm({
  seriesId,
  onCancel,
}: {
  seriesId: string;
  onCancel: () => void;
}) {
  const messages = useMessages();
  const text = messages.library;
  const router = useRouter();
  const headingId = useId();
  const library = useLibrary();
  const add = useAddFromLibrary(seriesId);
  const [pickedId, setPickedId] = useState<string | null>(null);
  const [look, setLook] = useState<LibraryLook>("series_style");
  const [name, setName] = useState<string | null>(null);
  const characters = (library.data?.series?.characters ?? []).filter(
    (character) => !character.is_archived,
  );
  const picked = characters.find((character) => character.id === pickedId) ?? null;
  const shownName = name ?? picked?.name ?? "";

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!picked || shownName.trim() === "") {
      return;
    }
    add.mutate(
      { libraryCharacterId: picked.id, look, name: shownName.trim() },
      {
        onSuccess: (result) => router.push(routes.series(seriesId).character(result.character.id)),
      },
    );
  }

  return (
    <section className="border-y border-border py-5">
      <form
        onSubmit={handleSubmit}
        noValidate
        aria-labelledby={headingId}
        className="flex flex-col gap-4"
      >
        <div>
          <h3 id={headingId} className="text-base font-semibold">
            {text.addFromLibraryTitle}
          </h3>
          <p className="mt-1 max-w-2xl text-sm text-muted-strong">{text.addFromLibraryIntro}</p>
        </div>

        {library.isPending ? (
          <Spinner />
        ) : library.error ? (
          <ErrorAlert error={library.error} />
        ) : characters.length === 0 ? (
          <div className="flex flex-col items-start gap-3">
            <p className="text-sm text-muted-strong">{text.noLibraryCharacters}</p>
            <Link href={routes.characters} className={buttonClasses("secondary")}>
              {text.openLibrary}
            </Link>
          </div>
        ) : (
          <fieldset className="flex flex-col gap-2">
            <legend className="sr-only">{text.addFromLibraryTitle}</legend>
            <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {characters.map((character) => {
                const isCopyable = canCopy(character);
                return (
                  <li key={character.id}>
                    <label
                      className={`flex items-center gap-3 rounded-control border p-3 text-sm ${
                        pickedId === character.id
                          ? "border-accent bg-accent-surface"
                          : "border-border"
                      } ${isCopyable ? "cursor-pointer" : "opacity-60"}`}
                    >
                      <input
                        type="radio"
                        name="library-character"
                        value={character.id}
                        checked={pickedId === character.id}
                        disabled={!isCopyable || add.isPending}
                        onChange={() => {
                          setPickedId(character.id);
                          setName(null);
                        }}
                        aria-label={text.pick(character.name)}
                        className="size-4 shrink-0 accent-accent"
                      />
                      <CharacterAvatar character={character} size="md" />
                      <span className="flex min-w-0 flex-col">
                        <span className="truncate font-medium">{character.name}</span>
                        {!isCopyable && (
                          <span className="text-xs text-muted">{text.notApproved}</span>
                        )}
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
          </fieldset>
        )}

        {picked && (
          <>
            <fieldset className="flex flex-col gap-2">
              <legend className="text-sm font-medium">{text.look}</legend>
              {(
                [
                  ["series_style", text.lookSeriesStyle, text.lookSeriesStyleHint],
                  ["library", text.lookLibrary, text.lookLibraryHint],
                ] as const
              ).map(([value, label, hint]) => (
                <label key={value} className="flex items-start gap-2 text-sm">
                  <input
                    type="radio"
                    name="library-look"
                    value={value}
                    checked={look === value}
                    disabled={add.isPending}
                    onChange={() => setLook(value)}
                    className="mt-0.5 size-4 shrink-0 accent-accent"
                  />
                  <span>
                    <span className="font-medium">{label}</span>
                    <span className="block text-xs text-muted-strong">{hint}</span>
                  </span>
                </label>
              ))}
            </fieldset>
            <Field
              label={text.nameInSeries}
              error={shownName.trim() === "" ? messages.characterFields.nameRequired : undefined}
            >
              {(props) => (
                <input
                  {...props}
                  value={shownName}
                  onChange={(event) => setName(event.target.value)}
                  maxLength={60}
                  disabled={add.isPending}
                  className={`${INPUT_CLASSES} sm:max-w-sm`}
                  autoComplete="off"
                />
              )}
            </Field>
          </>
        )}

        {add.error && <ErrorAlert error={add.error} onDismiss={() => add.reset()} />}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onCancel} disabled={add.isPending}>
            {messages.common.cancel}
          </Button>
          <Button
            type="submit"
            variant="primary"
            isLoading={add.isPending}
            disabled={!picked || shownName.trim() === ""}
          >
            {add.isPending ? text.adding : text.add}
          </Button>
        </div>
      </form>
    </section>
  );
}
