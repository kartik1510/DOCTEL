import Link from "next/link";
import { Shield, Home, ArrowLeft } from "lucide-react";

// Skip static prerender of the 404 page — the layout's providers
// require client context that's not available during build-time
// prerender, even with `dynamic = "force-dynamic"` on root layout.
// Plain HTML buttons avoid pulling in @radix-ui Slot (uses
// useContext) so the legacy pages-router /404 fallback doesn't choke
// during prerender.
export const dynamic = "force-dynamic";

export default function NotFound() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-4">
      <div className="mx-auto max-w-md text-center">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-lg bg-primary text-primary-foreground">
          <Shield className="h-6 w-6" />
        </div>
        <h1 className="mt-6 text-3xl font-bold">404</h1>
        <p className="mt-2 text-muted-foreground">
          We couldn&apos;t find that page. The link may be broken, or the page
          may have been moved.
        </p>
        <div className="mt-6 flex justify-center gap-2">
          <Link
            href="/"
            className="inline-flex items-center justify-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground shadow-sm hover:bg-primary/90"
          >
            <Home className="h-4 w-4" /> Home
          </Link>
          <Link
            href="/dashboard"
            className="inline-flex items-center justify-center gap-2 rounded-md border bg-background px-4 py-2 text-sm font-medium hover:bg-accent"
          >
            <ArrowLeft className="h-4 w-4" /> Dashboard
          </Link>
        </div>
      </div>
    </main>
  );
}
