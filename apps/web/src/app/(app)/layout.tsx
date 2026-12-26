"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  LayoutDashboard,
  FileText,
  Search,
  MessageSquare,
  Plug,
  Settings,
  User,
  Shield,
  LogOut,
  ChevronDown,
  Building2,
} from "lucide-react";
import { useAuth, displayName, displayInitials } from "@/lib/auth-context";
import { useUIStore } from "@/store/ui";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { Spinner } from "@/components/ui/spinner";

interface NavItem {
  href: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  match: (path: string) => boolean;
}

const NAV: NavItem[] = [
  {
    href: "/dashboard",
    label: "Dashboard",
    icon: LayoutDashboard,
    match: (p) => p === "/dashboard",
  },
  {
    href: "/documents",
    label: "Documents",
    icon: FileText,
    match: (p) => p.startsWith("/documents"),
  },
  {
    href: "/search",
    label: "Search",
    icon: Search,
    match: (p) => p.startsWith("/search"),
  },
  {
    href: "/chat",
    label: "Ask",
    icon: MessageSquare,
    match: (p) => p.startsWith("/chat"),
  },
  {
    href: "/connectors",
    label: "Connectors",
    icon: Plug,
    match: (p) => p.startsWith("/connectors"),
  },
  {
    href: "/settings",
    label: "Settings",
    icon: Settings,
    match: (p) => p.startsWith("/settings"),
  },
];

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, org, workspaces, currentWorkspace, setCurrentWorkspace, logout, isReady, isLoading, isPrincipalLoading } =
    useAuth();
  const sidebarOpen = useUIStore((s) => s.sidebarOpen);
  const setSidebarOpen = useUIStore((s) => s.setSidebarOpen);

  // Show a spinner while the session is being resolved from storage,
  // or while the principal (user/org/workspaces) is being fetched.
  // This prevents the blank-page flash that previously occurred when
  // isReady=true but user=null during the async loadPrincipal call.
  if (!isReady || isPrincipalLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner size={28} />
      </div>
    );
  }
  if (!user) {
    return null; // redirect is in-flight
  }

  return (
    <div className="flex min-h-screen bg-background">
      {/* Mobile overlay — closes the drawer when tapped */}
      {sidebarOpen ? (
        <button
          type="button"
          aria-label="Close navigation"
          onClick={() => setSidebarOpen(false)}
          className="fixed inset-0 z-40 bg-black/40 md:hidden"
        />
      ) : null}

      {/* Sidebar — on desktop it docks inline; on mobile it slides over the
          content as a drawer. The same `sidebarOpen` toggle controls both. */}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-50 flex flex-col border-r bg-card transition-all md:sticky md:top-0 md:h-screen md:translate-x-0",
          sidebarOpen
            ? "w-64 translate-x-0"
            : "-translate-x-full md:w-16 md:translate-x-0",
        )}
      >
        <div className="flex h-14 items-center gap-2 border-b px-4">
          <Link
            href="/dashboard"
            className="flex items-center gap-2"
            aria-label="DocIntel home"
          >
            <div className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
              <Shield className="h-4 w-4" />
            </div>
            {sidebarOpen ? (
              <span className="text-lg font-semibold">DocIntel</span>
            ) : null}
          </Link>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto p-2">
          {NAV.map((item) => {
            const active = item.match(pathname);
            const Icon = item.icon;
            const link = (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors",
                  active
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground",
                )}
                aria-current={active ? "page" : undefined}
              >
                <Icon className="h-4 w-4 shrink-0" />
                {sidebarOpen ? <span>{item.label}</span> : null}
              </Link>
            );
            return sidebarOpen ? (
              <div key={item.href}>{link}</div>
            ) : (
              <Tooltip key={item.href}>
                <TooltipTrigger asChild>{link}</TooltipTrigger>
                <TooltipContent side="right">{item.label}</TooltipContent>
              </Tooltip>
            );
          })}

          {user.permissions?.includes("admin.read") ? (
            <>
              <div className="my-2 border-t" />
              {sidebarOpen ? (
                <div className="px-3 pt-2 text-xs font-semibold uppercase text-muted-foreground">
                  Admin
                </div>
              ) : null}
              {(() => {
                const link = (
                  <Link
                    href="/admin"
                    className={cn(
                      "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors",
                      pathname.startsWith("/admin")
                        ? "bg-primary text-primary-foreground"
                        : "text-muted-foreground hover:bg-muted hover:text-foreground",
                    )}
                  >
                    <Shield className="h-4 w-4 shrink-0" />
                    {sidebarOpen ? <span>Admin Console</span> : null}
                  </Link>
                );
                return sidebarOpen ? (
                  <div>{link}</div>
                ) : (
                  <Tooltip>
                    <TooltipTrigger asChild>{link}</TooltipTrigger>
                    <TooltipContent side="right">Admin Console</TooltipContent>
                  </Tooltip>
                );
              })()}
            </>
          ) : null}
        </nav>

        <div className="border-t p-2">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                className={cn(
                  "flex w-full items-center gap-2 rounded-md px-2 py-2 text-left hover:bg-muted",
                  !sidebarOpen && "justify-center",
                )}
              >
                <Avatar className="h-8 w-8">
                  <AvatarFallback>
                    {displayInitials(user)}
                  </AvatarFallback>
                </Avatar>
                {sidebarOpen ? (
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium">
                      {org?.name ?? "Organization"}
                    </div>
                    <div className="truncate text-xs text-muted-foreground">
                      {currentWorkspace?.name ?? "No workspace"}
                    </div>
                  </div>
                ) : null}
                {sidebarOpen ? <ChevronDown className="h-4 w-4" /> : null}
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              <DropdownMenuLabel>{org?.name ?? "Organization"}</DropdownMenuLabel>
              {workspaces.length > 0 ? (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">
                    Switch workspace
                  </DropdownMenuLabel>
                  {workspaces.map((w) => (
                    <DropdownMenuItem
                      key={w.id}
                      onClick={() => setCurrentWorkspace(w)}
                    >
                      <Building2 className="mr-2 h-4 w-4" />
                      {w.name}
                      {currentWorkspace?.id === w.id ? (
                        <Badge variant="secondary" className="ml-auto text-[10px]">
                          current
                        </Badge>
                      ) : null}
                    </DropdownMenuItem>
                  ))}
                  <DropdownMenuSeparator />
                </>
              ) : null}
              <DropdownMenuItem onClick={() => router.push("/profile")}>
                <User className="mr-2 h-4 w-4" /> Profile
              </DropdownMenuItem>
              <DropdownMenuItem onClick={() => router.push("/settings")}>
                <Settings className="mr-2 h-4 w-4" /> Settings
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem
                onClick={() => logout()}
                disabled={isLoading}
                className="text-destructive focus:text-destructive"
              >
                <LogOut className="mr-2 h-4 w-4" /> Sign out
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </aside>

      {/* Main column */}
      <div className="flex flex-1 flex-col">
        {/* Topbar */}
        <header className="flex h-14 items-center justify-between gap-4 border-b bg-card px-4">
          <div className="flex items-center gap-3">
            <Button
              variant="ghost"
              size="icon"
              onClick={() => setSidebarOpen(!sidebarOpen)}
              aria-label="Toggle sidebar"
            >
              <svg
                className="h-5 w-5"
                fill="none"
                stroke="currentColor"
                viewBox="0 0 24 24"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={2}
                  d="M4 6h16M4 12h16M4 18h16"
                />
              </svg>
            </Button>
            {currentWorkspace ? (
              <div className="flex items-center gap-2 text-sm text-muted-foreground">
                <Building2 className="h-4 w-4" />
                <span className="font-medium text-foreground">
                  {currentWorkspace.name}
                </span>
              </div>
            ) : null}
          </div>
          <div className="flex items-center gap-2">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  className="gap-2"
                  aria-label="Open user menu"
                >
                  <Avatar className="h-7 w-7">
                    <AvatarFallback>
                      {displayInitials(user)}
                    </AvatarFallback>
                  </Avatar>
                  <span className="hidden text-sm sm:inline">
                    {displayName(user)}
                  </span>
                  <ChevronDown className="h-3 w-3" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-56">
                <DropdownMenuLabel className="flex flex-col">
                  <span className="font-medium">{displayName(user)}</span>
                  {user.email ? (
                    <span className="text-xs font-normal text-muted-foreground">
                      {user.email}
                    </span>
                  ) : null}
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuItem onClick={() => router.push("/profile")}>
                  <User className="mr-2 h-4 w-4" /> Profile
                </DropdownMenuItem>
                <DropdownMenuItem onClick={() => router.push("/settings")}>
                  <Settings className="mr-2 h-4 w-4" /> Settings
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem
                  onClick={() => logout()}
                  disabled={isLoading}
                  className="text-destructive focus:text-destructive"
                >
                  <LogOut className="mr-2 h-4 w-4" /> Sign out
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </header>

        <main className="flex-1 overflow-y-auto p-4 md:p-6">{children}</main>
      </div>
    </div>
  );
}
