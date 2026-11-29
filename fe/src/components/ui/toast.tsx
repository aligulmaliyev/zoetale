"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { FOCUS_RING } from "@/components/ui/button";
import { Icon, type IconName } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";

export type ToastTone = "info" | "success" | "warning" | "error";

export interface ToastInput {
  id?: string;
  tone: ToastTone;
  message: string;
  title?: string;
  /** Milliseconds before automatic dismissal. Use 0 to keep a toast until dismissed. */
  duration?: number;
}

interface ToastRecord extends ToastInput {
  id: string;
}

interface ToastContextValue {
  showToast: (input: ToastInput) => string;
  dismissToast: (id: string) => void;
}

const ToastContext = createContext<ToastContextValue>({
  showToast: () => "",
  dismissToast: () => {},
});

const TONE_CLASSES: Record<ToastTone, string> = {
  info: "border-info/30 bg-info-surface text-info-strong",
  success: "border-success/30 bg-success-surface text-success-strong",
  warning: "border-accent/30 bg-accent-surface text-accent-foreground",
  error: "border-danger/30 bg-danger-surface text-danger-strong",
};

const TONE_ICONS: Record<ToastTone, IconName> = {
  info: "info",
  success: "checkCircle",
  warning: "alert",
  error: "alert",
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const messages = useMessages();
  const [toasts, setToasts] = useState<ToastRecord[]>([]);
  const nextId = useRef(0);

  const dismissToast = useCallback((id: string) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);

  const showToast = useCallback((input: ToastInput) => {
    const id = input.id ?? `toast-${nextId.current++}`;
    setToasts((current) => {
      const next = { ...input, id };
      const existing = current.findIndex((toast) => toast.id === id);
      if (existing === -1) {
        return [...current, next];
      }
      return current.map((toast, index) => (index === existing ? next : toast));
    });
    return id;
  }, []);

  return (
    <ToastContext.Provider value={{ showToast, dismissToast }}>
      {children}
      <div
        role="region"
        aria-label={messages.common.notifications}
        className="pointer-events-none fixed inset-x-4 bottom-4 z-50 flex flex-col items-stretch gap-2 sm:left-auto sm:w-96"
      >
        {toasts.map((toast) => (
          <ToastItem key={toast.id} toast={toast} onDismiss={dismissToast} />
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  return useContext(ToastContext);
}

function ToastItem({ toast, onDismiss }: { toast: ToastRecord; onDismiss: (id: string) => void }) {
  const messages = useMessages();

  useEffect(() => {
    if (!toast.duration || toast.duration <= 0) {
      return;
    }
    const timer = window.setTimeout(() => onDismiss(toast.id), toast.duration);
    return () => window.clearTimeout(timer);
  }, [onDismiss, toast.duration, toast.id]);

  return (
    <div
      role={toast.tone === "error" ? "alert" : "status"}
      className={`pointer-events-auto flex items-start gap-3 rounded-card border p-4 text-sm shadow-high motion-safe:animate-rise ${TONE_CLASSES[toast.tone]}`}
    >
      <Icon name={TONE_ICONS[toast.tone]} className="mt-0.5 size-4" />
      <div className="min-w-0 flex-1">
        {toast.title && <p className="font-semibold">{toast.title}</p>}
        <p className={toast.title ? "mt-1" : ""}>{toast.message}</p>
      </div>
      <button
        type="button"
        onClick={() => onDismiss(toast.id)}
        aria-label={messages.common.dismiss}
        className={`-m-1 shrink-0 rounded-control p-1 opacity-70 hover:opacity-100 ${FOCUS_RING}`}
      >
        <Icon name="close" className="size-4" />
      </button>
    </div>
  );
}
