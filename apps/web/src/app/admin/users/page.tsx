/** Admin "Manage Admins" page — list org members + grant/revoke admin.

This is the UI side of the operator-role bootstrap (Sprint 17+):
- Lists every member of the caller's org with their current role and
  whether they have the ``admin`` role.
- Lets an admin promote another member to admin by email.
- Lets an admin demote an existing admin (the last admin cannot demote
  themselves — the API refuses and the UI surfaces the error).

Requires ``admin.read`` + ``member.role.change`` on the caller (gated
server-side; the layout link is also gated by ``admin.read``).
*/

"use client";

import * as React from "react";
import {
  Shield,
  ShieldOff,
  UserPlus,
  AlertCircle,
  RefreshCw,
} from "lucide-react";
import {
  useOrgMembers,
  useGrantAdmin,
  useRevokeAdmin,
  type AdminMember,
} from "@/lib/hooks/use-misc";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { useToast } from "@/components/ui/toast";
import { getErrorMessage } from "@/lib/errors";

export default function ManageAdminsPage() {
  const { data, isLoading, error, refetch } = useOrgMembers();
  const grant = useGrantAdmin();
  const revoke = useRevokeAdmin();
  const { toast } = useToast();
  const [email, setEmail] = React.useState("");
  const [busy, setBusy] = React.useState(false);

  async function onGrant(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim()) return;
    setBusy(true);
    try {
      const updated = await grant({ email: email.trim() });
      setEmail("");
      toast({
        title: updated.is_admin ? "Admin granted" : "Membership updated",
        description: `${updated.email} now has role "${updated.role_name}".`,
      });
      refetch();
    } catch (err) {
      toast({
        title: "Could not grant admin",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    } finally {
      setBusy(false);
    }
  }

  async function onRevoke(member: AdminMember) {
    if (!member.is_admin) return;
    const ok = window.confirm(
      `Revoke the admin role from ${member.email}? ` +
        "They will fall back to the owner role if it exists in this org.",
    );
    if (!ok) return;
    setBusy(true);
    try {
      await revoke({ user_id: member.user_id });
      toast({
        title: "Admin revoked",
        description: `${member.email} no longer has the admin role.`,
      });
      refetch();
    } catch (err) {
      toast({
        title: "Could not revoke admin",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    } finally {
      setBusy(false);
    }
  }

  const members = data ?? [];
  const adminCount = members.filter((m) => m.is_admin).length;

  return (
    <div className="space-y-6">
      <header className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">
            Manage admins
          </h1>
          <p className="text-sm text-muted-foreground">
            Grant or revoke the operator role for members of your
            organization. Admins can access every page in this console.
          </p>
        </div>
        <Button
          variant="outline"
          size="icon"
          onClick={() => refetch()}
          aria-label="Refresh"
          disabled={isLoading}
        >
          <RefreshCw className="h-4 w-4" />
        </Button>
      </header>

      <form
        onSubmit={onGrant}
        className="flex flex-col gap-3 rounded-lg border border-border bg-card p-4 sm:flex-row sm:items-end"
      >
        <div className="flex-1 space-y-2">
          <Label htmlFor="grant-email">Grant admin to</Label>
          <Input
            id="grant-email"
            type="email"
            autoComplete="off"
            required
            placeholder="user@example.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          <p className="text-xs text-muted-foreground">
            The user must already have an account and be a member of this
            org. They will be promoted to the <code>admin</code> role
            (with all <code>admin.*</code> permissions) and demoted from
            any other active role.
          </p>
        </div>
        <Button type="submit" disabled={busy || !email.trim()}>
          <UserPlus className="mr-2 h-4 w-4" />
          Grant admin
        </Button>
      </form>

      {error ? (
        <Alert variant="destructive">
          <AlertCircle className="h-4 w-4" />
          <AlertTitle>Could not load members</AlertTitle>
          <AlertDescription>
            {getErrorMessage(error)}. The endpoint requires the{" "}
            <code>member.role.change</code> permission in addition to{" "}
            <code>admin.read</code>.
          </AlertDescription>
        </Alert>
      ) : null}

      <div className="rounded-lg border border-border bg-card">
        <div className="flex items-center justify-between border-b border-border px-4 py-3">
          <div>
            <h2 className="text-sm font-medium">Members</h2>
            <p className="text-xs text-muted-foreground">
              {adminCount} admin{adminCount === 1 ? "" : "s"} of{" "}
              {members.length} member{members.length === 1 ? "" : "s"} in
              this org.
            </p>
          </div>
        </div>

        {isLoading ? (
          <div className="space-y-2 p-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : members.length === 0 ? (
          <div className="p-8 text-center text-sm text-muted-foreground">
            No members in this org yet.
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="border-b border-border bg-muted/30 text-left text-xs uppercase tracking-wider text-muted-foreground">
              <tr>
                <th className="px-4 py-2 font-medium">User</th>
                <th className="px-4 py-2 font-medium">Role</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {members.map((m) => (
                <tr
                  key={m.membership_id}
                  className="border-b border-border last:border-0"
                >
                  <td className="px-4 py-3">
                    <div className="font-medium">{m.name ?? m.email}</div>
                    <div className="text-xs text-muted-foreground">
                      {m.email}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    {m.is_admin ? (
                      <Badge variant="default" className="gap-1">
                        <Shield className="h-3 w-3" />
                        admin
                      </Badge>
                    ) : (
                      <Badge variant="secondary">{m.role_name}</Badge>
                    )}
                  </td>
                  <td className="px-4 py-3 text-xs text-muted-foreground">
                    {m.membership_status}
                  </td>
                  <td className="px-4 py-3 text-right">
                    {m.is_admin ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={busy || adminCount <= 1}
                        onClick={() => onRevoke(m)}
                        title={
                          adminCount <= 1
                            ? "Cannot revoke the last admin"
                            : "Revoke admin role"
                        }
                      >
                        <ShieldOff className="mr-2 h-3 w-3" />
                        Revoke
                      </Button>
                    ) : (
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={busy}
                        onClick={() => {
                          setEmail(m.email);
                        }}
                      >
                        <UserPlus className="mr-2 h-3 w-3" />
                        Promote
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
