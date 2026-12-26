"use client";

import * as React from "react";
import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { MessageSquare, Plus, Trash2, Loader2, AlertTriangle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import {
  useConversations,
  useDeleteConversation,
  type ConversationListItem,
} from "@/lib/hooks/use-chat";
import { cn } from "@/lib/utils";

interface ConversationSidebarProps {
  className?: string;
}

export function ConversationSidebar({ className }: ConversationSidebarProps) {
  const { data, isLoading, error } = useConversations();
  const params = useParams<{ id?: string }>();
  const pathname = usePathname();
  const router = useRouter();
  const del = useDeleteConversation();
  const { toast } = useToast();
  const activeId = params.id ?? null;

  const items = data?.conversations ?? [];

  async function onDelete(item: ConversationListItem, ev: React.MouseEvent) {
    ev.preventDefault();
    ev.stopPropagation();
    if (!confirm(`Delete "${item.title ?? "this conversation"}"? This cannot be undone.`)) {
      return;
    }
    const wasActive = activeId === item.conversation_id;
    try {
      await del.mutateAsync(item.conversation_id);
      toast({ title: "Conversation deleted", variant: "success" });
      if (wasActive && pathname.startsWith("/chat/")) {
        router.replace("/chat");
      }
    } catch (err) {
      toast({
        title: "Could not delete",
        description: err instanceof Error ? err.message : String(err),
        variant: "destructive",
      });
    }
  }

  return (
    <aside
      className={cn(
        "flex w-72 shrink-0 flex-col border-r bg-card",
        className,
      )}
      aria-label="Conversation history"
    >
      <div className="flex h-14 items-center justify-between border-b px-3">
        <span className="text-sm font-semibold">Conversations</span>
        <Button asChild variant="outline" size="sm" aria-label="Start new conversation">
          <Link href="/chat">
            <Plus className="mr-1 h-3 w-3" /> New
          </Link>
        </Button>
      </div>

      <div className="flex-1 overflow-y-auto p-2">
        {isLoading ? (
          <div className="space-y-2">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-14 w-full" />
            ))}
          </div>
        ) : error ? (
          <div className="space-y-2 p-3 text-xs">
            <div className="flex items-start gap-2 text-destructive">
              <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
              <span>Could not load conversations.</span>
            </div>
            <p className="text-muted-foreground">
              Make sure the API is running and you&apos;re signed in.
            </p>
          </div>
        ) : items.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center px-4 py-8 text-center text-sm text-muted-foreground">
            <MessageSquare className="mb-2 h-6 w-6 opacity-50" />
            No conversations yet.
            <Link
              href="/chat"
              className="mt-3 text-primary underline-offset-4 hover:underline"
            >
              Start one →
            </Link>
          </div>
        ) : (
          <ul className="space-y-1">
            {items.map((item) => (
              <li key={item.conversation_id}>
                <Link
                  href={`/chat/${item.conversation_id}`}
                  className={cn(
                    "group flex items-start gap-2 rounded-md border px-2 py-2 text-sm transition-colors hover:bg-muted",
                    activeId === item.conversation_id && "border-primary bg-muted",
                  )}
                >
                  <MessageSquare
                    className={cn(
                      "mt-0.5 h-3 w-3 shrink-0",
                      activeId === item.conversation_id
                        ? "text-primary"
                        : "text-muted-foreground",
                    )}
                  />
                  <div className="flex-1 overflow-hidden">
                    <div className="truncate font-medium">
                      {item.title ?? `Conversation ${item.conversation_id.slice(0, 8)}`}
                    </div>
                    <div className="mt-0.5 flex items-center gap-2 text-[10px] text-muted-foreground">
                      <span>{item.message_count} msg</span>
                      <span aria-hidden>·</span>
                      <span>{formatRelativeTime(item.updated_at)}</span>
                    </div>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-6 w-6 shrink-0 opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
                    onClick={(e) => onDelete(item, e)}
                    disabled={del.isPending}
                    aria-label={`Delete ${item.title ?? "conversation"}`}
                  >
                    {del.isPending ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <Trash2 className="h-3 w-3 text-destructive" />
                    )}
                  </Button>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </aside>
  );
}

function formatRelativeTime(iso: string): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const now = Date.now();
  const seconds = Math.floor((now - then) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d ago`;
  return new Date(iso).toLocaleDateString();
}
