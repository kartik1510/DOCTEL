"use client";

import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import {
  FileText,
  ArrowLeft,
  RefreshCw,
  Trash2,
  Download,
  History,
  Activity,
  FileSearch,
  AlertCircle,
  ExternalLink,
  Loader2,
} from "lucide-react";
import {
  useDocument,
  useDocumentVersions,
  useDocumentStatus,
  useReindexDocument,
  useDeleteDocument,
  useUpdateDocument,
} from "@/lib/hooks/use-documents";
import { useProcessingStatus } from "@/lib/hooks/use-misc";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { useToast } from "@/components/ui/toast";
import { getErrorMessage } from "@/lib/errors";

function statusVariant(status: string) {
  switch (status) {
    case "ready":
      return "success" as const;
    case "pending_upload":
    case "queued":
    case "scanning":
    case "metadata_extracted":
      return "warning" as const;
    case "failed":
    case "quarantined":
      return "destructive" as const;
    default:
      return "secondary" as const;
  }
}

function formatBytes(n?: number | null) {
  if (!n) return "—";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(1)} GB`;
}

export default function DocumentDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const id = params.id;
  const { toast } = useToast();
  const { data: doc, isLoading, error } = useDocument(id);
  const { data: versions } = useDocumentVersions(id);
  const { data: status } = useDocumentStatus(id);
  const { data: processing } = useProcessingStatus(id);
  const reindex = useReindexDocument();
  const deleteDoc = useDeleteDocument();
  const updateDoc = useUpdateDocument();
  const [name, setName] = React.useState("");

  React.useEffect(() => {
    if (doc?.title && !name) setName(doc.title);
  }, [doc, name]);

  async function onSave() {
    if (!doc || name === (doc.title ?? "")) return;
    try {
      await updateDoc.mutateAsync({ id: doc.id, title: name });
      toast({
        title: "Saved",
        description: "Document name updated.",
        variant: "success",
      });
    } catch (err) {
      toast({
        title: "Could not save",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  async function onReindex() {
    if (!doc) return;
    try {
      await reindex.mutateAsync(doc.id);
      toast({
        title: "Reindex started",
        description: "This may take a few minutes.",
      });
    } catch (err) {
      toast({
        title: "Could not reindex",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  async function onDelete() {
    if (!doc) return;
    if (!confirm(`Delete "${doc.filename || doc.title || "Untitled"}"? You can restore it within 30 days.`))
      return;
    try {
      await deleteDoc.mutateAsync(doc.id);
      toast({ title: "Deleted", variant: "success" });
      router.push("/documents");
    } catch (err) {
      toast({
        title: "Could not delete",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  if (isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-32 w-full" />
      </div>
    );
  }

  if (error || !doc) {
    return (
      <div className="space-y-4">
        <Button asChild variant="ghost" size="sm">
          <Link href="/documents">
            <ArrowLeft className="mr-2 h-3 w-3" /> Back to documents
          </Link>
        </Button>
        <Alert variant="destructive">
          <AlertCircle className="h-4 w-4" />
          <AlertTitle>Could not load document</AlertTitle>
          <AlertDescription>
            {getErrorMessage(error)}
          </AlertDescription>
        </Alert>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 flex-1 space-y-1">
          <Button asChild variant="ghost" size="sm" className="-ml-2">
            <Link href="/documents">
              <ArrowLeft className="mr-2 h-3 w-3" /> Documents
            </Link>
          </Button>
          <div className="flex items-center gap-2">
            <FileText className="h-5 w-5 text-muted-foreground" />
            <h1 className="truncate text-2xl font-bold">
              {doc.filename || doc.title || "Untitled"}
            </h1>
            <Badge variant={statusVariant(doc.status)}>{doc.status}</Badge>
          </div>
          <p className="text-sm text-muted-foreground">
            {doc.mime_type ?? "—"} · {formatBytes(doc.size_bytes)} · ID{" "}
            <code className="text-xs">{doc.id}</code>
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" onClick={onReindex} disabled={reindex.isPending}>
            {reindex.isPending ? (
              <Loader2 className="mr-2 h-3 w-3 animate-spin" />
            ) : (
              <RefreshCw className="mr-2 h-3 w-3" />
            )}
            Reindex
          </Button>
          {doc.download_url ? (
            <Button variant="outline" size="sm" asChild>
              <a
                href={doc.download_url}
                target="_blank"
                rel="noopener noreferrer"
              >
                <Download className="mr-2 h-3 w-3" /> Download
                <ExternalLink className="ml-1 h-3 w-3" />
              </a>
            </Button>
          ) : null}
          <Button
            variant="outline"
            size="sm"
            onClick={onDelete}
            disabled={deleteDoc.isPending}
            className="text-destructive"
          >
            <Trash2 className="mr-2 h-3 w-3" /> Delete
          </Button>
        </div>
      </div>

      <Tabs defaultValue="overview">
        <TabsList>
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="processing">Processing</TabsTrigger>
          <TabsTrigger value="versions">Versions</TabsTrigger>
        </TabsList>

        <TabsContent value="overview">
          <div className="grid gap-4 md:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Properties</CardTitle>
                <CardDescription>Metadata about this document.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="space-y-1.5">
                  <Label htmlFor="name">Name</Label>
                  <Input
                    id="name"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    onBlur={onSave}
                  />
                </div>
                <DetailRow label="ID" value={doc.id} mono />
                <DetailRow label="Status" value={doc.status} />
                {doc.error_reason ? (
                  <DetailRow
                    label="Detail"
                    value={doc.error_reason}
                    mono
                  />
                ) : null}
                <DetailRow label="Workspace" value={doc.workspace_id ?? "—"} mono />
                <DetailRow
                  label="Folder"
                  value={doc.folder_id ?? "—"}
                  mono
                />
                <DetailRow label="Source" value={doc.source_type ?? "—"} />
                <DetailRow
                  label="Created"
                  value={new Date(doc.created_at).toLocaleString()}
                />
                <DetailRow
                  label="Updated"
                  value={new Date(doc.updated_at).toLocaleString()}
                />
                <DetailRow label="Size" value={formatBytes(doc.size_bytes)} />
                <DetailRow
                  label="Version"
                  value={doc.current_version_id ? "Current" : "—"}
                />
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Indexing</CardTitle>
                <CardDescription>Status of the retrieval index.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                {status ? (
                  <>
                    <DetailRow label="Status" value={status.current_status} />
                    {status.history[0]?.reason ? (
                      <DetailRow label="Detail" value={status.history[0].reason} />
                    ) : null}
                  </>
                ) : (
                  <div className="flex items-center gap-2 text-sm text-muted-foreground">
                    <Spinner size={14} /> Loading…
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
        </TabsContent>

        <TabsContent value="processing">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Processing pipeline</CardTitle>
              <CardDescription>
                Stage-by-stage status of the document processing pipeline.
              </CardDescription>
            </CardHeader>
            <CardContent>
              {processing ? (
                <div className="space-y-3">
                  <DetailRow label="Status" value={processing.document_status} />
                  {processing.processing_jobs.length > 0 ? (
                    <div className="space-y-2">
                      {processing.processing_jobs.map((job) => (
                        <div
                          key={job.job_id}
                          className="rounded-md border p-3 text-sm"
                        >
                          <div className="flex items-center justify-between gap-3">
                            <span className="font-medium">{job.job_type}</span>
                            <Badge variant={statusVariant(job.status)}>
                              {job.status}
                            </Badge>
                          </div>
                          {job.last_error ? (
                            <p className="mt-2 text-destructive">{job.last_error}</p>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  ) : null}
                  {processing.processing_jobs.find((job) => job.last_error) ? (
                    <Alert variant="destructive">
                      <AlertCircle className="h-4 w-4" />
                      <AlertTitle>Processing error</AlertTitle>
                      <AlertDescription>
                        {
                          processing.processing_jobs.find((job) => job.last_error)
                            ?.last_error
                        }
                      </AlertDescription>
                    </Alert>
                  ) : null}
                </div>
              ) : (
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Activity className="h-4 w-4 animate-pulse" /> Live monitoring…
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="versions">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Version history</CardTitle>
              <CardDescription>
                All revisions of this document. Re-uploads create new versions.
              </CardDescription>
            </CardHeader>
            <CardContent>
              {!versions || versions.length === 0 ? (
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <History className="h-4 w-4" /> No previous versions.
                </div>
              ) : (
                <ul className="divide-y">
                  {versions.map((v) => (
                    <li
                      key={v.id}
                      className="flex items-center justify-between py-2"
                    >
                      <div className="flex items-center gap-2">
                        <FileSearch className="h-4 w-4 text-muted-foreground" />
                        <div>
                          <div className="text-sm font-medium">
                            v{v.version}
                          </div>
                          <div className="text-xs text-muted-foreground">
                            {new Date(v.created_at).toLocaleString()} ·{" "}
                            {formatBytes(v.size_bytes)}
                          </div>
                        </div>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}

function DetailRow({
  label,
  value,
  mono,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div className="flex items-center justify-between gap-2 text-sm">
      <span className="text-muted-foreground">{label}</span>
      <span className={mono ? "font-mono text-xs" : "font-medium"}>{value}</span>
    </div>
  );
}
