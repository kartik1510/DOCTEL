"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  FileText,
  Search as SearchIcon,
  MessageSquare,
  Upload,
  FolderPlus,
  Plus,
  TrendingUp,
  Clock,
  Sparkles,
  ArrowRight,
} from "lucide-react";
import { useAuth, firstName } from "@/lib/auth-context";
import { useDocuments } from "@/lib/hooks/use-documents";
import { useCreateWorkspace } from "@/lib/hooks/use-orgs";
import { useDriveMetricsSummary } from "@/lib/hooks/use-connectors";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { PageSpinner } from "@/components/ui/spinner";
import { EmptyState } from "@/components/ui/empty-state";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { getErrorMessage } from "@/lib/errors";
import { useToast } from "@/components/ui/toast";

function statusColor(status: string): "default" | "secondary" | "success" | "warning" | "destructive" | "outline" {
  switch (status) {
    case "indexed":
      return "success";
    case "processing":
    case "uploading":
    case "pending":
      return "warning";
    case "failed":
      return "destructive";
    default:
      return "secondary";
  }
}

function formatBytes(n?: number | null) {
  if (!n) return "—";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(1)} GB`;
}

function formatDate(s: string) {
  const d = new Date(s);
  const now = new Date();
  const diff = (now.getTime() - d.getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  if (diff < 604800) return `${Math.floor(diff / 86400)}d ago`;
  return d.toLocaleDateString();
}

export default function DashboardPage() {
  const router = useRouter();
  const { user, org, currentWorkspace, refreshOrg } = useAuth();
  const { toast } = useToast();
  const [creatingWs, setCreatingWs] = React.useState(false);
  const createWorkspace = useCreateWorkspace(org?.id);
  const { data: docs, isLoading: loadingDocs, error: docsError } = useDocuments(
    { workspace_id: currentWorkspace?.id, limit: 8 },
  );
  const { data: driveMetrics } = useDriveMetricsSummary();

  const recentDocs = docs?.items?.slice(0, 6) ?? [];
  const readyCount = docs?.items?.filter((d) => d.status === "ready").length ?? 0;
  const processingCount =
    docs?.items?.filter((d) =>
      ["pending_upload", "queued", "scanning", "metadata_extracted"].includes(
        d.status,
      ),
    ).length ?? 0;

  async function bootstrapWorkspace() {
    if (!org) return;
    setCreatingWs(true);
    try {
      const ws = await createWorkspace.mutateAsync({
        name: "Default",
        slug: "default",
      });
      await refreshOrg();
      toast({
        title: "Workspace created",
        description: `${ws.name} is ready. You can now upload documents.`,
        variant: "success",
      });
    } catch (err) {
      toast({
        title: "Could not create workspace",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    } finally {
      setCreatingWs(false);
    }
  }

  if (!currentWorkspace) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">
            Welcome to {org?.name ?? "DocIntel"}
          </h1>
          <p className="text-muted-foreground">
            Let&apos;s get your first workspace set up.
          </p>
        </div>
        <Alert>
          <FolderPlus className="h-4 w-4" />
          <AlertTitle>Create your first workspace</AlertTitle>
          <AlertDescription>
            Workspaces group documents, search, and chat. You can have as many
            as you like (e.g. per team, per product).
          </AlertDescription>
        </Alert>
        <Card>
          <CardContent className="flex flex-col items-center justify-center gap-4 p-10 text-center">
            <div className="rounded-full bg-muted p-3">
              <FolderPlus className="h-6 w-6" />
            </div>
            <div>
              <h2 className="text-lg font-semibold">No workspace yet</h2>
              <p className="text-sm text-muted-foreground">
                Create a workspace to start uploading documents.
              </p>
            </div>
            <Button onClick={bootstrapWorkspace} disabled={creatingWs}>
              {creatingWs ? "Creating…" : "Create default workspace"}
            </Button>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Hero */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">
            {greeting()}, {firstName(user)}
          </h1>
          <p className="text-muted-foreground">
            {currentWorkspace.name} · {org?.name}
          </p>
        </div>
        <div className="flex gap-2">
          <Button asChild variant="outline">
            <Link href="/search">
              <SearchIcon className="mr-2 h-4 w-4" /> Search
            </Link>
          </Button>
          <Button asChild>
            <Link href="/chat">
              <MessageSquare className="mr-2 h-4 w-4" /> Ask
            </Link>
          </Button>
          <Button asChild>
            <Link href="/documents/upload">
              <Upload className="mr-2 h-4 w-4" /> Upload
            </Link>
          </Button>
        </div>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard
          icon={FileText}
          label="Ready"
          value={String(readyCount)}
          accent="text-emerald-600"
        />
        <StatCard
          icon={Clock}
          label="Processing"
          value={String(processingCount)}
          accent="text-amber-600"
        />
        <StatCard
          icon={TrendingUp}
          label="Total documents"
          value={String(docs?.items?.length ?? 0)}
          accent="text-primary"
        />
        <StatCard
          icon={Sparkles}
          label="Drive files"
          value={String(driveMetrics?.total_files ?? 0)}
          accent="text-indigo-600"
        />
      </div>

      {/* Quick actions */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Quick actions</CardTitle>
          <CardDescription>
            Get started with the most common tasks.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <ActionTile
              href="/documents/upload"
              icon={Upload}
              title="Upload documents"
              desc="PDF, DOCX, Markdown, code, and more."
            />
            <ActionTile
              href="/chat"
              icon={MessageSquare}
              title="Ask a question"
              desc="Get cited answers from your knowledge base."
            />
            <ActionTile
              href="/search"
              icon={SearchIcon}
              title="Search the corpus"
              desc="Hybrid retrieval across documents."
            />
            <ActionTile
              href="/connectors"
              icon={Plus}
              title="Connect a source"
              desc="Drive, GitHub, Slack, Jira, Confluence."
            />
          </div>
        </CardContent>
      </Card>

      {/* Recent documents */}
      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <div>
            <CardTitle className="text-base">Recent documents</CardTitle>
            <CardDescription>Latest activity in this workspace.</CardDescription>
          </div>
          <Button asChild variant="ghost" size="sm">
            <Link href="/documents">
              View all <ArrowRight className="ml-1 h-3 w-3" />
            </Link>
          </Button>
        </CardHeader>
        <CardContent>
          {loadingDocs ? (
            <div className="space-y-2">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-12 w-full" />
              ))}
            </div>
          ) : docsError ? (
            <Alert variant="destructive">
              <AlertTitle>Could not load documents</AlertTitle>
              <AlertDescription>
                {getErrorMessage(docsError)}
              </AlertDescription>
            </Alert>
          ) : recentDocs.length === 0 ? (
            <EmptyState
              icon={<FileText className="h-8 w-8" />}
              title="No documents yet"
              description="Upload your first document to start building your knowledge base."
              action={
                <Button asChild>
                  <Link href="/documents/upload">
                    <Upload className="mr-2 h-4 w-4" /> Upload document
                  </Link>
                </Button>
              }
            />
          ) : (
            <ul className="divide-y">
              {recentDocs.map((d) => (
                <li key={d.id} className="py-3">
                  <Link
                    href={`/documents/${d.id}`}
                    className="flex items-center justify-between gap-3 rounded-md hover:bg-muted/50"
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                      <div className="min-w-0">
                        <div className="truncate text-sm font-medium">
                          {d.filename || d.title || "Untitled"}
                        </div>
                        <div className="truncate text-xs text-muted-foreground">
                          {formatBytes(d.size_bytes)} · {formatDate(d.created_at)}
                        </div>
                      </div>
                    </div>
                    <Badge variant={statusColor(d.status)}>{d.status}</Badge>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function greeting() {
  const h = new Date().getHours();
  if (h < 5) return "Up late";
  if (h < 12) return "Good morning";
  if (h < 18) return "Good afternoon";
  return "Good evening";
}

function StatCard({
  icon: Icon,
  label,
  value,
  accent,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: string;
  accent?: string;
}) {
  return (
    <Card>
      <CardContent className="flex items-center justify-between p-4">
        <div>
          <div className="text-xs uppercase text-muted-foreground">{label}</div>
          <div className="text-2xl font-bold">{value}</div>
        </div>
        <Icon className={`h-6 w-6 ${accent ?? "text-muted-foreground"}`} />
      </CardContent>
    </Card>
  );
}

function ActionTile({
  href,
  icon: Icon,
  title,
  desc,
}: {
  href: string;
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  desc: string;
}) {
  return (
    <Link
      href={href}
      className="group flex flex-col gap-2 rounded-lg border p-4 transition-colors hover:border-primary hover:bg-primary/5"
    >
      <Icon className="h-5 w-5 text-primary" />
      <div>
        <div className="text-sm font-semibold">{title}</div>
        <div className="text-xs text-muted-foreground">{desc}</div>
      </div>
    </Link>
  );
}
