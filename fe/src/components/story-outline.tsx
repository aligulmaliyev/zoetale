"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useScriptOutline } from "@/hooks/use-script-outline";
import { useMessages } from "@/i18n/locale-provider";

/**
 * M33: the beat sheet the script was written from (English, read-only), folded by default.
 * Nothing shows for a script without one (the user's own words, or an older script).
 */
export function StoryOutline({ projectId }: { projectId: string }) {
  const messages = useMessages();
  const outline = useScriptOutline(projectId);
  const [isOpen, setIsOpen] = useState(false);
  const data = outline.data;
  if (!data) {
    return null;
  }
  const text = messages.storyOutline;
  return (
    <Card className="flex flex-col gap-3 p-4 sm:p-5">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-base font-semibold">{text.title}</h2>
          <p className="mt-1 text-sm text-muted-strong">{text.intro}</p>
        </div>
        <Button
          variant="secondary"
          size="sm"
          aria-expanded={isOpen}
          onClick={() => setIsOpen((open) => !open)}
        >
          {isOpen ? text.hide : text.show}
        </Button>
      </header>
      {isOpen && (
        <dl lang="en" className="flex flex-col gap-3 text-sm">
          <div>
            <dt className="text-xs text-muted">{text.hook}</dt>
            <dd className="mt-0.5">{data.hook}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted">{text.beats}</dt>
            <dd className="mt-0.5">
              <ul className="list-disc space-y-0.5 pl-5">
                {data.beats.map((beat, index) => (
                  <li key={index}>{beat}</li>
                ))}
              </ul>
            </dd>
          </div>
          <div>
            <dt className="text-xs text-muted">{text.landing}</dt>
            <dd className="mt-0.5">{data.landing}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted">{text.scenes}</dt>
            <dd className="mt-0.5">
              <ol className="list-decimal space-y-0.5 pl-5 marker:font-mono marker:text-muted">
                {data.scenes.map((line, index) => (
                  <li key={index}>{line}</li>
                ))}
              </ol>
            </dd>
          </div>
        </dl>
      )}
    </Card>
  );
}
