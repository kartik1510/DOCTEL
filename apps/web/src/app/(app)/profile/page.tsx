"use client";

import * as React from "react";
import { LogOut } from "lucide-react";
import { useAuth, displayInitials } from "@/lib/auth-context";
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
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";

export default function ProfilePage() {
  const { user, org, logout, isLoading } = useAuth();

  if (!user) {
    return null;
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Profile</h1>
        <p className="text-muted-foreground">
          Your account details and session info.
        </p>
      </div>

      <Card>
        <CardHeader>
          <div className="flex items-center gap-4">
            <Avatar className="h-16 w-16">
              <AvatarFallback className="text-lg">
                {displayInitials(user)}
              </AvatarFallback>
            </Avatar>
            <div>
              <CardTitle>Account</CardTitle>
              <CardDescription>
                Your account details, permissions and active session.
              </CardDescription>
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label>Name</Label>
              <Input value={user.name ?? "—"} readOnly />
            </div>
            <div className="space-y-1.5">
              <Label>Email</Label>
              <Input value={user.email ?? "—"} readOnly />
            </div>
            <div className="space-y-1.5">
              <Label>User ID</Label>
              <Input
                value={user.userId.slice(0, 8) + "…"}
                readOnly
                className="font-mono text-xs"
                title={user.userId}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Organization</Label>
              <Input value={org?.name ?? "—"} readOnly />
            </div>
            <div className="space-y-1.5">
              <Label>Org ID</Label>
              <Input value={org?.id ?? "—"} readOnly className="font-mono text-xs" />
            </div>
            <div className="space-y-1.5">
              <Label>Membership ID</Label>
              <Input
                value={user.membershipId ?? "—"}
                readOnly
                className="font-mono text-xs"
              />
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Permissions</CardTitle>
          <CardDescription>
            Permissions attached to your session (resolved by RBAC at sign-in).
          </CardDescription>
        </CardHeader>
        <CardContent>
          {user.permissions.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              You have no explicit permissions beyond the default read-only.
            </p>
          ) : (
            <div className="flex flex-wrap gap-2">
              {user.permissions.map((p) => (
                <Badge key={p} variant="secondary">
                  {p}
                </Badge>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Session</CardTitle>
          <CardDescription>End your session on this device.</CardDescription>
        </CardHeader>
        <CardContent>
          <Button
            variant="destructive"
            onClick={() => logout()}
            disabled={isLoading}
          >
            <LogOut className="mr-2 h-4 w-4" />
            Sign out
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
