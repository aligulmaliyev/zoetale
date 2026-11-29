import type { HTMLAttributes, ReactNode, TdHTMLAttributes, ThHTMLAttributes } from "react";

/**
 * A data table inside its card. It scrolls sideways within the card (never the page), so a
 * wide ledger stays usable at phone width; the scroll area is focusable and labelled for
 * keyboard users.
 *
 * `isFixed` gives the table a fixed layout: the widths set on the header cells hold, and long
 * cells truncate (their full text in `title`), so a wide table fits its card from its
 * `minWidth` up and keeps its last column (a cost, an action) in view.
 */
export function Table({
  label,
  children,
  minWidth = "min-w-[40rem]",
  isFixed = false,
}: {
  label: string;
  children: ReactNode;
  minWidth?: string;
  isFixed?: boolean;
}) {
  return (
    <div
      role="region"
      aria-label={label}
      tabIndex={0}
      className="relative overflow-x-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus"
    >
      <table
        className={`w-full border-collapse text-left text-sm ${isFixed ? "table-fixed" : ""} ${minWidth}`}
      >
        {children}
      </table>
    </div>
  );
}

export function TableHead({ children }: { children: ReactNode }) {
  return (
    <thead className="border-b border-divider bg-surface-subtle text-xs text-muted">
      <tr>{children}</tr>
    </thead>
  );
}

export function Th({ className = "", ...rest }: ThHTMLAttributes<HTMLTableCellElement>) {
  return (
    <th scope="col" className={`px-3 py-2 font-medium whitespace-nowrap ${className}`} {...rest} />
  );
}

export function Tr({ className = "", ...rest }: HTMLAttributes<HTMLTableRowElement>) {
  return (
    <tr
      className={`border-b border-divider last:border-b-0 hover:bg-surface-subtle ${className}`}
      {...rest}
    />
  );
}

export function Td({ className = "", ...rest }: TdHTMLAttributes<HTMLTableCellElement>) {
  return <td className={`h-row px-3 py-2 align-middle ${className}`} {...rest} />;
}
