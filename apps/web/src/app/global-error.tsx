"use client";

import * as React from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";

/**
 * Top-level fallback rendered by Next when the root layout itself fails.
 * Per Next.js docs this MUST include <html><body>.
 */
export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="en">
      <body className="flex min-h-screen items-center justify-center bg-background p-4 font-sans antialiased">
        <div className="mx-auto max-w-md text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-lg bg-destructive text-destructive-foreground">
            <AlertTriangle className="h-6 w-6" />
          </div>
          <h1 className="mt-6 text-2xl font-bold">Application error</h1>
          <p className="mt-2 text-muted-foreground">
            {error.message || "An unrecoverable error occurred."}
          </p>
          <button
            type="button"
            onClick={reset}
            className="mt-6 inline-flex items-center gap-2 rounded-md border bg-card px-4 py-2 text-sm font-medium shadow-sm hover:bg-accent"
          >
            <RefreshCw className="h-4 w-4" /> Reload
          </button>
        </div>
      </body>
    </html>
  );
}
