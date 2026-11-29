import type { Metadata } from "next";

import { FOCUS_RING, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { getServerMessages } from "@/i18n/server";
import { PUBLIC_PAGES, type PublicPageKey } from "@/lib/public-pages";
import { OG_IMAGE } from "@/lib/site";

const COLUMN = "mx-auto flex w-full max-w-3xl flex-col gap-10 px-4 py-12 sm:px-6 sm:py-16";

const TITLE = "font-display text-4xl leading-[1.1] font-semibold tracking-[-0.02em] sm:text-5xl";

/** M52: the pages that name who operates Zoetale (the seller of record's domain review). */
const OPERATOR_PAGES: ReadonlySet<PublicPageKey> = new Set(["terms", "privacy", "refunds"]);

/** The title, description, and social preview of a public page. */
export async function publicPageMetadata(page: PublicPageKey): Promise<Metadata> {
  const messages = await getServerMessages();
  const { title, description } = messages.legal.pages[page];
  const href = PUBLIC_PAGES.find((item) => item.key === page)?.href ?? "/";
  return {
    title,
    description,
    alternates: { canonical: href },
    openGraph: {
      type: "website",
      siteName: messages.app.name,
      title: `${title} · ${messages.app.name}`,
      description,
      url: href,
      images: [{ url: OG_IMAGE.url, width: OG_IMAGE.width, height: OG_IMAGE.height }],
    },
  };
}

/** A legal page (terms, privacy, refunds, acceptable use): its sections, with a contents list. */
export async function LegalDocument({ page }: { page: Exclude<PublicPageKey, "contact"> }) {
  const messages = await getServerMessages();
  const doc = messages.legal.pages[page];
  return (
    <article className={COLUMN}>
      <header className="flex flex-col gap-3 border-b border-border pb-8">
        <h1 className={TITLE}>{doc.title}</h1>
        <p className="text-xs text-muted">{messages.legal.updated}</p>
        {OPERATOR_PAGES.has(page) && (
          <p className="text-sm text-muted-strong">{messages.legal.operator}</p>
        )}
      </header>
      <nav aria-label={messages.legal.contents} className="flex flex-col gap-3">
        <p className="slate text-muted">{messages.legal.contents}</p>
        <ol className="grid gap-x-6 gap-y-1.5 text-sm sm:grid-cols-2">
          {doc.sections.map((section, index) => (
            <li key={section.title}>
              <a
                href={`#section-${index + 1}`}
                className={`rounded-control text-muted-strong underline-offset-4 hover:text-foreground hover:underline ${FOCUS_RING}`}
              >
                {section.title}
              </a>
            </li>
          ))}
        </ol>
      </nav>
      <div className="flex flex-col gap-10">
        {doc.sections.map((section, index) => (
          <section
            key={section.title}
            id={`section-${index + 1}`}
            aria-labelledby={`section-${index + 1}-title`}
            className="flex scroll-mt-24 flex-col gap-3"
          >
            <h2
              id={`section-${index + 1}-title`}
              className="font-display text-xl font-semibold tracking-[-0.02em]"
            >
              {section.title}
            </h2>
            {section.paragraphs.map((paragraph) => (
              <p key={paragraph} className="text-base leading-7 text-muted-strong">
                {paragraph}
              </p>
            ))}
            {section.items && (
              <ul className="flex list-disc flex-col gap-2 pl-5 text-base leading-7 text-muted-strong marker:text-muted">
                {section.items.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            )}
          </section>
        ))}
      </div>
    </article>
  );
}

/** The contact page: the address to write to, and what to send it for. */
export async function ContactDocument() {
  const messages = await getServerMessages();
  const doc = messages.legal.pages.contact;
  const email = messages.legal.contactEmail;
  return (
    <article className={COLUMN}>
      <header className="flex flex-col gap-4 border-b border-border pb-8">
        <h1 className={TITLE}>{doc.title}</h1>
        <p className="text-base leading-7 text-muted-strong">{doc.intro}</p>
      </header>
      <div className="flex items-start gap-4 rounded-card border border-border bg-surface p-5 sm:p-6">
        <Icon name="share" className="mt-1 size-5 shrink-0 text-muted-strong" />
        <div className="flex min-w-0 flex-col gap-1">
          <p className="slate text-muted">{doc.emailLabel}</p>
          <a
            href={`mailto:${email}`}
            className={`${INLINE_LINK_CLASSES} self-start text-lg break-all text-foreground`}
          >
            {email}
          </a>
          <p className="mt-2 text-sm text-muted-strong">{doc.reply}</p>
        </div>
      </div>
      <p className="text-base leading-7 text-muted-strong">{doc.dataRequests}</p>
    </article>
  );
}
