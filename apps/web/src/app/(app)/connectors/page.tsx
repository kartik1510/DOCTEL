"use client";

import * as React from "react";
import {
  Plug,
  RefreshCw,
  Plus,
  Trash2,
  ExternalLink,
  CheckCircle2,
  AlertCircle,
  XCircle,
  Loader2,
  FileText,
  Folder,
  Activity,
  Cloud,
  Database,
} from "lucide-react";
import {
  useDrives,
  useDriveConnections,
  useDriveFolders,
  useDriveMetricsSummary,
  useSyncHistory,
  useTriggerSync,
  useDisconnectDrive,
  useGetOAuthUrl,
  useConnectDrive,
  useAddDriveFolder,
  useRemoveDriveFolder,
  stashPendingOAuth,
  clearPendingOAuth,
  SUPPORTED_CONNECTORS,
} from "@/lib/hooks/use-connectors";
import type { Drive, DriveFolder, SyncHistory } from "@/lib/hooks/use-connectors";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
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
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { useToast } from "@/components/ui/toast";
import { getErrorMessage } from "@/lib/errors";

function statusVariant(status: string) {
  switch (status) {
    case "active":
    case "connected":
    case "completed":
      return "success" as const;
    case "syncing":
    case "pending":
      return "warning" as const;
    case "failed":
    case "disconnected":
      return "destructive" as const;
    default:
      return "secondary" as const;
  }
}

export default function ConnectorsPage() {
  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Connectors</h1>
          <p className="text-muted-foreground">
            Sync external sources into your DocIntel knowledge base.
          </p>
        </div>
      </div>

      <Tabs defaultValue="overview">
        <TabsList>
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="drives">Drives</TabsTrigger>
          <TabsTrigger value="sync">Sync history</TabsTrigger>
        </TabsList>

        <TabsContent value="overview" className="space-y-6">
          <StatsRow />
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Available connectors</CardTitle>
              <CardDescription>
                Connect external sources to keep DocIntel up to date.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {SUPPORTED_CONNECTORS.map((c) => (
                  <Card key={c.key} className="border-dashed">
                    <CardContent className="space-y-3 p-4">
                      <div className="flex items-start justify-between gap-2">
                        <div className="text-3xl" aria-hidden>
                          {c.icon}
                        </div>
                        {c.available ? (
                          <Badge variant="success">Available</Badge>
                        ) : (
                          <Badge variant="secondary">Coming soon</Badge>
                        )}
                      </div>
                      <div>
                        <div className="font-semibold">{c.name}</div>
                        <div className="text-xs text-muted-foreground">
                          {c.description}
                        </div>
                      </div>
                      {c.available ? (
                        <ConnectDriveButton />
                      ) : (
                        <Button variant="outline" size="sm" disabled>
                          Coming soon
                        </Button>
                      )}
                    </CardContent>
                  </Card>
                ))}
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="drives" className="space-y-4">
          <ConnectionsPanel />
          <DrivesList />
        </TabsContent>

        <TabsContent value="sync" className="space-y-4">
          <SyncHistoryList />
        </TabsContent>
      </Tabs>
    </div>
  );
}

function StatsRow() {
  const { data: metrics, isLoading } = useDriveMetricsSummary();
  return (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
      <Stat icon={Cloud} label="Drives" value={String(metrics?.total_drives ?? 0)} />
      <Stat icon={FileText} label="Files" value={String(metrics?.total_files ?? 0)} />
      <Stat icon={Folder} label="Folders" value={String(metrics?.total_folders ?? 0)} />
      <Stat
        icon={Database}
        label="Last sync"
        value={
          metrics?.last_sync_at
            ? new Date(metrics.last_sync_at).toLocaleDateString()
            : "—"
        }
      />
      {isLoading ? (
        <div className="col-span-full">
          <Skeleton className="h-4 w-full" />
        </div>
      ) : null}
    </div>
  );
}

function Stat({
  icon: Icon,
  label,
  value,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: string;
}) {
  return (
    <Card>
      <CardContent className="flex items-center justify-between p-4">
        <div>
          <div className="text-xs uppercase text-muted-foreground">{label}</div>
          <div className="text-2xl font-bold">{value}</div>
        </div>
        <Icon className="h-6 w-6 text-muted-foreground" />
      </CardContent>
    </Card>
  );
}

