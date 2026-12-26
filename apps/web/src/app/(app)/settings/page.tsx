"use client";

import * as React from "react";
import Link from "next/link";
import {
  Building2,
  Folder as FolderIcon,
  Plus,
  Trash2,
  Mail,
} from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import {
  useMembers,
  useWorkspaces,
  useCreateWorkspace,
  useFolders,
  useCreateFolder,
  useUpdateOrg,
  useInvitations,
  useCreateInvitations,
  useRemoveMember,
} from "@/lib/hooks/use-orgs";
import type {
  Workspace,
  Folder,
  OrgMember,
  OrgInvitation,
} from "@/lib/hooks/use-orgs";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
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
import {
  Select,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { useToast } from "@/components/ui/toast";
import { getErrorMessage } from "@/lib/errors";

export default function SettingsPage() {
  const { org, currentWorkspace } = useAuth();
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Settings</h1>
        <p className="text-muted-foreground">
          Manage your organization, workspaces, members, and integrations.
        </p>
      </div>

      <Tabs defaultValue="general">
        <TabsList>
          <TabsTrigger value="general">General</TabsTrigger>
          <TabsTrigger value="workspaces">Workspaces</TabsTrigger>
          <TabsTrigger value="members">Members</TabsTrigger>
          <TabsTrigger value="invitations">Invitations</TabsTrigger>
        </TabsList>

        <TabsContent value="general">
          <GeneralSettings />
        </TabsContent>
        <TabsContent value="workspaces">
          <WorkspacesPanel />
        </TabsContent>
        <TabsContent value="members">
          <MembersPanel />
        </TabsContent>
        <TabsContent value="invitations">
          <InvitationsPanel />
        </TabsContent>
      </Tabs>
    </div>
  );
}

