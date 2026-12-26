"use client";

import * as React from "react";
import Link from "next/link";
import { RefreshCw, Home, AlertTriangle } from "lucide-react";

/**
 * Route-group error boundary for the `(app)` segment. The root
 * `(app)/error.tsx` can be reached both at runtime and during
 * ``next build``'s static prerender of the underlying pages, so we
 * deliberately avoid any component that depends on React Context
 * (the shadcn/ui Button — which renders via @radix-ui Slot — pulls in
 * `useContext` and the prerender pass has no Providers above us).
 * Plain HTML keeps the prerender path happy.
 */
export default function RouteError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  React.useEffect(() => {
    // eslint-disable-next-line no-console
    console.error("App error boundary caught:", error);
  }, [error]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-4">
      <div className="mx-auto max-w-md text-center">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-lg bg-destructive text-destructive-foreground">
          <AlertTriangle className="h-6 w-6" />
        </div>
        <h1 className="mt-6 text-2xl font-bold">Something went wrong</h1>
        <p className="mt-2 text-muted-foreground">
          {error.message || "An unexpected error occurred."}
        </p>
        {error.digest ? (
          <p className="mt-1 text-xs text-muted-foreground">
            <code>{error.digest}</code>
          </p>
        ) : null}
        <div className="mt-6 flex justify-center gap-2">
          <button
            type="button"
            onClick={reset}
            className="inline-flex items-center justify-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground shadow-sm hover:bg-primary/90"
          >
            <RefreshCw className="h-4 w-4" /> Try again
          </button>
          <Link
            href="/"
            className="inline-flex items-center justify-center gap-2 rounded-md border bg-background px-4 py-2 text-sm font-medium hover:bg-accent"
          >
            <Home className="h-4 w-4" /> Home
          </Link>
        </div>
      </div>
    </main>
  );
}
