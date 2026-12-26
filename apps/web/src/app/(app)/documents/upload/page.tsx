"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Upload,
  File as FileIcon,
  X,
  CheckCircle2,
  AlertCircle,
  Loader2,
  FolderPlus,
} from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import { useUploadDocument } from "@/lib/hooks/use-documents";
import { useSupportedFormats } from "@/lib/hooks/use-misc";
import { useCreateWorkspace } from "@/lib/hooks/use-orgs";
import { useFolders, useCreateFolder } from "@/lib/hooks/use-orgs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Progress } from "@/components/ui/progress-shim";
import { useToast } from "@/components/ui/toast";
import { getErrorMessage } from "@/lib/errors";

interface FileEntry {
  file: File;
  status: "pending" | "uploading" | "done" | "error";
  progress: number;
  error?: string;
  documentId?: string;
}

export default function UploadPage() {
  const router = useRouter();
  const { currentWorkspace, org, refreshOrg } = useAuth();
  const { toast } = useToast();
  const upload = useUploadDocument();
  const createWorkspace = useCreateWorkspace(org?.id);
  const { data: folders } = useFolders(currentWorkspace?.id);
  const createFolder = useCreateFolder(currentWorkspace?.id);
  const { data: supported } = useSupportedFormats();
  const [files, setFiles] = React.useState<FileEntry[]>([]);
  const [folderId, setFolderId] = React.useState<string | undefined>(undefined);
  const [dragOver, setDragOver] = React.useState(false);
  const [creatingWs, setCreatingWs] = React.useState(false);
  const inputRef = React.useRef<HTMLInputElement>(null);

  if (!currentWorkspace) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-bold tracking-tight">Upload documents</h1>
        <Alert>
          <FolderPlus className="h-4 w-4" />
          <AlertTitle>You need a workspace first</AlertTitle>
          <AlertDescription>
            Create one from the dashboard, or click below.
          </AlertDescription>
        </Alert>
        <Button
          onClick={async () => {
            if (!org) return;
            setCreatingWs(true);
            try {
              await createWorkspace.mutateAsync({ name: "Default", slug: "default" });
              await refreshOrg();
            } finally {
              setCreatingWs(false);
            }
          }}
          disabled={creatingWs}
        >
          {creatingWs ? "Creating…" : "Create default workspace"}
        </Button>
      </div>
    );
  }

  function addFiles(list: FileList | File[]) {
    const allowed = supported?.mime_types ?? null;
    const exts = supported?.extensions ?? null;
    const next: FileEntry[] = [];
    for (const f of Array.from(list)) {
      const ok =
        !allowed ||
        allowed.includes(f.type) ||
        (exts && exts.some((e) => f.name.toLowerCase().endsWith(e.toLowerCase())));
      if (!ok) {
        toast({
          title: "Unsupported file type",
          description: `${f.name} is not in the list of supported formats.`,
          variant: "destructive",
        });
        continue;
      }
      next.push({ file: f, status: "pending", progress: 0 });
    }
    setFiles((prev) => [...prev, ...next]);
  }

  function removeFile(idx: number) {
    setFiles((prev) => prev.filter((_, i) => i !== idx));
  }

  async function startUploads() {
    if (!currentWorkspace) return;
    let successCount = 0;
    for (let i = 0; i < files.length; i++) {
      const entry = files[i];
      if (!entry || entry.status !== "pending") continue;
      setFiles((prev) =>
        prev.map((f, idx) => (idx === i ? { ...f, status: "uploading" } : f)),
      );
      try {
        const result = await upload.mutateAsync({
          file: entry.file,
          workspace_id: currentWorkspace.id,
          folder_id: folderId,
          onProgress: (pct) => {
            setFiles((prev) =>
              prev.map((f, idx) => (idx === i ? { ...f, progress: pct } : f)),
            );
          },
        });
        successCount += 1;
        setFiles((prev) =>
          prev.map((f, idx) =>
            idx === i
              ? { ...f, status: "done", progress: 100, documentId: result.document_id }
              : f,
          ),
        );
      } catch (err) {
        setFiles((prev) =>
          prev.map((f, idx) =>
            idx === i
              ? {
                  ...f,
                  status: "error",
                  error: getErrorMessage(err),
                }
              : f,
          ),
        );
      }
    }
    if (successCount > 0) {
      toast({
        title: "Upload complete",
        description: `${successCount} document${successCount === 1 ? "" : "s"} uploaded.`,
        variant: "success",
      });
      router.push("/documents");
    }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Upload documents</h1>
        <p className="text-muted-foreground">
          Drop files into the area below. They&apos;ll be parsed, chunked, and
          indexed automatically.
        </p>
      </div>

      <Card>
        <CardContent className="p-6">
          <div
            className={`flex min-h-[200px] cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed p-8 text-center transition-colors ${
              dragOver
                ? "border-primary bg-primary/5"
                : "border-muted-foreground/25 hover:border-muted-foreground/50"
            }`}
            onClick={() => inputRef.current?.click()}
            onDragOver={(e) => {
              e.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragOver(false);
              if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
            }}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") inputRef.current?.click();
            }}
            aria-label="Drop files or click to browse"
          >
            <Upload className="h-8 w-8 text-muted-foreground" />
            <div>
              <div className="text-sm font-medium">
                Drop files here or click to browse
              </div>
              <div className="text-xs text-muted-foreground">
                {supported
                  ? `Supports: ${supported.extensions?.slice(0, 8).join(", ")}${
                      (supported.extensions?.length ?? 0) > 8 ? "…" : ""
                    }`
                  : "PDF, DOCX, Markdown, code, and more"}
              </div>
            </div>
            <input
              ref={inputRef}
              type="file"
              multiple
              hidden
              onChange={(e) => {
                if (e.target.files) addFiles(e.target.files);
                e.target.value = "";
              }}
            />
          </div>

          {files.length > 0 ? (
            <div className="mt-6 space-y-2">
              <div className="text-sm font-medium">Queue</div>
              <ul className="divide-y rounded-md border">
                {files.map((entry, i) => (
                  <li
                    key={`${entry.file.name}-${i}`}
                    className="flex items-center gap-3 p-3"
                  >
                    <FileIcon className="h-4 w-4 text-muted-foreground" />
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-sm font-medium">
                        {entry.file.name}
                      </div>
                      <div className="text-xs text-muted-foreground">
                        {(entry.file.size / 1024).toFixed(1)} KB
                      </div>
                      {entry.status === "uploading" ? (
                        <Progress
                          value={entry.progress}
                          className="mt-1 h-1"
                        />
                      ) : null}
                    </div>
                    <div className="flex items-center gap-2">
                      {entry.status === "done" ? (
                        <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                      ) : entry.status === "error" ? (
                        <AlertCircle className="h-4 w-4 text-destructive" />
                      ) : entry.status === "uploading" ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : null}
                      {entry.status === "pending" ? (
                        <Button
                          variant="ghost"
                          size="icon"
                          onClick={() => removeFile(i)}
                          aria-label="Remove"
                        >
                          <X className="h-4 w-4" />
                        </Button>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          <div className="mt-6 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="text-xs text-muted-foreground">
              {files.length === 0
                ? "No files queued."
                : `${files.length} file${files.length === 1 ? "" : "s"} queued.`}
            </div>
            <div className="flex gap-2">
              <Button asChild variant="ghost">
                <Link href="/documents">Cancel</Link>
              </Button>
              <Button
                onClick={startUploads}
                disabled={files.length === 0 || upload.isPending}
              >
                {upload.isPending ? (
                  <>
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Uploading…
                  </>
                ) : (
                  <>
                    <Upload className="mr-2 h-4 w-4" /> Upload
                  </>
                )}
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
