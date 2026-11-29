"use client";

import Link from "next/link";
import { useState } from "react";

import { FlagUserDialog } from "@/components/flag-user-dialog";
import { PageHeader, Section } from "@/components/page-header";
import { QueryBody } from "@/components/query-section";
import { Badge } from "@/components/ui/badge";
import { Button, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { useContent } from "@/hooks/use-admin-ops";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { mediaUrl, type ContentItem } from "@/lib/admin-ops";
import { useQueryClient } from "@tanstack/react-query";

function Tile({ item, onFlag }: { item: ContentItem; onFlag: () => void }) {
  const messages = useMessages();
  const text = messages.ops.content;
  const { locale } = useLocale();
  const isFlagged = item.owner_tags.includes(text.flaggedTag);
  return (
    <li className="flex min-w-0 flex-col overflow-hidden rounded-card border border-border bg-surface shadow-low">
      <div className="aspect-video bg-overlay">
        {item.kind === "image" ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={mediaUrl("images", item.asset_id)}
            alt={item.project_title}
            loading="lazy"
            className="h-full w-full object-contain"
          />
        ) : (
          <video
            src={mediaUrl("renders", item.asset_id)}
            controls
            preload="none"
            className="h-full w-full"
            aria-label={item.project_title}
          />
        )}
      </div>
      <div className="flex flex-col gap-2 p-3 text-sm">
        <Link
          href={`/projects/${item.project_id}`}
          className={`truncate font-medium ${INLINE_LINK_CLASSES}`}
        >
          {item.project_title}
        </Link>
        <p className="truncate text-xs text-muted">
          {text.owner}: {item.owner_email ?? item.owner_id} ·{" "}
          {formatDateTime(item.created_at, locale)}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          {isFlagged && <Badge tone="danger">{text.flaggedTag}</Badge>}
          <Link href={`/users/${item.owner_id}`} className={`text-xs ${INLINE_LINK_CLASSES}`}>
            {text.openUser}
          </Link>
          {!isFlagged && (
            <Button size="sm" variant="ghost" onClick={onFlag}>
              {text.flag}
            </Button>
          )}
        </div>
      </div>
    </li>
  );
}

export function ContentPage() {
  const text = useMessages().ops.content;
  const content = useContent();
  const [flagging, setFlagging] = useState<ContentItem | null>(null);
  const queryClient = useQueryClient();
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <QueryBody query={content}>
        {(data) => (
          <>
            <Section id="content-renders" title={text.rendersTitle}>
              {data.renders.length === 0 ? (
                <p className="px-4 py-6 text-sm text-muted">{text.empty}</p>
              ) : (
                <ul className="grid gap-4 p-4 sm:grid-cols-2 xl:grid-cols-3">
                  {data.renders.map((item) => (
                    <Tile key={item.asset_id} item={item} onFlag={() => setFlagging(item)} />
                  ))}
                </ul>
              )}
            </Section>
            <Section id="content-images" title={text.imagesTitle}>
              {data.images.length === 0 ? (
                <p className="px-4 py-6 text-sm text-muted">{text.empty}</p>
              ) : (
                <ul className="grid gap-4 p-4 sm:grid-cols-3 xl:grid-cols-4">
                  {data.images.map((item) => (
                    <Tile key={item.asset_id} item={item} onFlag={() => setFlagging(item)} />
                  ))}
                </ul>
              )}
            </Section>
          </>
        )}
      </QueryBody>
      {flagging && (
        <FlagUserDialog
          userId={flagging.owner_id}
          onClose={() => setFlagging(null)}
          onFlagged={() => void queryClient.invalidateQueries({ queryKey: ["ops", "content"] })}
        />
      )}
    </>
  );
}
