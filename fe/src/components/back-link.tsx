import Link from "next/link";

import { FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";

/** The way back up, above a page title. */
export function BackLink({ href, label }: { href: string; label: string }) {
  return (
    <Link
      href={href}
      className={`slate inline-flex items-center gap-2 self-start rounded-control text-muted hover:text-foreground ${FOCUS_RING}`}
    >
      <Icon name="chevronLeft" className="size-3.5" />
      {label}
    </Link>
  );
}
