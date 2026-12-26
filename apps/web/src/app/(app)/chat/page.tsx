"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { MessageSquare, Sparkles, ArrowRight, Send, Loader2 } from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import { useSendChat } from "@/lib/hooks/use-chat";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { useToast } from "@/components/ui/toast";
import { getErrorMessage } from "@/lib/errors";

const SUGGESTIONS = [
  "Summarize our recent incident response process",
  "What does our team know about authentication?",
  "Where are the design docs for the search system?",
  "Show me code style guidelines",
];

export default function ChatIndexPage() {
  const router = useRouter();
  const { user, currentWorkspace } = useAuth();
  const { toast } = useToast();
  const [prompt, setPrompt] = React.useState("");
  const send = useSendChat();

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!prompt.trim() || !currentWorkspace || !user) return;
    try {
      const res = await send.mutateAsync({
        query: prompt,
        workspace_id: currentWorkspace.id,
        stream: false,
      });
      router.push(`/chat/${res.conversation_id}`);
    } catch (err) {
      toast({
        title: "Could not start conversation",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  return (
    <div className="mx-auto flex min-h-[60vh] max-w-3xl flex-col items-center justify-center space-y-8">
      <div className="text-center">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-primary/10 text-primary">
          <Sparkles className="h-6 w-6" />
        </div>
        <h1 className="mt-4 text-3xl font-bold">Ask DocIntel</h1>
        <p className="mt-1 text-muted-foreground">
          Cited, grounded answers from your team&apos;s knowledge.
        </p>
      </div>

      <Card className="w-full">
        <CardHeader>
          <CardTitle className="text-base">Start a new conversation</CardTitle>
          <CardDescription>
            Ask in natural language. The AI will pull relevant chunks from your
            indexed documents and cite every claim.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={onSubmit} className="space-y-4">
            <Textarea
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="Ask anything…"
              className="min-h-[120px] text-base"
              autoFocus
            />
            <div className="flex items-center justify-between">
              <div className="text-xs text-muted-foreground">
                {currentWorkspace
                  ? `Workspace: ${currentWorkspace.name}`
                  : "No workspace selected"}
              </div>
              <Button type="submit" disabled={!prompt.trim() || send.isPending}>
                {send.isPending ? (
                  <>
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Asking…
                  </>
                ) : (
                  <>
                    <Send className="mr-2 h-4 w-4" /> Ask
                  </>
                )}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <div className="w-full space-y-2">
        <div className="text-sm font-medium text-muted-foreground">Try asking</div>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {SUGGESTIONS.map((s) => (
            <Button
              key={s}
              variant="outline"
              className="h-auto justify-start whitespace-normal text-left"
              onClick={() => {
                setPrompt(s);
              }}
            >
              <MessageSquare className="mr-2 h-4 w-4 shrink-0" />
              <span className="flex-1">{s}</span>
              <ArrowRight className="ml-2 h-3 w-3 opacity-50" />
            </Button>
          ))}
        </div>
      </div>

      {!currentWorkspace ? (
        <Alert>
          <AlertTitle>No workspace</AlertTitle>
          <AlertDescription>
            <Link href="/dashboard" className="text-primary underline">
              Create a workspace
            </Link>{" "}
            to start chatting.
          </AlertDescription>
        </Alert>
      ) : null}
    </div>
  );
}
