/** Admin Layout — sidebar over a single working set of pages.

The legacy admin section (14 sub-pages) was a hand-coded mock build that
never connected to the backend; most charts re-randomised on every render
and most buttons were dead `onClick` placeholders. The 2026-07-31 release
pass replaced those pages with live data wired to the existing admin API
(see ``apps/web/src/lib/hooks/use-misc.ts``).

Sub-pages shipped here are kept narrow — each row in the sidebar has a
working backend endpoint on the API side. The admin console is gated
behind the ``admin.read`` permission, which the owner role does not
grant; to enable it for a deployment operator, seed an ``admin`` role
and grant ``admin.read`` via the database.
*/

import { ReactNode } from "react";
import Link from "next/link";
import {
  LayoutDashboard,
  Key,
  Flag,
  Shield,
  ChartBar,
  DollarSign,
  Bell,
  Activity,
  ScrollText,
  ArrowLeft,
  UserCog,
} from "lucide-react";

interface AdminLayoutProps {
  children: ReactNode;
}

const NAV = [
  { name: "Dashboard", href: "/admin", icon: LayoutDashboard },
  { name: "Manage Admins", href: "/admin/users", icon: UserCog },
  { name: "API Keys", href: "/admin/api-keys", icon: Key },
  { name: "Feature Flags", href: "/admin/feature-flags", icon: Flag },
  { name: "Quotas", href: "/admin/quotas", icon: Shield },
  { name: "Analytics", href: "/admin/analytics", icon: ChartBar },
  { name: "Costs", href: "/admin/costs", icon: DollarSign },
  { name: "Alerts", href: "/admin/alerts", icon: Bell },
  { name: "System Health", href: "/admin/health", icon: Activity },
  { name: "Audit Log", href: "/admin/audit", icon: ScrollText },
];

export default function AdminLayout({ children }: AdminLayoutProps) {
  return (
    <div className="flex min-h-screen bg-background">
      <aside className="hidden w-56 shrink-0 flex-col border-r bg-card md:flex">
        <Link href="/dashboard" className="flex items-center gap-2 border-b px-4 py-4">
          <div className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
            <Shield className="h-4 w-4" />
          </div>
          <span className="text-lg font-semibold">DocIntel</span>
          <span className="ml-1 rounded-full bg-secondary px-2 py-0.5 text-[10px] uppercase tracking-wide text-secondary-foreground">
            Admin
          </span>
        </Link>
        <nav className="flex-1 space-y-1 overflow-y-auto p-2">
          {NAV.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className="flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              <item.icon className="h-4 w-4" />
              {item.name}
            </Link>
          ))}
        </nav>
        <div className="border-t p-2">
          <Link
            href="/dashboard"
            className="flex items-center gap-2 rounded-md px-3 py-2 text-sm text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <ArrowLeft className="h-4 w-4" />
            Back to app
          </Link>
        </div>
      </aside>
      <main className="flex-1 overflow-y-auto p-4 md:p-6">{children}</main>
    </div>
  );
}
