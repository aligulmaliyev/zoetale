"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Icon } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";
import { LANGUAGE_CODES } from "@/i18n/messages";
import { dubProject, type ProjectRead } from "@/lib/api-client";
import { routes } from "@/lib/routes";

function primary(language: string): string {
  return language.split("-")[0]?.toLowerCase() ?? language;
}

/** Make a copy of a narration video in another language and open it. */
export function DubPanel({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const text = messages.dub;
  const router = useRouter();
  const choices = LANGUAGE_CODES.filter(
    (code) => primary(code) !== primary(project.language ?? ""),
  );
  const [language, setLanguage] = useState<string>(choices[0] ?? "");
  const [isStarting, setIsStarting] = useState(false);
  const [error, setError] = useState<unknown>(null);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!language) {
      return;
    }
    setIsStarting(true);
    setError(null);
    dubProject(project.id, language)
      .then((job) => {
        if (job.project_id) {
          router.push(routes.project(job.project_id).script);
        }
      })
      .catch((caught: unknown) => {
        setError(caught);
        setIsStarting(false);
      });
  }

  return (
    <Card className="flex flex-col gap-4 p-5">
      <div className="flex flex-col gap-1">
        <h3 className="flex items-center gap-2 text-base font-semibold">
          <Icon name="globe" className="size-4 text-muted" />
          {text.title}
        </h3>
        <p className="text-sm text-muted-strong">{text.intro}</p>
      </div>
      <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
        <div className="w-full sm:w-64">
          <Field label={text.language}>
            {(props) => (
              <select
                {...props}
                value={language}
                onChange={(event) => setLanguage(event.target.value)}
                disabled={isStarting}
                className={INPUT_CLASSES}
              >
                {choices.map((code) => (
                  <option key={code} value={code}>
                    {messages.languages[code]}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
        <Button type="submit" variant="primary" isLoading={isStarting} disabled={!language}>
          {isStarting ? messages.common.starting : text.make}
        </Button>
      </form>
      {error !== null && <ErrorAlert error={error} onDismiss={() => setError(null)} />}
    </Card>
  );
}
