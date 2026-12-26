"use client";

import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * Lightweight toast system: programmatic API + portal-free toaster.
 * `toast({ title, description, variant })` enqueues a toast; auto-dismisses
 * after `duration` ms. Variants: "default" | "destructive" | "success".
 */
type ToastVariant = "default" | "destructive" | "success";

interface Toast {
  id: string;
  title?: string;
  description?: string;
  variant?: ToastVariant;
  duration?: number;
}

interface ToastContext {
  toast: (t: Omit<Toast, "id">) => void;
}

const Ctx = React.createContext<ToastContext | null>(null);

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = React.useState<Toast[]>([]);
  const toast = React.useCallback((t: Omit<Toast, "id">) => {
    const id = Math.random().toString(36).slice(2);
    const duration = t.duration ?? 4500;
    setToasts((prev) => [...prev, { id, ...t }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((x) => x.id !== id));
    }, duration);
  }, []);
  return (
    <Ctx.Provider value={{ toast }}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-full max-w-sm flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={cn(
              "pointer-events-auto rounded-md border bg-background p-4 shadow-lg",
              t.variant === "destructive" && "border-destructive bg-destructive/10",
              t.variant === "success" && "border-emerald-500/40 bg-emerald-500/10",
            )}
            role="status"
          >
            {t.title && (
              <div className="text-sm font-semibold">{t.title}</div>
            )}
            {t.description && (
              <div className="mt-1 text-sm text-muted-foreground">
                {t.description}
              </div>
            )}
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export function useToast() {
  const ctx = React.useContext(Ctx);
  if (!ctx) throw new Error("useToast must be used inside <ToastProvider>");
  return ctx;
}