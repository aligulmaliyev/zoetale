"use client";

import { useId, useState, type FormEvent } from "react";

import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useMessages } from "@/i18n/locale-provider";
import type { ScriptGenerate } from "@/lib/api-client";

/** Mirrors `MAX_SOURCE_CHARS` (backend). */
export const MAX_SOURCE_CHARS = 20000;

type SourceMode = "topic" | "own" | "material";

interface ScriptSourcePickerProps {
  /** Narration projects only: keep the user's own script word for word. */
  canKeepWording: boolean;
  isStarting: boolean;
  isDisabled?: boolean;
  onGenerate: (source?: ScriptGenerate) => void;
}

/** How the first script is made: from the topic, from your own script, or from a text or
 * web page the writer bases it on. */
export function ScriptSourcePicker({
  canKeepWording,
  isStarting,
  isDisabled = false,
  onGenerate,
}: ScriptSourcePickerProps) {
  const messages = useMessages();
  const text = messages.scriptSource;
  const groupName = useId();
  const [mode, setMode] = useState<SourceMode>("topic");
  const [ownScript, setOwnScript] = useState("");
  const [material, setMaterial] = useState("");
  const [url, setUrl] = useState("");
  const modes: SourceMode[] = canKeepWording ? ["topic", "own", "material"] : ["topic", "material"];
  const trimmedUrl = url.trim();
  const isUrlValid = trimmedUrl === "" || /^https?:\/\/\S+$/i.test(trimmedUrl);
  const canSubmit =
    !isDisabled &&
    !isStarting &&
    (mode === "topic" ||
      (mode === "own" && ownScript.trim() !== "") ||
      (mode === "material" && (material.trim() !== "") !== (trimmedUrl !== "") && isUrlValid));

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!canSubmit) {
      return;
    }
    if (mode === "own") {
      onGenerate({ source_text: ownScript.trim(), keep_wording: true });
    } else if (mode === "material") {
      onGenerate(
        trimmedUrl !== ""
          ? { source_url: trimmedUrl, keep_wording: false }
          : { source_text: material.trim(), keep_wording: false },
      );
    } else {
      onGenerate();
    }
  }

  return (
    <form onSubmit={submit} className="flex w-full max-w-2xl flex-col gap-4 text-left">
      <fieldset className="flex flex-col gap-2" disabled={isDisabled || isStarting}>
        <legend className="mb-2 text-sm font-medium">{text.label}</legend>
        <div className={`grid gap-2 ${modes.length === 3 ? "sm:grid-cols-3" : "sm:grid-cols-2"}`}>
          {modes.map((item) => (
            <label
              key={item}
              className="flex min-h-10 cursor-pointer items-center gap-2 rounded-control border border-border px-3 py-2 text-sm has-checked:border-foreground/60 has-checked:bg-surface-subtle has-focus-visible:outline-2 has-focus-visible:outline-focus has-disabled:cursor-not-allowed has-disabled:opacity-60"
            >
              <input
                type="radio"
                name={groupName}
                value={item}
                checked={mode === item}
                onChange={() => setMode(item)}
                className="size-4 accent-foreground"
              />
              {text.modes[item]}
            </label>
          ))}
        </div>
      </fieldset>

      {mode === "own" && (
        <Field label={text.ownLabel} hint={text.ownHint}>
          {(props) => (
            <textarea
              {...props}
              value={ownScript}
              maxLength={MAX_SOURCE_CHARS}
              rows={8}
              onChange={(event) => setOwnScript(event.target.value)}
              className={`${TEXTAREA_CLASSES} min-h-40`}
            />
          )}
        </Field>
      )}
      {mode === "material" && (
        <div className="flex flex-col gap-3">
          <Field label={text.materialLabel} hint={text.materialHint}>
            {(props) => (
              <textarea
                {...props}
                value={material}
                maxLength={MAX_SOURCE_CHARS}
                rows={6}
                disabled={trimmedUrl !== ""}
                onChange={(event) => setMaterial(event.target.value)}
                className={`${TEXTAREA_CLASSES} min-h-32`}
              />
            )}
          </Field>
          <Field
            label={text.urlLabel}
            hint={text.urlHint}
            error={isUrlValid ? undefined : text.urlInvalid}
          >
            {(props) => (
              <input
                {...props}
                type="url"
                inputMode="url"
                value={url}
                placeholder="https://"
                disabled={material.trim() !== ""}
                onChange={(event) => setUrl(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
        </div>
      )}

      <div>
        <Button type="submit" variant="primary" isLoading={isStarting} disabled={!canSubmit}>
          {isStarting ? messages.common.starting : text.submit[mode]}
        </Button>
      </div>
    </form>
  );
}