function ConnectDriveButton() {
  const [open, setOpen] = React.useState(false);
  const { toast } = useToast();
  const getUrl = useGetOAuthUrl();

  async function start() {
    try {
      const res = await getUrl.mutateAsync();
      // Stash the freshly-issued ``state`` token so the callback page
      // can confirm the redirect is the same flow we started. Google
      // will echo it back unchanged on the redirect.
      stashPendingOAuth({ state: res.state, returnTo: "/connectors?tab=drives" });
      // Real round-trip: send the browser to Google. The callback
      // page at /googledrive/callback handles the response.
      window.location.assign(res.oauth_url);
    } catch (err) {
      toast({
        title: "Could not start OAuth",
        description: getErrorMessage(err),
        variant: "destructive",
      });
      clearPendingOAuth();
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm">
          <Plus className="mr-2 h-3 w-3" /> Connect
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Connect Google Drive</DialogTitle>
          <DialogDescription>
            DocIntel will request read-only access to your Drive. You will
            be sent to Google to grant consent, then returned here to pick
            which Drive to track.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <Button
            variant="outline"
            onClick={start}
            disabled={getUrl.isPending}
            className="w-full"
          >
            {getUrl.isPending ? (
              <Loader2 className="mr-2 h-3 w-3 animate-spin" />
            ) : (
              <ExternalLink className="mr-2 h-3 w-3" />
            )}
            Authorize with Google
          </Button>
          <p className="text-xs text-muted-foreground">
            After Google redirects back, the connection lands in your
            account and you can choose a Drive from the Drives tab.
          </p>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => setOpen(false)}>
            Cancel
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/**
 * Lightweight sub-form shown next to a connection so the user can pick
 * which Drive to track. The OAuth flow creates a *connection*, not a
 * tracked Drive — the canonical schema
 * (``GoogleDriveCreate``) requires a ``connection_id`` plus the Google-
 * side ``google_drive_id`` to register one.
 */
function ConnectExistingDriveForm({ connectionId }: { connectionId: string }) {
  const { toast } = useToast();
  const connect = useConnectDrive();
  const [googleDriveId, setGoogleDriveId] = React.useState("");
  const [driveName, setDriveName] = React.useState("");
  const [driveType, setDriveType] = React.useState<"my_drive" | "shared_drive">(
    "my_drive",
  );

  async function submit() {
    try {
      const drive = await connect.mutateAsync({
        connection_id: connectionId,
        google_drive_id: googleDriveId.trim(),
        drive_name: driveName.trim() || googleDriveId.trim(),
        drive_type: driveType,
      });
      toast({
        title: "Drive connected",
        description: drive.name,
        variant: "success",
      });
      setGoogleDriveId("");
      setDriveName("");
    } catch (err) {
      toast({
        title: "Could not connect drive",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm">Track a new Drive</CardTitle>
        <CardDescription>
          Provide the Google Drive ID and a display name. For My Drive
          the ID is usually <code>root</code>.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Input
            value={googleDriveId}
            onChange={(e) => setGoogleDriveId(e.target.value)}
            placeholder="Google Drive ID"
          />
          <Input
            value={driveName}
            onChange={(e) => setDriveName(e.target.value)}
            placeholder="Display name"
          />
          <select
            className="h-9 rounded-md border bg-background px-2 text-sm"
            value={driveType}
            onChange={(e) =>
              setDriveType(e.target.value as "my_drive" | "shared_drive")
            }
          >
            <option value="my_drive">My Drive</option>
            <option value="shared_drive">Shared Drive</option>
          </select>
        </div>
        <Button
          onClick={submit}
          disabled={!googleDriveId.trim() || connect.isPending}
          className="w-full"
        >
          {connect.isPending ? (
            <Loader2 className="mr-2 h-3 w-3 animate-spin" />
          ) : (
            <Plus className="mr-2 h-3 w-3" />
          )}
          Track Drive
        </Button>
      </CardContent>
    </Card>
  );
}

function ConnectionsPanel() {
  const { data: connections, isLoading, error } = useDriveConnections();
  if (error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Could not load connections</AlertTitle>
        <AlertDescription>{getErrorMessage(error)}</AlertDescription>
      </Alert>
    );
  }
  if (isLoading) {
    return <Skeleton className="h-16 w-full" />;
  }
  const items = connections ?? [];
  if (items.length === 0) {
    return null; // No connection yet — the Overview tab surfaces the CTA.
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm">Connected Google accounts</CardTitle>
        <CardDescription>
          Use one of these connections to register a Drive for sync.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {items.map((c) => (
          <ConnectExistingDriveForm key={c.id} connectionId={c.id} />
        ))}
      </CardContent>
    </Card>
  );
}

function DrivesList() {
  const { data: drives, isLoading, error } = useDrives();
  const disconnect = useDisconnectDrive();
  const { toast } = useToast();
  const [selected, setSelected] = React.useState<Drive | null>(null);

  async function onDisconnect(d: Drive) {
    if (!confirm(`Disconnect "${d.name}"?`)) return;
    try {
      await disconnect.mutateAsync(d.id);
      toast({ title: "Disconnected", variant: "success" });
      if (selected?.id === d.id) setSelected(null);
    } catch (err) {
      toast({
        title: "Could not disconnect",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Could not load drives</AlertTitle>
        <AlertDescription>
          {getErrorMessage(error)}
        </AlertDescription>
      </Alert>
    );
  }

  if (isLoading) {
    return (
      <div className="space-y-2">
        {Array.from({ length: 3 }).map((_, i) => (
          <Skeleton key={i} className="h-16 w-full" />
        ))}
      </div>
    );
  }

  if (!drives || drives.length === 0) {
    return (
      <Card>
        <CardContent className="flex flex-col items-center gap-3 py-10 text-center">
          <Plug className="h-8 w-8 text-muted-foreground" />
          <div>
            <h3 className="font-semibold">No drives connected</h3>
            <p className="text-sm text-muted-foreground">
              Connect a Google Drive from the Overview tab to get started.
            </p>
          </div>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="space-y-3">
        {drives.map((d) => (
          <Card
            key={d.id}
            className={
              selected?.id === d.id
                ? "border-primary"
                : "cursor-pointer hover:border-muted-foreground/30"
            }
            onClick={() => setSelected(d)}
          >
            <CardContent className="flex items-center justify-between p-4">
              <div>
                <div className="font-medium">{d.name}</div>
                <div className="text-xs text-muted-foreground">
                  {d.folder_count ?? 0} folders · {d.file_count ?? 0} files
                </div>
              </div>
              <div className="flex items-center gap-2">
                <Badge variant={statusVariant(d.status)}>{d.status}</Badge>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Disconnect"
                  onClick={(e) => {
                    e.stopPropagation();
                    onDisconnect(d);
                  }}
                >
                  <Trash2 className="h-4 w-4 text-destructive" />
                </Button>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
      <div>
        {selected ? (
          <DriveDetail drive={selected} />
        ) : (
          <Card>
            <CardContent className="flex min-h-[200px] items-center justify-center text-sm text-muted-foreground">
              Select a drive to view folders.
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}

function DriveDetail({ drive }: { drive: Drive }) {
  const { data: folders } = useDriveFolders(drive.id);
  const { data: history } = useSyncHistory();
  const trigger = useTriggerSync();
  const addFolder = useAddDriveFolder();
  const removeFolder = useRemoveDriveFolder();
  const { toast } = useToast();
  const [newFolder, setNewFolder] = React.useState("");

  const driveHistory = (history ?? []).filter((h) => h.drive_id === drive.id);

  return (
    <Card>
      <CardHeader>
        <div className="flex items-start justify-between gap-2">
          <div>
            <CardTitle className="text-base">{drive.name}</CardTitle>
            <CardDescription>
              {drive.last_sync_at
                ? `Last synced ${new Date(drive.last_sync_at).toLocaleString()}`
                : "Never synced"}
            </CardDescription>
          </div>
          <Button
            size="sm"
            onClick={async () => {
              try {
                await trigger.mutateAsync({ drive_id: drive.id });
                toast({ title: "Sync started", description: drive.name });
              } catch (err) {
                toast({
                  title: "Could not start sync",
                  description: getErrorMessage(err),
                  variant: "destructive",
                });
              }
            }}
            disabled={trigger.isPending}
          >
            {trigger.isPending ? (
              <Loader2 className="mr-2 h-3 w-3 animate-spin" />
            ) : (
              <RefreshCw className="mr-2 h-3 w-3" />
            )}
            Sync now
          </Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-2">
          <div className="text-sm font-medium">Folders</div>
          <div className="flex gap-2">
            <Input
              value={newFolder}
              onChange={(e) => setNewFolder(e.target.value)}
              placeholder="Google folder ID to add"
            />
            <Button
              onClick={async () => {
                if (!newFolder) return;
                try {
                  // Canonical ``GoogleDriveFolderCreate`` schema —
                  // backend rejects the legacy ``folder_id``/``name``
                  // pair.
                  await addFolder.mutateAsync({
                    drive_id: drive.id,
                    google_folder_id: newFolder,
                    folder_name: newFolder,
                  });
                  setNewFolder("");
                  toast({ title: "Folder added", variant: "success" });
                } catch (err) {
                  toast({
                    title: "Could not add folder",
                    description: getErrorMessage(err),
                    variant: "destructive",
                  });
                }
              }}
              disabled={!newFolder || addFolder.isPending}
            >
              <Plus className="h-3 w-3" />
            </Button>
          </div>
          <ul className="divide-y rounded-md border">
            {(!folders || folders.length === 0) ? (
              <li className="p-3 text-sm text-muted-foreground">
                No folders tracked.
              </li>
            ) : (
              folders.map((f: DriveFolder) => (
                <li
                  key={f.id}
                  className="flex items-center justify-between p-3 text-sm"
                >
                  <div className="flex items-center gap-2">
                    <Folder className="h-4 w-4 text-muted-foreground" />
                    <span className="truncate">{f.name}</span>
                    <Badge variant="outline" className="text-[10px]">
                      {f.status}
                    </Badge>
                  </div>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label="Remove folder"
                    onClick={() => removeFolder.mutate(f.id)}
                  >
                    <XCircle className="h-4 w-4 text-destructive" />
                  </Button>
                </li>
              ))
            )}
          </ul>
        </div>
        <div className="space-y-2">
          <div className="text-sm font-medium">Recent syncs</div>
          {driveHistory.length === 0 ? (
            <div className="text-sm text-muted-foreground">No sync history yet.</div>
          ) : (
            <ul className="space-y-1 text-xs">
              {driveHistory.slice(0, 5).map((h) => (
                <li key={h.id} className="flex items-center gap-2">
                  <Activity className="h-3 w-3 text-muted-foreground" />
                  <span className="text-muted-foreground">
                    {new Date(h.started_at).toLocaleString()}
                  </span>
                  <Badge variant={statusVariant(h.status)} className="text-[10px]">
                    {h.status}
                  </Badge>
                  {h.items_processed != null ? (
                    <span className="text-muted-foreground">
                      {h.items_processed}/{h.items_total ?? "?"} items
                    </span>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

function SyncHistoryList() {
  const { data, isLoading, error } = useSyncHistory();
  if (error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Could not load sync history</AlertTitle>
        <AlertDescription>
          {getErrorMessage(error)}
        </AlertDescription>
      </Alert>
    );
  }
  if (isLoading) {
    return <Skeleton className="h-32 w-full" />;
  }
  const items = data ?? [];
  if (items.length === 0) {
    return (
      <Card>
        <CardContent className="flex min-h-[200px] flex-col items-center justify-center text-sm text-muted-foreground">
          <Activity className="mb-2 h-6 w-6" />
          No sync activity yet.
        </CardContent>
      </Card>
    );
  }
  return (
    <Card>
      <CardContent className="p-0">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Started</TableHead>
              <TableHead>Drive</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="hidden sm:table-cell">Items</TableHead>
              <TableHead>Error</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((h: SyncHistory) => (
              <TableRow key={h.id}>
                <TableCell className="text-xs">
                  {new Date(h.started_at).toLocaleString()}
                </TableCell>
                <TableCell>
                  <code className="text-xs">{h.drive_id.slice(0, 8)}</code>
                </TableCell>
                <TableCell>
                  <Badge variant={statusVariant(h.status)}>{h.status}</Badge>
                </TableCell>
                <TableCell className="hidden sm:table-cell">
                  {h.items_processed ?? 0}/{h.items_total ?? "?"}
                </TableCell>
                <TableCell className="max-w-[200px] truncate text-xs text-destructive">
                  {h.error_message ?? "—"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}
