"use client";

import { useState, type FormEvent } from "react";

import { AmountText } from "@/components/credits";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { FilePicker } from "@/components/ui/file-picker";
import { useGenerateMusic, useUploadMusic } from "@/hooks/use-music";
import { useFeature } from "@/hooks/use-platform";
import { useMessages } from "@/i18n/locale-provider";
import { unavailableText } from "@/lib/error-message";
import type { MusicOwner, MusicLibraryRead, MusicRole } from "@/lib/api-client";
import { formatFileSize, MUSIC_ROLES } from "@/lib/music";

const TEXTAREA_CLASSES =
  "block min-h-20 w-full rounded-control border border-border bg-surface px-3 py-2 text-sm text-foreground shadow-low focus-visible:border-focus focus-visible:outline-2 focus-visible:outline-focus/40 disabled:cursor-not-allowed disabled:opacity-60";

function RoleSelect({
  value,
  onChange,
  isDisabled,
}: {
  value: MusicRole;
  onChange: (role: MusicRole) => void;
  isDisabled: boolean;
}) {
  const messages = useMessages();
  return (
    <Field label={messages.music.roleLabel}>
      {(props) => (
        <select
          {...props}
          value={value}
          disabled={isDisabled}
          onChange={(event) => onChange(event.target.value as MusicRole)}
          className={INPUT_CLASSES}
        >
          {MUSIC_ROLES.map((role) => (
            <option key={role} value={role}>
              {messages.music.roles[role]}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

/** Upload a track: the file, its role and title, and the rights confirmation (required). */
export function MusicUploadForm({
  owner,
  library,
}: {
  owner: MusicOwner;
  library: MusicLibraryRead;
}) {
  const messages = useMessages();
  const upload = useUploadMusic(owner);
  const [file, setFile] = useState<File | null>(null);
  const [role, setRole] = useState<MusicRole>("bed");
  const [title, setTitle] = useState("");
  const [isRightsConfirmed, setIsRightsConfirmed] = useState(false);
  const [inputKey, setInputKey] = useState(0);
  const text = messages.music;
  const canUpload = file !== null && title.trim() !== "" && isRightsConfirmed && !upload.isPending;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!canUpload || file === null) {
      return;
    }
    upload.mutate(
      { file, role, title: title.trim(), rightsConfirmed: isRightsConfirmed },
      {
        onSuccess: () => {
          setFile(null);
          setTitle("");
          setIsRightsConfirmed(false);
          setInputKey((key) => key + 1);
        },
      },
    );
  }

  return (
    <section
      aria-labelledby="music-upload-heading"
      className="flex flex-col gap-4 border-y border-border py-5"
    >
      <h3 id="music-upload-heading" className="text-base font-semibold">
        {text.uploadTitle}
      </h3>
      <form onSubmit={submit} className="flex flex-col gap-4">
        <Field
          label={text.fileLabel}
          hint={text.fileHint(formatFileSize(library.max_upload_bytes))}
        >
          {(props) => (
            <FilePicker
              key={inputKey}
              control={props}
              files={file ? [file] : []}
              accept="audio/mpeg,audio/wav,audio/x-wav,audio/mp4,audio/x-m4a,.mp3,.wav,.m4a"
              isDisabled={upload.isPending}
              onChange={(files) => {
                const chosen = files[0] ?? null;
                setFile(chosen);
                if (chosen && title === "") {
                  setTitle(chosen.name.replace(/\.[^.]+$/, ""));
                }
              }}
            />
          )}
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <RoleSelect value={role} onChange={setRole} isDisabled={upload.isPending} />
          <Field label={text.titleLabel}>
            {(props) => (
              <input
                {...props}
                value={title}
                maxLength={200}
                disabled={upload.isPending}
                onChange={(event) => setTitle(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
        </div>
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            checked={isRightsConfirmed}
            disabled={upload.isPending}
            onChange={(event) => setIsRightsConfirmed(event.target.checked)}
            className="mt-0.5 size-4 shrink-0 accent-accent"
          />
          <span>{text.rights}</span>
        </label>
        <div>
          <Button
            type="submit"
            variant="primary"
            isLoading={upload.isPending}
            disabled={!canUpload}
          >
            {upload.isPending ? text.uploading : text.upload}
          </Button>
        </div>
        {upload.error && <ErrorAlert error={upload.error} onDismiss={() => upload.reset()} />}
      </form>
    </section>
  );
}

/** Generate an instrumental track at the price shown (sent as `expected_cost_usd`). M43:
 * not offered while an admin has music generation switched off. */
export function MusicGenerateForm(props: { owner: MusicOwner; library: MusicLibraryRead }) {
  return useFeature("music_generation") ? <MusicGenerateFields {...props} /> : null;
}

function MusicGenerateFields({ owner, library }: { owner: MusicOwner; library: MusicLibraryRead }) {
  const messages = useMessages();
  const generate = useGenerateMusic(owner);
  const [role, setRole] = useState<MusicRole>("bed");
  const [title, setTitle] = useState("");
  const [prompt, setPrompt] = useState("");
  const text = messages.music;
  const { generation } = library;

  const canGenerate =
    generation.is_available && title.trim() !== "" && prompt.trim() !== "" && !generate.isPending;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!canGenerate) {
      return;
    }
    generate.mutate(
      {
        role,
        title: title.trim(),
        prompt: prompt.trim(),
        expected_cost_usd: generation.price_usd,
      },
      {
        onSuccess: () => {
          setTitle("");
          setPrompt("");
        },
      },
    );
  }

  return (
    <section
      aria-labelledby="music-generate-heading"
      className="flex flex-col gap-4 border-y border-border py-5"
    >
      <div className="flex flex-col gap-1">
        <h3 id="music-generate-heading" className="text-base font-semibold">
          {text.generateTitle}
        </h3>
        <p className="text-sm text-muted-strong">{text.generateIntro}</p>
      </div>
      {!generation.is_available && generation.unavailable_reason && (
        <Alert tone="warning">{text.unavailable(unavailableText(generation, messages))}</Alert>
      )}
      <form onSubmit={submit} className="flex flex-col gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <RoleSelect value={role} onChange={setRole} isDisabled={generate.isPending} />
          <Field label={text.titleLabel}>
            {(props) => (
              <input
                {...props}
                value={title}
                maxLength={200}
                disabled={generate.isPending}
                onChange={(event) => setTitle(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
        </div>
        <Field label={text.promptLabel}>
          {(props) => (
            <textarea
              {...props}
              value={prompt}
              maxLength={1000}
              placeholder={text.promptPlaceholder}
              disabled={generate.isPending}
              onChange={(event) => setPrompt(event.target.value)}
              className={TEXTAREA_CLASSES}
            />
          )}
        </Field>
        <div>
          <Button
            type="submit"
            variant="primary"
            isLoading={generate.isPending}
            disabled={!canGenerate}
          >
            {generate.isPending ? (
              messages.common.starting
            ) : generation.price_usd > 0 ? (
              <AmountText usd={generation.price_usd} variant="mono">
                {(amount) => text.generate(amount)}
              </AmountText>
            ) : (
              text.generate(text.free)
            )}
          </Button>
        </div>
        {generate.error && <ErrorAlert error={generate.error} onDismiss={() => generate.reset()} />}
      </form>
    </section>
  );
}
