"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  FileText,
  Upload,
  Search as SearchIcon,
  Filter,
  ChevronLeft,
  ChevronRight,
  Trash2,
  MoreVertical,
} from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import { useDocuments, useDeleteDocument } from "@/lib/hooks/use-documents";
import type { DocumentStatus } from "@/lib/hooks/use-documents";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Select,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import { EmptyState } from "@/components/ui/empty-state";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { getErrorMessage } from "@/lib/errors";
import { useToast } from "@/components/ui/toast";

const STATUSES: Array<{ value: DocumentStatus | "all"; label: string }> = [
  { value: "all", label: "All statuses" },
  { value: "pending_upload", label: "Pending upload" },
  { value: "queued", label: "Queued" },
  { value: "scanning", label: "Scanning" },
  { value: "metadata_extracted", label: "Metadata extracted" },
  { value: "ready", label: "Ready" },
  { value: "failed", label: "Failed" },
  { value: "quarantined", label: "Quarantined" },
];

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

export default function DocumentsPage() {
  const router = useRouter();
  const { currentWorkspace } = useAuth();
  const { toast } = useToast();
  const [search, setSearch] = React.useState("");
  const [statusFilter, setStatusFilter] = React.useState<DocumentStatus | "all">("all");
  const [cursor, setCursor] = React.useState<string | undefined>(undefined);
  const { data, isLoading, error } = useDocuments({
    workspace_id: currentWorkspace?.id,
    q: search || undefined,
    status: statusFilter === "all" ? undefined : statusFilter,
    cursor,
  });
  const deleteDoc = useDeleteDocument();

  const items = data?.items ?? [];

  async function onDelete(id: string, name: string) {
    if (!confirm(`Delete "${name}"? You can restore it within 30 days.`)) return;
    try {
      await deleteDoc.mutateAsync(id);
      toast({
        title: "Document deleted",
        description: name,
        variant: "success",
      });
    } catch (err) {
      toast({
        title: "Could not delete",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Documents</h1>
          <p className="text-muted-foreground">
            {currentWorkspace?.name ?? "No workspace selected"}
          </p>
        </div>
        <Button asChild>
          <Link href="/documents/upload">
            <Upload className="mr-2 h-4 w-4" /> Upload
          </Link>
        </Button>
      </div>

      <Card>
        <CardHeader>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <CardTitle className="text-base">All documents</CardTitle>
              <CardDescription>
                {isLoading
                  ? "Loading…"
                  : `${items.length} document${items.length === 1 ? "" : "s"}${data?.next_cursor ? "+" : ""}`}
              </CardDescription>
            </div>
            <div className="flex flex-col gap-2 sm:flex-row">
              <div className="relative">
                <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  placeholder="Search by name…"
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value);
                    setCursor(undefined);
                  }}
                  className="w-full pl-9 sm:w-64"
                />
              </div>
              <div className="flex items-center gap-2">
                <Filter className="h-4 w-4 text-muted-foreground" />
                <Select
                  value={statusFilter}
                  onValueChange={(v) => {
                    setStatusFilter(v as DocumentStatus | "all");
                    setCursor(undefined);
                  }}
                >
                  <SelectContent>
                    {STATUSES.map((s) => (
                      <SelectItem key={s.value} value={s.value}>
                        {s.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          {error ? (
            <Alert variant="destructive">
              <AlertTitle>Could not load documents</AlertTitle>
              <AlertDescription>
                {getErrorMessage(error)}
              </AlertDescription>
            </Alert>
          ) : isLoading ? (
            <div className="space-y-2">
              {Array.from({ length: 6 }).map((_, i) => (
                <Skeleton key={i} className="h-12 w-full" />
              ))}
            </div>
          ) : items.length === 0 ? (
            <EmptyState
              icon={<FileText className="h-8 w-8" />}
              title={
                search || statusFilter !== "all"
                  ? "No matching documents"
                  : "No documents yet"
              }
              description={
                search || statusFilter !== "all"
                  ? "Try clearing your filters or upload a new document."
                  : "Upload your first document to get started."
              }
              action={
                <Button asChild>
                  <Link href="/documents/upload">
                    <Upload className="mr-2 h-4 w-4" /> Upload document
                  </Link>
                </Button>
              }
            />
          ) : (
            <>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Name</TableHead>
                    <TableHead className="hidden sm:table-cell">Size</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead className="hidden md:table-cell">Created</TableHead>
                    <TableHead className="w-8" />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {items.map((d) => (
                    <TableRow
                      key={d.id}
                      className="cursor-pointer"
                      onClick={() => router.push(`/documents/${d.id}`)}
                    >
                      <TableCell>
                        <div className="flex items-center gap-2">
                          <FileText className="h-4 w-4 text-muted-foreground" />
                          <div className="min-w-0">
                            <div className="truncate font-medium">
                              {d.filename || d.title || "Untitled"}
                            </div>
                            <div className="truncate text-xs text-muted-foreground">
                              {d.mime_type ?? "—"}
                            </div>
                          </div>
                        </div>
                      </TableCell>
                      <TableCell className="hidden sm:table-cell">
                        {formatBytes(d.size_bytes)}
                      </TableCell>
                      <TableCell>
                        <Badge variant={statusVariant(d.status)}>{d.status}</Badge>
                      </TableCell>
                      <TableCell className="hidden md:table-cell text-muted-foreground">
                        {new Date(d.created_at).toLocaleDateString()}
                      </TableCell>
                      <TableCell onClick={(e) => e.stopPropagation()}>
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button variant="ghost" size="icon" aria-label="More">
                              <MoreVertical className="h-4 w-4" />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            <DropdownMenuItem
                              onClick={() => router.push(`/documents/${d.id}`)}
                            >
                              View details
                            </DropdownMenuItem>
                            <DropdownMenuItem
                              className="text-destructive focus:text-destructive"
                              onClick={() => onDelete(d.id, d.filename || d.title || "Untitled")}
                              disabled={deleteDoc.isPending}
                            >
                              <Trash2 className="mr-2 h-4 w-4" /> Delete
                            </DropdownMenuItem>
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              {data?.next_cursor ? (
                <div className="mt-4 flex items-center justify-end gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setCursor(data.next_cursor!)}
                    disabled={isLoading}
                  >
                    Next <ChevronRight className="ml-1 h-3 w-3" />
                  </Button>
                </div>
              ) : null}
              {cursor ? (
                <div className="mt-4 flex items-center justify-start gap-2">
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setCursor(undefined)}
                  >
                    <ChevronLeft className="mr-1 h-3 w-3" /> Back to first page
                  </Button>
                </div>
              ) : null}
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