function GeneralSettings() {
  const { org, refreshOrg } = useAuth();
  const { toast } = useToast();
  const update = useUpdateOrg();
  const [name, setName] = React.useState(org?.name ?? "");
  const [slug, setSlug] = React.useState(org?.slug ?? "");

  React.useEffect(() => {
    if (org?.name) setName(org.name);
    if (org?.slug) setSlug(org.slug);
  }, [org]);

  async function onSave() {
    if (!org) return;
    try {
      await update.mutateAsync({ id: org.id, name, settings: { slug } });
      await refreshOrg();
      toast({ title: "Organization updated", variant: "success" });
    } catch (err) {
      toast({
        title: "Could not save",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  if (!org) return null;

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Organization</CardTitle>
          <CardDescription>
            Top-level container for workspaces, members, and audit log.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="space-y-1.5">
            <Label htmlFor="org-name">Name</Label>
            <Input
              id="org-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="org-slug">Slug</Label>
            <Input
              id="org-slug"
              value={slug}
              onChange={(e) => setSlug(e.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <Label>Region</Label>
            <Input value={org.region ?? "—"} readOnly />
          </div>
          <div className="space-y-1.5">
            <Label>Org ID</Label>
            <Input value={org.id} readOnly className="font-mono text-xs" />
          </div>
          <Button onClick={onSave} disabled={update.isPending}>
            Save changes
          </Button>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Current workspace</CardTitle>
          <CardDescription>Active workspace in this session.</CardDescription>
        </CardHeader>
        <CardContent>
          {org.id ? (
            <div className="space-y-1.5 text-sm">
              <div className="text-muted-foreground">Switch from the sidebar.</div>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}

function WorkspacesPanel() {
  const { org } = useAuth();
  const { toast } = useToast();
  const { data: workspaces, isLoading, error } = useWorkspaces(org?.id);
  const create = useCreateWorkspace(org?.id);
  const folders = useFolders(
    workspaces?.[0]?.id, // show folders of first workspace by default
  );
  const createFolder = useCreateFolder(workspaces?.[0]?.id);
  const [newWs, setNewWs] = React.useState("");
  const [newFolder, setNewFolder] = React.useState("");

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Could not load workspaces</AlertTitle>
        <AlertDescription>
          {getErrorMessage(error)}
        </AlertDescription>
      </Alert>
    );
  }

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Workspaces</CardTitle>
          <CardDescription>
            Group documents and chat by team, product, or project.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex gap-2">
            <Input
              value={newWs}
              onChange={(e) => setNewWs(e.target.value)}
              placeholder="New workspace name"
            />
            <Button
              onClick={async () => {
                if (!newWs) return;
                try {
                  await create.mutateAsync({ name: newWs, slug: newWs.toLowerCase().replace(/\s+/g, "-") });
                  setNewWs("");
                  toast({ title: "Workspace created", variant: "success" });
                } catch (err) {
                  toast({
                    title: "Could not create",
                    description: getErrorMessage(err),
                    variant: "destructive",
                  });
                }
              }}
              disabled={!newWs || create.isPending}
            >
              <Plus className="h-3 w-3" />
            </Button>
          </div>
          {isLoading ? (
            <Skeleton className="h-12 w-full" />
          ) : (
            <ul className="divide-y rounded-md border">
              {(workspaces ?? []).map((w: Workspace) => (
                <li key={w.id} className="flex items-center justify-between p-3">
                  <div className="flex items-center gap-2">
                    <Building2 className="h-4 w-4 text-muted-foreground" />
                    <div>
                      <div className="text-sm font-medium">{w.name}</div>
                      <div className="text-xs text-muted-foreground font-mono">
                        {w.id.slice(0, 8)}
                      </div>
                    </div>
                  </div>
                </li>
              ))}
              {(workspaces ?? []).length === 0 ? (
                <li className="p-3 text-sm text-muted-foreground">No workspaces.</li>
              ) : null}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Folders</CardTitle>
          <CardDescription>
            Organize documents inside a workspace.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex gap-2">
            <Input
              value={newFolder}
              onChange={(e) => setNewFolder(e.target.value)}
              placeholder="New folder name"
            />
            <Button
              onClick={async () => {
                if (!newFolder) return;
                try {
                  await createFolder.mutateAsync({ name: newFolder });
                  setNewFolder("");
                  toast({ title: "Folder created", variant: "success" });
                } catch (err) {
                  toast({
                    title: "Could not create",
                    description: getErrorMessage(err),
                    variant: "destructive",
                  });
                }
              }}
              disabled={!newFolder || createFolder.isPending}
            >
              <Plus className="h-3 w-3" />
            </Button>
          </div>
          {folders.isLoading ? (
            <Skeleton className="h-12 w-full" />
          ) : (
            <ul className="divide-y rounded-md border">
              {(folders.data ?? []).map((f: Folder) => (
                <li key={f.id} className="flex items-center gap-2 p-3 text-sm">
                  <FolderIcon className="h-4 w-4 text-muted-foreground" />
                  {f.name}
                </li>
              ))}
              {(folders.data ?? []).length === 0 ? (
                <li className="p-3 text-sm text-muted-foreground">
                  No folders in this workspace.
                </li>
              ) : null}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function MembersPanel() {
  const { org } = useAuth();
  const { data: members, isLoading, error } = useMembers(org?.id);
  const remove = useRemoveMember(org?.id);
  const { toast } = useToast();

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Could not load members</AlertTitle>
        <AlertDescription>
          {getErrorMessage(error)}
        </AlertDescription>
      </Alert>
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Members</CardTitle>
        <CardDescription>Everyone in this organization.</CardDescription>
      </CardHeader>
      <CardContent className="p-0">
        {isLoading ? (
          <div className="p-6">
            <Skeleton className="h-12 w-full" />
          </div>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>User</TableHead>
                <TableHead>Role</TableHead>
                <TableHead>Joined</TableHead>
                <TableHead className="w-8" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {(members ?? []).map((m: OrgMember) => (
                <TableRow key={m.id ?? m.user_id}>
                  <TableCell>
                    {m.email ? (
                      <div>
                        <div className="text-sm font-medium">{m.email}</div>
                        {m.name ? (
                          <div className="text-xs text-muted-foreground">
                            {m.name}
                          </div>
                        ) : null}
                      </div>
                    ) : (
                      <code className="text-xs">{m.user_id}</code>
                    )}
                  </TableCell>
                  <TableCell>
                    <Badge variant="secondary">
                      {m.role ?? "—"}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">
                    {m.joined_at
                      ? new Date(m.joined_at).toLocaleDateString()
                      : "—"}
                  </TableCell>
                  <TableCell>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label="Remove member"
                      onClick={async () => {
                        if (!confirm(`Remove member ${m.user_id}?`)) return;
                        try {
                          await remove.mutateAsync(m.user_id);
                          toast({ title: "Member removed", variant: "success" });
                        } catch (err) {
                          toast({
                            title: "Could not remove",
                            description: getErrorMessage(err),
                            variant: "destructive",
                          });
                        }
                      }}
                    >
                      <Trash2 className="h-4 w-4 text-destructive" />
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
              {(members ?? []).length === 0 ? (
                <TableRow>
                  <TableCell colSpan={4} className="text-center text-muted-foreground">
                    No members yet.
                  </TableCell>
                </TableRow>
              ) : null}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

function InvitationsPanel() {
  const { org } = useAuth();
  const { toast } = useToast();
  const { data: invitations, isLoading } = useInvitations(org?.id);
  const create = useCreateInvitations(org?.id);
  const [email, setEmail] = React.useState("");
  const [role, setRole] = React.useState("member");

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Invitations</CardTitle>
        <CardDescription>Invite new members to this organization.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (!email) return;
            try {
              await create.mutateAsync({ email, role });
              setEmail("");
              toast({ title: "Invitation sent", variant: "success" });
            } catch (err) {
              toast({
                title: "Could not invite",
                description: getErrorMessage(err),
                variant: "destructive",
              });
            }
          }}
          className="flex flex-col gap-2 sm:flex-row"
        >
          <div className="relative flex-1">
            <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="colleague@company.com"
              className="pl-9"
            />
          </div>
          <Select value={role} onValueChange={setRole}>
            <SelectContent>
              <SelectItem value="member">Member</SelectItem>
              <SelectItem value="admin">Admin</SelectItem>
              <SelectItem value="viewer">Viewer</SelectItem>
            </SelectContent>
          </Select>
          <Button type="submit" disabled={!email || create.isPending}>
            Send invite
          </Button>
        </form>
        {isLoading ? (
          <Skeleton className="h-12 w-full" />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Email</TableHead>
                <TableHead>Role</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Invited</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {(invitations ?? []).map((inv: OrgInvitation) => (
                <TableRow key={inv.id}>
                  <TableCell>{inv.email}</TableCell>
                  <TableCell>
                    <Badge variant="secondary">{inv.role}</Badge>
                  </TableCell>
                  <TableCell>
                    <Badge variant={inv.status === "pending" ? "warning" : "secondary"}>
                      {inv.status}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">
                    {new Date(inv.invited_at).toLocaleDateString()}
                  </TableCell>
                </TableRow>
              ))}
              {(invitations ?? []).length === 0 ? (
                <TableRow>
                  <TableCell colSpan={4} className="text-center text-muted-foreground">
                    No pending invitations.
                  </TableCell>
                </TableRow>
              ) : null}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}
