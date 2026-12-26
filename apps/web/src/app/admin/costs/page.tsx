/** Admin Costs — live from /v1/admin/analytics/cost.

The previous build rendered an "(Charts will render here.)" placeholder.
This page reads the real cost analytics endpoint and surfaces a
per-category breakdown plus the budget alert status.
*/

"use client";

import * as React from "react";
import { DollarSign, AlertCircle, CheckCircle2, AlertTriangle } from "lucide-react";
import { useCostAnalytics, useBudgetAlert } from "@/lib/hooks/use-misc";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";

export default function CostsPage() {
  const { data, isLoading, error } = useCostAnalytics();
  const { data: budget } = useBudgetAlert();

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertCircle className="h-4 w-4" />
        <AlertTitle>Could not load costs</AlertTitle>
        <AlertDescription>
          The admin API requires the <code>admin.analytics.read</code>{" "}
          permission.
        </AlertDescription>
      </Alert>
    );
  }

  const items = data?.by_category ?? [];
  const max = Math.max(...items.map((i) => i.value), 1);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Costs</h1>
        <p className="text-muted-foreground">
          Live spend reports from the admin API.
        </p>
      </div>

      {budget?.triggered ? (
        <Alert variant="destructive">
          <AlertTriangle className="h-4 w-4" />
          <AlertTitle>Budget alert triggered</AlertTitle>
          <AlertDescription>
            Current spend is {budget.current?.toLocaleString()} against a
            threshold of {budget.threshold?.toLocaleString()}.
          </AlertDescription>
        </Alert>
      ) : null}

      {isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : data ? (
        <div className="space-y-4">
          <div className="rounded-lg border bg-card p-6">
            <div className="flex items-center gap-3">
              <DollarSign className="h-5 w-5 text-amber-600" />
              <div>
                <h2 className="text-base font-semibold">
                  {data.currency} {data.total_cost.toLocaleString()}
                </h2>
                <p className="text-xs text-muted-foreground">
                  Period: {data.period}
                </p>
              </div>
              {budget?.triggered ? (
                <Badge variant="destructive" className="ml-auto">
                  Over budget
                </Badge>
              ) : (
                <Badge variant="success" className="ml-auto">
                  <CheckCircle2 className="mr-1 h-3 w-3" />
                  On budget
                </Badge>
              )}
            </div>
          </div>

          <div className="rounded-lg border bg-card p-6">
            <h3 className="mb-3 text-sm font-semibold">By category</h3>
            {items.length === 0 ? (
              <div className="text-sm text-muted-foreground">
                No cost data recorded yet.
              </div>
            ) : (
              <div className="space-y-3">
                {items.map((i) => (
                  <div key={i.name} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium">{i.name}</span>
                      <span className="text-muted-foreground">
                        {data.currency} {i.value.toLocaleString()}
                      </span>
                    </div>
                    <div className="h-2 w-full rounded-full bg-muted">
                      <div
                        className="h-2 rounded-full bg-amber-500"
                        style={{ width: `${(i.value / max) * 100}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}
