/** Admin Analytics — live from /v1/admin/analytics/usage/{type}.

The previous build rendered three mock objects with breakdown charts
driven by ``Math.random() * 60 + 40`` — every value on screen was
synthetic. This page reads the real usage analytics endpoint and
renders a breakdown bar chart.
*/

"use client";

import * as React from "react";
import { ChartBar, AlertCircle } from "lucide-react";
import {
  useUsageAnalytics,
  type UsageAnalytics,
} from "@/lib/hooks/use-misc";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

const METRICS = ["api_requests", "ai_requests", "search_queries", "storage"];

function Breakdown({ data }: { data: UsageAnalytics }) {
  const items = data.breakdown ?? [];
  if (items.length === 0) {
    return (
      <div className="rounded-lg border bg-card p-10 text-center text-sm text-muted-foreground">
        No breakdown data for this metric.
      </div>
    );
  }
  const max = Math.max(...items.map((i) => i.value), 1);
  return (
    <div className="space-y-3">
      {items.map((i) => (
        <div key={i.name} className="space-y-1">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium">{i.name}</span>
            <span className="text-muted-foreground">{i.value.toLocaleString()}</span>
          </div>
          <div className="h-2 w-full rounded-full bg-muted">
            <div
              className="h-2 rounded-full bg-primary"
              style={{ width: `${(i.value / max) * 100}%` }}
            />
          </div>
        </div>
      ))}
    </div>
  );
}

export default function AnalyticsPage() {
  const [selected, setSelected] = React.useState<string>(METRICS[0]!);
  const { data, isLoading, error } = useUsageAnalytics(selected);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Analytics</h1>
        <p className="text-muted-foreground">
          Live usage metrics from the admin API.
        </p>
      </div>

      <div className="flex flex-wrap gap-2">
        {METRICS.map((m) => (
          <button
            key={m}
            type="button"
            onClick={() => setSelected(m)}
            className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
              selected === m
                ? "border-primary bg-primary text-primary-foreground"
                : "text-muted-foreground hover:bg-muted"
            }`}
          >
            {m}
          </button>
        ))}
      </div>

      {error ? (
        <Alert variant="destructive">
          <AlertCircle className="h-4 w-4" />
          <AlertTitle>Could not load analytics</AlertTitle>
          <AlertDescription>
            The admin API requires the <code>admin.analytics.read</code>{" "}
            permission.
          </AlertDescription>
        </Alert>
      ) : isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : data ? (
        <div className="space-y-4">
          <div className="rounded-lg border bg-card p-6">
            <div className="flex items-center gap-3">
              <ChartBar className="h-5 w-5 text-primary" />
              <div>
                <h2 className="text-base font-semibold">{selected}</h2>
                <p className="text-xs text-muted-foreground">
                  {data.total.toLocaleString()} total
                </p>
              </div>
            </div>
          </div>
          <div className="rounded-lg border bg-card p-6">
            <h3 className="mb-3 text-sm font-semibold">Breakdown</h3>
            <Breakdown data={data} />
          </div>
        </div>
      ) : null}
    </div>
  );
}
