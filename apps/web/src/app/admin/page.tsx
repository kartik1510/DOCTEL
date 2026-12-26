/** Admin Dashboard — live stats from /v1/admin/dashboard/stats.

The previous build rendered hand-coded mock data (42 organizations, 1,250
users, etc.) — that surfaced as obviously fake data to any visitor. This
page now reads the live endpoint and renders real numbers.
*/

"use client";

import { useRouter } from "next/navigation";
import {
  Building2,
  Users,
  FileText,
  CheckCircle2,
  AlertTriangle,
  CircleDollarSign,
  Activity,
} from "lucide-react";
import { useAdminDashboardStats, useAdminAlerts } from "@/lib/hooks/use-misc";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

function StatCard({
  icon: Icon,
  label,
  value,
  hint,
  accent,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: string | number;
  hint?: string;
  accent?: string;
}) {
  return (
    <div className="rounded-lg border bg-card p-4">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-xs uppercase text-muted-foreground">{label}</div>
          <div className="text-2xl font-bold">{value}</div>
          {hint ? (
            <div className="mt-1 text-xs text-muted-foreground">{hint}</div>
          ) : null}
        </div>
        <Icon className={`h-6 w-6 ${accent ?? "text-muted-foreground"}`} />
      </div>
    </div>
  );
}

export default function AdminPage() {
  const router = useRouter();
  const { data: stats, isLoading, error } = useAdminDashboardStats();
  const { data: alerts } = useAdminAlerts();
  const openAlertCount = alerts?.filter((a) => a.status === "open").length ?? 0;

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Could not load dashboard stats</AlertTitle>
        <AlertDescription>
          The admin API requires the <code>admin.read</code> permission. Make
          sure your operator account has the role assigned.
        </AlertDescription>
      </Alert>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Dashboard</h1>
        <p className="text-muted-foreground">
          Live platform metrics from the admin API.
        </p>
      </div>

      {isLoading ? (
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-20 w-full" />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <StatCard
            icon={Building2}
            label="Organizations"
            value={stats?.organizations.total ?? 0}
            hint={`${stats?.organizations.active ?? 0} active`}
            accent="text-blue-600"
          />
          <StatCard
            icon={Users}
            label="Users"
            value={stats?.users.total ?? 0}
            accent="text-indigo-600"
          />
          <StatCard
            icon={FileText}
            label="Workspaces"
            value={stats?.workspaces.total ?? 0}
            accent="text-violet-600"
          />
          <StatCard
            icon={Activity}
            label="API requests (24h)"
            value={stats?.api_requests.count ?? 0}
            hint={`${stats?.api_requests.total ?? 0} total`}
            accent="text-emerald-600"
          />
          <StatCard
            icon={CircleDollarSign}
            label="Costs (this month)"
            value={`$${(stats?.costs.current_month ?? 0).toLocaleString()}`}
            accent="text-amber-600"
          />
          <StatCard
            icon={AlertTriangle}
            label="Open alerts"
            value={openAlertCount}
            hint={`${stats?.alerts.acknowledged ?? 0} acknowledged · ${stats?.alerts.resolved ?? 0} resolved`}
            accent="text-red-600"
          />
          <StatCard
            icon={CheckCircle2}
            label="AI requests (24h)"
            value={stats?.ai_requests.count ?? 0}
            hint={`${stats?.ai_requests.total ?? 0} total`}
            accent="text-fuchsia-600"
          />
        </div>
      )}

      <div className="rounded-lg border bg-card p-6">
        <h2 className="text-base font-semibold">Quick links</h2>
        <p className="text-sm text-muted-foreground">
          Jump straight to a working admin page.
        </p>
        <div className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2">
          <button
            type="button"
            onClick={() => router.push("/admin/api-keys")}
            className="rounded-md border p-3 text-left text-sm hover:bg-muted"
          >
            <div className="font-medium">API Keys</div>
            <div className="text-xs text-muted-foreground">
              Issue and revoke operator tokens.
            </div>
          </button>
          <button
            type="button"
            onClick={() => router.push("/admin/audit")}
            className="rounded-md border p-3 text-left text-sm hover:bg-muted"
          >
            <div className="font-medium">Audit Log</div>
            <div className="text-xs text-muted-foreground">
              Append-only event history.
            </div>
          </button>
          <button
            type="button"
            onClick={() => router.push("/admin/alerts")}
            className="rounded-md border p-3 text-left text-sm hover:bg-muted"
          >
            <div className="font-medium">Alerts</div>
            <div className="text-xs text-muted-foreground">
              Acknowledge and resolve platform alerts.
            </div>
          </button>
          <button
            type="button"
            onClick={() => router.push("/admin/health")}
            className="rounded-md border p-3 text-left text-sm hover:bg-muted"
          >
            <div className="font-medium">System Health</div>
            <div className="text-xs text-muted-foreground">
              Component liveness and latency.
            </div>
          </button>
        </div>
      </div>
    </div>
  );
}
