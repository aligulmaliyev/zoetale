"use client";

import Link from "next/link";
import { useRef, type ReactNode } from "react";

import { BrandLink } from "@/components/brand";
import { LanguageSwitcher } from "@/components/language-switcher";
import { requestSignInModal } from "@/components/sign-in-page";
import { ThemeSwitcher } from "@/components/theme-switcher";
import { buttonClasses, FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import { PRICING_HREF, PUBLIC_PAGES, PUBLIC_SECTION } from "@/lib/public-pages";
import { APP_VERSION } from "@/lib/site";
import { AccessCtaLink, useHasSession, useIsSignupOpen } from "@/components/landing/session-hint";

/** The landing's sections: anchors on the landing, links to them elsewhere. */
function sectionLinks(messages: Messages, isLanding: boolean) {
  const text = messages.landing.nav;
  const on = (anchor: string) => (isLanding ? anchor : `/${anchor}`);
  return [
    { href: on("#features"), label: text.product },
    { href: on("#how"), label: text.how },
    { href: on("#try"), label: text.tryIt },
    { href: isLanding ? "#pricing" : PRICING_HREF, label: text.pricing },
    { href: on("#faq"), label: text.faq },
  ];
}

/**
 * M44: the header of the landing and the public pages: sticky over a blurred background, the
 * logo, the landing's sections, the language and theme, "Sign in" (the M40 modal), and
 * "Request access". On narrow screens the sections and settings sit in a menu.
 */
export function PublicHeader({ isLanding = false }: { isLanding?: boolean }) {
  const messages = useMessages();
  const text = messages.landing;
  const links = sectionLinks(messages, isLanding);
  const menu = useRef<HTMLDetailsElement>(null);
  const hasSession = useHasSession();
  const closeMenu = () => {
    if (menu.current) {
      menu.current.open = false;
    }
  };

  return (
    <header className="sticky top-0 z-30 border-b border-border bg-background/80 backdrop-blur-md supports-[backdrop-filter]:bg-background/70">
      <div className={`${PUBLIC_SECTION} flex min-h-16 items-center justify-between gap-3`}>
        <BrandLink name={messages.app.name} />
        <nav aria-label={text.nav.label} className="hidden lg:block">
          <ul className="flex items-center gap-1">
            {links.map((link) => (
              <li key={link.href}>
                <a href={link.href} className={buttonClasses("ghost", "sm")}>
                  {link.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="flex shrink-0 items-center gap-2">
          <div className="hidden items-center gap-2 xl:flex">
            <ThemeSwitcher />
            <LanguageSwitcher />
          </div>
          {!hasSession && (
            <Link
              href="/sign-in"
              onClick={requestSignInModal}
              className={buttonClasses("ghost", "sm")}
            >
              {messages.auth.signInTitle}
            </Link>
          )}
          <AccessCtaLink isLanding={isLanding} className={buttonClasses("primary", "sm")} />
          <details ref={menu} className="group relative xl:hidden">
            <summary
              className={`${buttonClasses("ghost", "sm")} cursor-pointer list-none [&::-webkit-details-marker]:hidden`}
              aria-label={text.nav.menu}
            >
              <Icon name="menu" className="size-4 group-open:hidden" />
              <Icon name="close" className="hidden size-4 group-open:block" />
            </summary>
            <div className="absolute top-full right-0 mt-2 flex w-[min(20rem,calc(100vw-2rem))] flex-col gap-3 rounded-card border border-border bg-panel p-3 shadow-high">
              <nav aria-label={text.nav.label} className="lg:hidden">
                <ul className="flex flex-col">
                  {links.map((link) => (
                    <li key={link.href}>
                      <a
                        href={link.href}
                        onClick={closeMenu}
                        className={`${buttonClasses("ghost", "md")} w-full justify-start`}
                      >
                        {link.label}
                      </a>
                    </li>
                  ))}
                </ul>
              </nav>
              <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3 lg:border-t-0 lg:pt-0">
                <ThemeSwitcher />
                <LanguageSwitcher />
              </div>
            </div>
          </details>
        </div>
      </div>
    </header>
  );
}

/** The brand's social profiles (placeholder handles). */
const SOCIAL_PROFILES = [
  { network: "instagram", href: "https://www.instagram.com/your-handle/" },
  { network: "linkedin", href: "https://www.linkedin.com/company/your-handle/" },
] as const;

const FOOTER_LINK = `rounded-control text-muted-strong underline-offset-4 hover:text-foreground hover:underline ${FOCUS_RING}`;

/**
 * M44: the footer: the logo and tagline; product, company, legal, and social columns; the
 * language and theme. The social column links the brand's Instagram and LinkedIn profiles.
 */
export function PublicFooter({ isLanding = false }: { isLanding?: boolean }) {
  const messages = useMessages();
  const text = messages.landing.footer;
  const isOpen = useIsSignupOpen();
  const pages = messages.legal.pages;
  const legal = PUBLIC_PAGES.filter((page) => page.key !== "contact");
  const contact = PUBLIC_PAGES.find((page) => page.key === "contact");

  return (
    <footer className="border-t border-border bg-bar">
      <div className={`${PUBLIC_SECTION} flex flex-col gap-10 py-12`}>
        <div className="grid grid-cols-2 gap-8 md:grid-cols-[minmax(0,1.4fr)_repeat(4,minmax(0,1fr))]">
          <div className="col-span-2 flex max-w-sm flex-col gap-3 md:col-span-1">
            <BrandLink name={messages.app.name} />
            <p className="text-sm text-muted-strong">{messages.app.tagline}</p>
            <p className="text-xs text-muted">
              {isOpen ? messages.landing.open.footerNote : text.note}
            </p>
            <p className="text-xs text-muted">{messages.legal.operator}</p>
          </div>
          <FooterColumn title={text.product}>
            {sectionLinks(messages, isLanding).map((link) => (
              <li key={link.href}>
                <a href={link.href} className={FOOTER_LINK}>
                  {link.label}
                </a>
              </li>
            ))}
          </FooterColumn>
          <FooterColumn title={text.company}>
            {contact && (
              <li>
                <Link href={contact.href} className={FOOTER_LINK}>
                  {pages.contact.title}
                </Link>
              </li>
            )}
            <li>
              <a
                href={`mailto:${messages.legal.contactEmail}`}
                className={`${FOOTER_LINK} break-all`}
              >
                {messages.legal.contactEmail}
              </a>
            </li>
          </FooterColumn>
          <FooterColumn title={text.legal}>
            {legal.map((page) => (
              <li key={page.href}>
                <Link href={page.href} className={FOOTER_LINK}>
                  {pages[page.key].title}
                </Link>
              </li>
            ))}
          </FooterColumn>
          <FooterColumn title={text.follow} isNav={false}>
            {SOCIAL_PROFILES.map(({ network, href }) => (
              <li key={network}>
                <a href={href} target="_blank" rel="noopener noreferrer" className={FOOTER_LINK}>
                  {text.socialName(text.networks[network])}
                </a>
              </li>
            ))}
          </FooterColumn>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-6">
          <p className="text-xs text-muted">
            {text.preferences}
            <span className="timecode ml-3 text-2xs text-faint">
              {messages.app.version(APP_VERSION)}
            </span>
          </p>
          <div className="flex items-center gap-2">
            <ThemeSwitcher />
            <LanguageSwitcher />
          </div>
        </div>
      </div>
    </footer>
  );
}

function FooterColumn({
  title,
  isNav = true,
  children,
}: {
  title: string;
  isNav?: boolean;
  children: ReactNode;
}) {
  const content = (
    <>
      <h2 className="text-xs font-semibold text-foreground">{title}</h2>
      <ul className="flex flex-col gap-2 text-sm">{children}</ul>
    </>
  );
  return isNav ? (
    <nav aria-label={title} className="flex flex-col gap-3">
      {content}
    </nav>
  ) : (
    <div className="flex flex-col gap-3">{content}</div>
  );
}
