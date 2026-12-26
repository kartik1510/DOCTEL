"use client";

import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import {
  ArrowLeft,
  Send,
  Loader2,
  Bot,
  User,
  Sparkles,
  FileText,
  ExternalLink,
  Copy,
  Check,
  Trash2,
} from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import {
  useConversation,
  useConversationMessages,
  useDeleteConversation,
  streamChat,
  type StreamEvent,
} from "@/lib/hooks/use-chat";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { getErrorMessage } from "@/lib/errors";
import type { ChatMessage, Citation } from "@/lib/hooks/use-chat";

export default function ChatConversationPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const router = useRouter();
  const { currentWorkspace } = useAuth();
  const { toast } = useToast();
  const { data: conv, isLoading: loadingConv } = useConversation(id);
  const { data: messages, isLoading: loadingMsgs } =
    useConversationMessages(id);
  const del = useDeleteConversation();
  const [draft, setDraft] = React.useState("");
  const [streaming, setStreaming] = React.useState(false);
  const [streamed, setStreamed] = React.useState<ChatMessage | null>(null);
  const [copied, setCopied] = React.useState(false);
  const abortRef = React.useRef<AbortController | null>(null);
  const scrollRef = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    return () => abortRef.current?.abort();
  }, []);

  React.useEffect(() => {
    // auto-scroll to bottom on new content
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, streamed?.content]);

  async function onSend() {
    if (!draft.trim() || !currentWorkspace || streaming) return;
    const userText = draft.trim();
    setDraft("");
    setStreamed({
      message_id: "streaming",
      conversation_id: id,
      role: "assistant",
      content: "",
      created_at: new Date().toISOString(),
      message_order: 9999,
    });
    setStreaming(true);
    abortRef.current = new AbortController();
    let acc = "";
    let convId = id;
    try {
      const stream = streamChat(
        {
          query: userText,
          conversation_id: id,
          workspace_id: currentWorkspace.id,
          stream: true,
          retrieve_context: true,
        },
        abortRef.current.signal,
      );
      for await (const ev of stream) {
        if (ev.type === "delta" && ev.content) {
          acc += ev.content;
          setStreamed((prev) =>
            prev ? { ...prev, content: acc } : prev,
          );
        } else if (ev.type === "final" && ev.conversation_id) {
          convId = ev.conversation_id;
        } else if (ev.type === "error") {
          throw new Error(ev.error || "Stream error");
        }
      }
      // refresh messages from server
      router.refresh();
    } catch (err) {
      toast({
        title: "Streaming failed",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    } finally {
      setStreaming(false);
      setStreamed(null);
      if (convId !== id) {
        router.replace(`/chat/${convId}`);
      }
    }
  }

  function copyText(text: string) {
    navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  async function onDelete() {
    if (!confirm("Delete this conversation? This cannot be undone.")) return;
    try {
      await del.mutateAsync(id);
      toast({ title: "Conversation deleted", variant: "success" });
      router.push("/chat");
    } catch (err) {
      toast({
        title: "Could not delete",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  if (loadingConv || loadingMsgs) {
    return (
      <div className="space-y-3">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-32 w-full" />
      </div>
    );
  }

  const allMessages: ChatMessage[] = [
    ...(messages ?? []),
    ...(streamed ? [streamed] : []),
  ];

  return (
    <div className="flex h-[calc(100vh-7rem)] flex-col space-y-4">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Button asChild variant="ghost" size="sm">
            <Link href="/chat">
              <ArrowLeft className="mr-2 h-3 w-3" /> Back
            </Link>
          </Button>
          <div>
            <h1 className="text-lg font-semibold">Conversation</h1>
            <p className="text-xs text-muted-foreground">
              <code>{id.slice(0, 8)}</code>
            </p>
          </div>
        </div>
        <Button
          variant="ghost"
          size="sm"
          className="text-destructive"
          onClick={onDelete}
          disabled={del.isPending}
        >
          <Trash2 className="mr-2 h-3 w-3" /> Delete
        </Button>
      </div>

      <Card className="flex-1 overflow-hidden">
        <ScrollArea
          ref={scrollRef}
          className="h-full px-4 py-4"
        >
          {allMessages.length === 0 ? (
            <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
              No messages yet — ask a question below.
            </div>
          ) : (
            <ul className="space-y-4">
              {allMessages.map((m, i) => (
                <li key={m.message_id ?? i}>
                  <MessageBubble
                    message={m}
                    onCopy={copyText}
                    copied={copied}
                  />
                </li>
              ))}
              {streaming ? (
                <li className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Loader2 className="h-3 w-3 animate-spin" />
                  DocIntel is thinking…
                </li>
              ) : null}
            </ul>
          )}
        </ScrollArea>
      </Card>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSend();
        }}
        className="flex items-end gap-2"
      >
        <Textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Ask a follow-up…"
          className="min-h-[60px] flex-1"
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              onSend();
            }
          }}
          disabled={streaming}
        />
        <Button
          type="submit"
          size="lg"
          disabled={streaming || !draft.trim()}
        >
          {streaming ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Send className="h-4 w-4" />
          )}
        </Button>
      </form>
    </div>
  );
}

