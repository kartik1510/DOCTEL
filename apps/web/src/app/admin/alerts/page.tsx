/** Admin Alerts — live CRUD against /v1/admin/alerts.

The previous build rendered five hardcoded alerts with
"handleAcknowledge/handleResolve" that mutated only local state. This
page reads real alerts from the API and wires the ack / resolve actions
through the documented mutations.
*/

"use client";

import * as React from "react";
import { Bell, AlertCircle, Check, X } from "lucide-react";
import {
  useAdminAlerts,
  useAcknowledgeAlert,
  useResolveAlert,
  type AdminAlert,
} from "@/lib/hooks/use-misc";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { useToast } from "@/components/ui/toast";
import { getErrorMessage } from "@/lib/errors";

function severityVariant(s: AdminAlert["severity"]) {
  switch (s) {
    case "critical":
      return "destructive" as const;
    case "warning":
      return "warning" as const;
    default:
      return "secondary" as const;
  }
}

function statusVariant(s: AdminAlert["status"]) {
  switch (s) {
    case "open":
      return "destructive" as const;
    case "acknowledged":
      return "warning" as const;
    case "resolved":
      return "success" as const;
    default:
      return "secondary" as const;
  }
}

export default function AlertsPage() {
  const { data, isLoading, error } = useAdminAlerts();
  const ack = useAcknowledgeAlert();
  const resolve = useResolveAlert();
  const { toast } = useToast();

  async function onAck(id: string) {
    try {
      await ack(id);
      toast({ title: "Alert acknowledged", variant: "success" });
    } catch (err) {
      toast({
        title: "Could not acknowledge",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  async function onResolve(id: string) {
    try {
      await resolve(id);
      toast({ title: "Alert resolved", variant: "success" });
    } catch (err) {
      toast({
        title: "Could not resolve",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertCircle className="h-4 w-4" />
        <AlertTitle>Could not load alerts</AlertTitle>
        <AlertDescription>
          The admin API requires the <code>admin.alerts.read</code> permission.
        </AlertDescription>
      </Alert>
    );
  }

  const open = (data ?? []).filter((a) => a.status === "open").length;
  const ackCount = (data ?? []).filter((a) => a.status === "acknowledged").length;
  const resolved = (data ?? []).filter((a) => a.status === "resolved").length;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Alerts</h1>
        <p className="text-muted-foreground">
          Live platform alerts — {open} open, {ackCount} acknowledged, {resolved} resolved.
        </p>
      </div>

      <div className="rounded-lg border bg-card">
        <div className="grid grid-cols-12 gap-2 border-b p-3 text-xs font-medium uppercase text-muted-foreground">
          <div className="col-span-2">Severity</div>
          <div className="col-span-2">Component</div>
          <div className="col-span-4">Message</div>
          <div className="col-span-2">Status</div>
          <div className="col-span-1">Created</div>
          <div className="col-span-1 text-right">Actions</div>
        </div>
        {isLoading ? (
          <div className="space-y-2 p-3">
            {Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : data && data.length > 0 ? (
          data.map((a) => (
            <div
              key={a.id}
              className="grid grid-cols-12 items-center gap-2 border-b p-3 text-sm last:border-b-0"
            >
              <div className="col-span-2">
                <Badge variant={severityVariant(a.severity)}>{a.severity}</Badge>
              </div>
              <div className="col-span-2 font-mono text-xs">{a.component}</div>
              <div className="col-span-4 truncate">{a.message}</div>
              <div className="col-span-2">
                <Badge variant={statusVariant(a.status)}>
                  {a.status}
                </Badge>
              </div>
              <div className="col-span-1 text-xs text-muted-foreground">
                {new Date(a.created_at).toLocaleDateString()}
              </div>
              <div className="col-span-1 flex justify-end gap-1">
                {a.status === "open" ? (
                  <Button
                    variant="outline"
                    size="icon"
                    aria-label="Acknowledge"
                    onClick={() => onAck(a.id)}
                  >
                    <Check className="h-3 w-3" />
                  </Button>
                ) : null}
                {a.status !== "resolved" ? (
                  <Button
                    variant="outline"
                    size="icon"
                    aria-label="Resolve"
                    onClick={() => onResolve(a.id)}
                  >
                    <X className="h-3 w-3" />
                  </Button>
                ) : null}
              </div>
            </div>
          ))
        ) : (
          <div className="p-10 text-center text-sm text-muted-foreground">
            <Bell className="mx-auto mb-2 h-6 w-6" />
            No alerts. The platform is healthy.
          </div>
        )}
      </div>
    </div>
  );
}
