/** Admin Quotas — live CRUD against /v1/admin/quotas.

The previous build rendered a static "(Editor will render here.)"
placeholder. This page reads real quotas from the API and allows the
operator to patch the limit_value / enabled toggle.
*/

"use client";

import * as React from "react";
import { Shield, AlertCircle } from "lucide-react";
import { useQuotas, useUpdateQuota } from "@/lib/hooks/use-misc";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { useToast } from "@/components/ui/toast";
import { getErrorMessage } from "@/lib/errors";

export default function QuotasPage() {
  const { data, isLoading, error } = useQuotas();
  const update = useUpdateQuota();
  const { toast } = useToast();
  const [editing, setEditing] = React.useState<string | null>(null);
  const [draft, setDraft] = React.useState<{ limit: string; enabled: boolean }>({
    limit: "",
    enabled: false,
  });

  async function save(id: string) {
    try {
      await update(id, {
        limit_value: parseInt(draft.limit, 10),
        enabled: draft.enabled,
      });
      toast({ title: "Quota updated", variant: "success" });
      setEditing(null);
    } catch (err) {
      toast({
        title: "Could not update quota",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertCircle className="h-4 w-4" />
        <AlertTitle>Could not load quotas</AlertTitle>
        <AlertDescription>
          The admin API requires the <code>admin.quotas.read</code> permission.
        </AlertDescription>
      </Alert>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Quotas</h1>
        <p className="text-muted-foreground">
          Per-tenant limits for usage metrics.
        </p>
      </div>

      <div className="rounded-lg border bg-card">
        <div className="grid grid-cols-12 gap-2 border-b p-3 text-xs font-medium uppercase text-muted-foreground">
          <div className="col-span-3">Scope</div>
          <div className="col-span-3">Metric</div>
          <div className="col-span-2">Limit</div>
          <div className="col-span-2">Status</div>
          <div className="col-span-2 text-right">Actions</div>
        </div>
        {isLoading ? (
          <div className="space-y-2 p-3">
            {Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : data && data.length > 0 ? (
          data.map((q) => (
            <div
              key={q.id}
              className="grid grid-cols-12 items-center gap-2 border-b p-3 text-sm last:border-b-0"
            >
              <div className="col-span-3 font-mono text-xs">{q.scope}</div>
              <div className="col-span-3 font-mono text-xs">{q.metric}</div>
              <div className="col-span-2">
                {editing === q.id ? (
                  <Input
                    type="number"
                    value={draft.limit}
                    onChange={(e) =>
                      setDraft((d) => ({ ...d, limit: e.target.value }))
                    }
                    className="h-8"
                  />
                ) : (
                  q.limit_value.toLocaleString()
                )}
              </div>
              <div className="col-span-2">
                <Badge variant={q.enabled ? "success" : "secondary"}>
                  {q.enabled ? "Enabled" : "Disabled"}
                </Badge>
              </div>
              <div className="col-span-2 text-right">
                {editing === q.id ? (
                  <Button
                    size="sm"
                    onClick={() => save(q.id)}
                    disabled={Number.isNaN(parseInt(draft.limit, 10))}
                  >
                    Save
                  </Button>
                ) : (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setEditing(q.id);
                      setDraft({
                        limit: String(q.limit_value),
                        enabled: q.enabled,
                      });
                    }}
                  >
                    Edit
                  </Button>
                )}
              </div>
            </div>
          ))
        ) : (
          <div className="p-10 text-center text-sm text-muted-foreground">
            No quotas configured. Add one via the API at{" "}
            <code>POST /v1/admin/quotas</code>.
          </div>
        )}
      </div>
    </div>
  );
}