function MessageBubble({
  message,
  onCopy,
  copied,
}: {
  message: ChatMessage;
  onCopy: (text: string) => void;
  copied: boolean;
}) {
  const isUser = message.role === "user";
  const citations: Citation[] = (message.citations ?? []) as Citation[];
  // Resolve citation document_id → human-readable title/filename.
  // Cached for the session so each id is fetched at most once.
  const docNames = useDocNames(citations.map((c) => c.document_id));
  return (
    <div className={`flex gap-3 ${isUser ? "justify-end" : "justify-start"}`}>
      {!isUser ? (
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
          <Bot className="h-4 w-4" />
        </div>
      ) : null}
      <div
        className={`max-w-[80%] space-y-2 rounded-lg border p-3 ${
          isUser
            ? "bg-primary text-primary-foreground"
            : "bg-muted/30"
        }`}
      >
        {isUser ? (
          <p className="whitespace-pre-wrap text-sm">{message.content}</p>
        ) : (
          <>
            <p className="whitespace-pre-wrap text-sm">
              {message.content || (
                <span className="inline-flex items-center gap-1 text-muted-foreground">
                  <Sparkles className="h-3 w-3 animate-pulse" /> generating…
                </span>
              )}
            </p>
            {citations.length > 0 ? (
              <div className="space-y-1 border-t pt-2">
                <div className="text-xs font-semibold text-muted-foreground">
                  Citations
                </div>
                <ul className="space-y-1">
                  {citations.map((c, i) => (
                    <li key={i} className="text-xs">
                      <Link
                        href={`/documents/${c.document_id}`}
                        className="flex items-center gap-1 text-primary hover:underline"
                      >
                        <FileText className="h-3 w-3" />
                        <span>
                          {docNames.get(c.document_id) ??
                            c.document_id.slice(0, 8)}
                        </span>
                        {c.page_number != null ? (
                          <Badge variant="outline" className="text-[10px]">
                            p.{c.page_number}
                          </Badge>
                        ) : null}
                        <ExternalLink className="h-3 w-3" />
                      </Link>
                      {c.cited_text ? (
                        <p className="mt-1 line-clamp-2 text-muted-foreground">
                          &ldquo;{c.cited_text}&rdquo;
                        </p>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </>
        )}
        <div className="flex items-center justify-between gap-2 text-xs opacity-70">
          <span>{new Date(message.created_at).toLocaleTimeString()}</span>
          {!isUser ? (
            <button
              type="button"
              className="inline-flex items-center gap-1 rounded hover:bg-background/50"
              onClick={() => onCopy(message.content)}
              aria-label="Copy message"
            >
              {copied ? (
                <Check className="h-3 w-3" />
              ) : (
                <Copy className="h-3 w-3" />
              )}
            </button>
          ) : null}
        </div>
      </div>
      {isUser ? (
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-muted">
          <User className="h-4 w-4" />
        </div>
      ) : null}
    </div>
  );
}


// Cache of document_id → "filename (title)" for the lifetime of the
// page. We resolve a citation to its filename first because the title
// can still be "untitled" if the PDF carried that in its /Title.
const _docNameCache = new Map<string, string>();

function useDocNames(ids: Array<string>): Map<string, string> {
  const [map, setMap] = React.useState<Map<string, string>>(
    () => new Map(_docNameCache),
  );
  React.useEffect(() => {
    let cancelled = false;
    const missing = Array.from(new Set(ids)).filter(
      (id) => id && !_docNameCache.has(id),
    );
    if (!missing.length) return;
    (async () => {
      const updates: Array<[string, string]> = [];
      await Promise.all(
        missing.map(async (id) => {
          try {
            const { apiClient } = await import("@/lib/api-client");
            const doc = await apiClient.get<{
              title?: string;
              filename?: string;
            }>(`/v1/documents/${id}`);
            const name = doc.filename || doc.title;
            if (name) {
              _docNameCache.set(id, name);
              updates.push([id, name]);
            }
          } catch {
            // ignore — citation will fall back to the id prefix
          }
        }),
      );
      if (!cancelled && updates.length) {
        setMap((prev) => {
          const next = new Map(prev);
          for (const [k, v] of updates) next.set(k, v);
          return next;
        });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [ids.join(",")]);
  return map;
}
