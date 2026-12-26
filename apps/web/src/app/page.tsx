import Link from "next/link";
import {
  Shield,
  Sparkles,
  Network,
  GitBranch,
  MessageSquare,
  Check,
} from "lucide-react";
import { Button } from "@/components/ui/button";

/**
 * Marketing landing — Sprint 1+ entry point for unauthenticated visitors.
 *
 * The Sprint 0 placeholder was a single-page Hello World. This replaces it
 * with a marketing-style landing that funnels visitors into /signup (their
 * first action) and /login (existing accounts).
 */
export default function HomePage() {
  return (
    <main className="min-h-screen bg-background">
      {/* Top nav */}
      <header className="border-b">
        <div className="container flex h-14 items-center justify-between">
          <Link href="/" className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
              <Shield className="h-4 w-4" />
            </div>
            <span className="font-semibold">DocIntel</span>
          </Link>
          <div className="flex items-center gap-2">
            <Button asChild variant="ghost" size="sm">
              <Link href="/login">Sign in</Link>
            </Button>
            <Button asChild size="sm">
              <Link href="/signup">Get started</Link>
            </Button>
          </div>
        </div>
      </header>

      {/* Hero */}
      <section className="container py-20">
        <div className="mx-auto max-w-3xl text-center">
          <div className="mb-4 inline-flex items-center gap-2 rounded-full bg-primary/10 px-3 py-1 text-xs font-medium text-primary">
            <Sparkles className="h-3 w-3" /> Engineering knowledge, with citations
          </div>
          <h1 className="text-4xl font-bold tracking-tight sm:text-5xl md:text-6xl">
            The Knowledge Operating System
            <br />
            for Engineering Teams
          </h1>
          <p className="mt-6 text-lg text-muted-foreground">
            Connect your code, issues, docs, runbooks, and team chat. Ask a
            question; get a cited answer. Trust is the spine.
          </p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">
            <Button asChild size="lg">
              <Link href="/signup">Get started — free</Link>
            </Button>
            <Button asChild variant="outline" size="lg">
              <Link href="/login">Sign in</Link>
            </Button>
          </div>
        </div>
      </section>

      {/* Feature pillars */}
      <section className="container grid grid-cols-1 gap-6 border-t py-16 md:grid-cols-3">
        <FeatureCard
          icon={Network}
          title="Connect"
          description="Google Drive, GitHub, Slack, Jira, Confluence. Local files. Webhooks keep them in sync."
        />
        <FeatureCard
          icon={MessageSquare}
          title="Ask"
          description="Natural-language queries over your team's actual knowledge. Cited answers, no hallucinations."
        />
        <FeatureCard
          icon={GitBranch}
          title="Trust"
          description="Permissions enforced. Citations verifiable. Audit immutable. Deploy on your infra or ours."
        />
      </section>

      {/* Benefits */}
      <section className="container border-t py-16">
        <div className="mx-auto max-w-3xl">
          <h2 className="text-2xl font-bold">Built for engineering teams</h2>
          <ul className="mt-6 space-y-3">
            {[
              "Cited answers — every claim links to the source.",
              "Multi-tenant by default — row-level security on every query.",
              "Bring your own LLM — Anthropic, OpenAI, Cohere, or self-hosted.",
              "Open-source MCP server for custom integrations.",
              "Audit log you can verify — hash-chained, append-only.",
            ].map((b) => (
              <li key={b} className="flex items-start gap-2">
                <Check className="mt-1 h-4 w-4 shrink-0 text-emerald-500" />
                <span className="text-sm">{b}</span>
              </li>
            ))}
          </ul>
          <div className="mt-8 flex gap-3">
            <Button asChild>
              <Link href="/signup">Create your account</Link>
            </Button>
            <Button asChild variant="ghost">
              <Link href="/login">I already have one</Link>
            </Button>
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t">
        <div className="container flex h-14 items-center justify-between text-xs text-muted-foreground">
          <span>© {new Date().getFullYear()} DocIntel</span>
          <div className="flex gap-4">
            <Link href="/admin/health" className="hover:underline">
              Status
            </Link>
            <Link href="/login" className="hover:underline">
              Sign in
            </Link>
          </div>
        </div>
      </footer>
    </main>
  );
}

function FeatureCard({
  icon: Icon,
  title,
  description,
}: {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  description: string;
}) {
  return (
    <div className="space-y-2 rounded-lg border bg-card p-6">
      <div className="flex h-10 w-10 items-center justify-center rounded-md bg-primary/10 text-primary">
        <Icon className="h-5 w-5" />
      </div>
      <h3 className="text-lg font-semibold">{title}</h3>
      <p className="text-sm text-muted-foreground">{description}</p>
    </div>
  );
}