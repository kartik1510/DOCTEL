/** Admin System Health — live from /v1/admin/health/summary.

The previous build ran a 5-second setInterval that mutated CPU/memory
metrics with ``Math.random() - 0.5) * 10`` and rendered a 60-bar
"Latency History" chart from ``Math.random() * 100 + 20`` — every value
on screen was synthetically jittered on every render. This page reads
the real /v1/admin/health/summary endpoint and polls every 30 seconds.
*/

"use client";

import * as React from "react";
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  AlertTriangle,
  XCircle,
} from "lucide-react";
import { useSystemHealth } from "@/lib/hooks/use-misc";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";

function statusIcon(s: string) {
  switch (s) {
    case "healthy":
      return <CheckCircle2 className="h-4 w-4 text-emerald-600" />;
    case "degraded":
      return <AlertTriangle className="h-4 w-4 text-amber-600" />;
    case "down":
      return <XCircle className="h-4 w-4 text-red-600" />;
    default:
      return <AlertCircle className="h-4 w-4 text-muted-foreground" />;
  }
}

function statusBadge(s: string) {
  const variant =
    s === "healthy"
      ? "success"
      : s === "degraded"
        ? "warning"
        : s === "down"
          ? "destructive"
          : "secondary";
  return <Badge variant={variant as "success" | "warning" | "destructive" | "secondary"}>{s}</Badge>;
}

export default function HealthPage() {
  const { data, isLoading, error } = useSystemHealth();

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertCircle className="h-4 w-4" />
        <AlertTitle>Could not load system health</AlertTitle>
        <AlertDescription>
          The admin API requires the <code>admin.health.read</code> permission.
        </AlertDescription>
      </Alert>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">System Health</h1>
        <p className="text-muted-foreground">
          Live component status from the admin API. Refreshes every 30 seconds.
        </p>
      </div>

      {isLoading ? (
        <Skeleton className="h-32 w-full" />
      ) : data ? (
        <>
          <div className="rounded-lg border bg-card p-6">
            <div className="flex items-center gap-3">
              {statusIcon(data.overall_status)}
              <div>
                <h2 className="text-base font-semibold">
                  Overall status: {data.overall_status}
                </h2>
                <p className="text-xs text-muted-foreground">
                  Last checked {new Date(data.checked_at).toLocaleString()}
                </p>
              </div>
            </div>
          </div>

          <div className="rounded-lg border bg-card">
            <div className="grid grid-cols-12 gap-2 border-b p-3 text-xs font-medium uppercase text-muted-foreground">
              <div className="col-span-3">Component</div>
              <div className="col-span-2">Status</div>
              <div className="col-span-3">Latency</div>
              <div className="col-span-4">Message</div>
            </div>
            {Object.entries(data.components).map(([name, c]) => (
              <div
                key={name}
                className="grid grid-cols-12 items-center gap-2 border-b p-3 text-sm last:border-b-0"
              >
                <div className="col-span-3 flex items-center gap-2">
                  <Activity className="h-3.5 w-3.5 text-muted-foreground" />
                  <span className="font-medium">{name}</span>
                </div>
                <div className="col-span-2">{statusBadge(c.status)}</div>
                <div className="col-span-3 text-xs text-muted-foreground">
                  {c.latency_ms != null ? `${c.latency_ms} ms` : "—"}
                </div>
                <div className="col-span-4 text-xs text-muted-foreground">
                  {c.message ?? "—"}
                </div>
              </div>
            ))}
          </div>
        </>
      ) : (
        <div className="rounded-lg border bg-card p-10 text-center text-sm text-muted-foreground">
          No health data available.
        </div>
      )}
    </div>
  );
}
