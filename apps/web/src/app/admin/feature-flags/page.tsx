/** Admin Feature Flags — live CRUD against /v1/admin/feature-flags.

The previous build rendered a static "(Editor will render here.)"
placeholder. This page reads real flags from the API and wires the
toggle/patch mutation through the documented endpoint.
*/

"use client";

import * as React from "react";
import { Flag, AlertCircle, Power } from "lucide-react";
import { useFeatureFlags, useUpdateFeatureFlag } from "@/lib/hooks/use-misc";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { useToast } from "@/components/ui/toast";
import { getErrorMessage } from "@/lib/errors";

export default function FeatureFlagsPage() {
  const { data, isLoading, error } = useFeatureFlags();
  const update = useUpdateFeatureFlag();
  const { toast } = useToast();

  async function toggle(id: string, enabled: boolean) {
    try {
      await update(id, { enabled: !enabled });
      toast({
        title: !enabled ? "Flag enabled" : "Flag disabled",
        variant: "success",
      });
    } catch (err) {
      toast({
        title: "Could not update flag",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertCircle className="h-4 w-4" />
        <AlertTitle>Could not load feature flags</AlertTitle>
        <AlertDescription>
          The admin API requires the <code>admin.feature_flags.read</code>{" "}
          permission.
        </AlertDescription>
      </Alert>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Feature Flags</h1>
        <p className="text-muted-foreground">
          Toggle platform features per environment.
        </p>
      </div>

      <div className="rounded-lg border bg-card">
        <div className="grid grid-cols-12 gap-2 border-b p-3 text-xs font-medium uppercase text-muted-foreground">
          <div className="col-span-3">Name</div>
          <div className="col-span-5">Description</div>
          <div className="col-span-2">Status</div>
          <div className="col-span-2 text-right">Toggle</div>
        </div>
        {isLoading ? (
          <div className="space-y-2 p-3">
            {Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : data && data.length > 0 ? (
          data.map((f) => (
            <div
              key={f.id}
              className="grid grid-cols-12 items-center gap-2 border-b p-3 text-sm last:border-b-0"
            >
              <div className="col-span-3 flex items-center gap-2 font-mono text-xs">
                <Flag className="h-3.5 w-3.5 text-muted-foreground" />
                {f.name}
              </div>
              <div className="col-span-5 text-xs text-muted-foreground">
                {f.description ?? "—"}
              </div>
              <div className="col-span-2">
                <Badge variant={f.enabled ? "success" : "secondary"}>
                  {f.enabled ? "Enabled" : "Disabled"}
                </Badge>
              </div>
              <div className="col-span-2 text-right">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => toggle(f.id, f.enabled)}
                >
                  <Power className="mr-1 h-3 w-3" />
                  {f.enabled ? "Disable" : "Enable"}
                </Button>
              </div>
            </div>
          ))
        ) : (
          <div className="p-10 text-center text-sm text-muted-foreground">
            No feature flags configured. Add one via the API at{" "}
            <code>POST /v1/admin/feature-flags</code>.
          </div>
        )}
      </div>
    </div>
  );
}
