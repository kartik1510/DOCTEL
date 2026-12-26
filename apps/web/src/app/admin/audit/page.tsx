/** Admin Audit Log — live from /v1/audit/log.

The previous build rendered three hardcoded events with
``user-123``/``user-456`` placeholder actors and search filters that
operated on local state. This page reads real audit rows from the
API and paginates with the API's limit query parameter.
*/

"use client";

import * as React from "react";
import { ScrollText, AlertCircle } from "lucide-react";
import { useAuditLog } from "@/lib/hooks/use-misc";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

export default function AuditPage() {
  const { data, isLoading, error } = useAuditLog({ limit: 100 });

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertCircle className="h-4 w-4" />
        <AlertTitle>Could not load audit log</AlertTitle>
        <AlertDescription>
          The audit API requires the <code>audit.read</code> permission.
        </AlertDescription>
      </Alert>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Audit Log</h1>
        <p className="text-muted-foreground">
          Append-only hash-chained event history.
        </p>
      </div>

      <div className="rounded-lg border bg-card">
        <div className="grid grid-cols-12 gap-2 border-b p-3 text-xs font-medium uppercase text-muted-foreground">
          <div className="col-span-3">Action</div>
          <div className="col-span-3">Resource</div>
          <div className="col-span-2">Actor</div>
          <div className="col-span-2">IP</div>
          <div className="col-span-2">When</div>
        </div>
        {isLoading ? (
          <div className="space-y-2 p-3">
            {Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : data && data.items.length > 0 ? (
          data.items.map((e) => (
            <div
              key={e.id}
              className="grid grid-cols-12 items-center gap-2 border-b p-3 text-sm last:border-b-0"
            >
              <div className="col-span-3 flex items-center gap-2">
                <ScrollText className="h-3.5 w-3.5 text-muted-foreground" />
                <Badge variant="secondary" className="font-mono text-[10px]">
                  {e.action}
                </Badge>
              </div>
              <div className="col-span-3 truncate font-mono text-xs text-muted-foreground">
                {e.resource_type}
                {e.resource_id ? `:${e.resource_id.slice(0, 8)}` : ""}
              </div>
              <div className="col-span-2 truncate font-mono text-xs">
                {e.user_id ? e.user_id.slice(0, 8) : "—"}
              </div>
              <div className="col-span-2 font-mono text-xs text-muted-foreground">
                {e.ip_address ?? "—"}
              </div>
              <div className="col-span-2 text-xs text-muted-foreground">
                {new Date(e.created_at).toLocaleString()}
              </div>
            </div>
          ))
        ) : (
          <div className="p-10 text-center text-sm text-muted-foreground">
            No audit events recorded yet.
          </div>
        )}
      </div>
    </div>
  );
}
