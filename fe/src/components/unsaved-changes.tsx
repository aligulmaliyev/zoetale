"use client";

import Link from "next/link";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react";

import { useMessages } from "@/i18n/locale-provider";

interface UnsavedChangesContextValue {
  setHasUnsavedChanges: (hasUnsavedChanges: boolean) => void;
  /** True when it is fine to leave: nothing unsaved, or the user confirmed. */
  confirmLeave: () => boolean;
}

const UnsavedChangesContext = createContext<UnsavedChangesContextValue | null>(null);

/**
 * Warns before leaving while a page reports unsaved edits: on reload / tab close
 * (`beforeunload`) and on in-app navigation through `GuardedLink`.
 */
export function UnsavedChangesProvider({ children }: { children: ReactNode }) {
  const messages = useMessages();
  const [hasUnsavedChanges, setHasUnsavedChanges] = useState(false);

  useEffect(() => {
    if (!hasUnsavedChanges) {
      return;
    }
    function handleBeforeUnload(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = "";
    }
    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, [hasUnsavedChanges]);

  const confirmLeave = useCallback(
    () => !hasUnsavedChanges || window.confirm(messages.project.unsavedConfirm),
    [hasUnsavedChanges, messages],
  );

  const value = useMemo(() => ({ setHasUnsavedChanges, confirmLeave }), [confirmLeave]);
  return <UnsavedChangesContext value={value}>{children}</UnsavedChangesContext>;
}

/** A page calls this with its current dirty state; it resets when the page unmounts. */
export function useReportUnsavedChanges(hasUnsavedChanges: boolean) {
  const context = useContext(UnsavedChangesContext);
  const setHasUnsavedChanges = context?.setHasUnsavedChanges;
  useEffect(() => {
    setHasUnsavedChanges?.(hasUnsavedChanges);
  }, [setHasUnsavedChanges, hasUnsavedChanges]);
  useEffect(() => () => setHasUnsavedChanges?.(false), [setHasUnsavedChanges]);
}

/** The same check for navigation that is not a link (e.g. the command palette). */
export function useConfirmLeave(): () => boolean {
  const context = useContext(UnsavedChangesContext);
  return context?.confirmLeave ?? (() => true);
}

/** `next/link` that asks for confirmation before leaving unsaved edits. */
export function GuardedLink({ onNavigate, ...rest }: ComponentProps<typeof Link>) {
  const context = useContext(UnsavedChangesContext);
  return (
    <Link
      {...rest}
      onNavigate={(event) => {
        if (context && !context.confirmLeave()) {
          event.preventDefault();
          return;
        }
        onNavigate?.(event);
      }}
    />
  );
}
