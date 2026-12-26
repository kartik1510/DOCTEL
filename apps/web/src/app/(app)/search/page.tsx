"use client";

import * as React from "react";
import Link from "next/link";
import {
  Search as SearchIcon,
  FileText,
  Sparkles,
  Loader2,
  Hash,
  ExternalLink,
} from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import { useRetrieve, apiClient } from "@/lib/hooks/use-search";
import type { SearchChunk } from "@/lib/hooks/use-search";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { getErrorMessage } from "@/lib/errors";

const SUGGESTIONS = [
  "How do I deploy the API?",
  "Where is the auth code?",
  "Show me the runbook for the database",
  "Architecture overview",
];

export default function SearchPage() {
  const { currentWorkspace } = useAuth();
  const [query, setQuery] = React.useState("");
  const [submitted, setSubmitted] = React.useState("");
  const retrieve = useRetrieve();
  const [results, setResults] = React.useState<SearchChunk[] | null>(null);
  // The server now returns a per-query confidence floor. If the top
  // candidate falls below it, treat the result set as "no relevant
  // results" — the old behaviour was to show all 10 chunks with a
  // min-max-normalised "% match" badge, which told users nothing.
  const [hasRelevant, setHasRelevant] = React.useState(true);

  async function onSearch(q: string) {
    if (!q.trim()) return;
    setSubmitted(q);
    try {
      const res = await retrieve.mutateAsync({
        query: q,
        workspace_id: currentWorkspace?.id,
        top_k: 10,
      });
      const rawResults = res.results ?? [];
      const mapped: SearchChunk[] = rawResults.map((r) => ({
        chunk_id: r.chunk_id,
        document_id: r.document_id,
        // Page numbers now arrive from the chunker; show "?" rather
        // than nothing if the document is text-only (no pages).
        page_number: r.page_number ?? undefined,
        // Use the reranker's real confidence, not the compressor's
        // min-max importance. Importance was 0..1 *within this result
        // set*, which made it useless for cross-query comparison.
        score: r.importance_score,
        confidence_score: r.confidence_score ?? r.importance_score,
        cited_text: r.original_content ?? r.content,
        metadata: r.metadata,
      }));
      // Best-effort: enrich with document_name (cached per session).
      const docIds = Array.from(
        new Set(mapped.map((c) => c.document_id)),
      ).filter(Boolean);
      const docNameMap = new Map<string, string>();
      if (docIds.length) {
        await Promise.all(
          docIds.map(async (id) => {
            try {
              const doc = await apiClient.get<{ title?: string; filename?: string }>(
                `/v1/documents/${id}`,
              );
              // Filename first, title second — title can still be
              // "untitled" if the PDF carries that as its /Title.
              const name = doc.filename || doc.title;
              if (name) docNameMap.set(id, name);
            } catch {
              /* swallow — fall back to id */
            }
          }),
        );
      }
      for (const c of mapped) {
        const name = docNameMap.get(c.document_id);
        if (name) c.document_name = name;
      }
      setResults(mapped);
      // The server tells us directly whether anything cleared its
      // relevance floor for this query.
      setHasRelevant((res as any).has_relevant_results !== false);
    } catch {
      setResults([]);
      setHasRelevant(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Search</h1>
        <p className="text-muted-foreground">
          Hybrid retrieval over your indexed documents. BM25 + dense + rerank.
        </p>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSearch(query);
        }}
        className="flex gap-2"
      >
        <div className="relative flex-1">
          <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="What are you looking for?"
            className="h-12 pl-9 text-base"
            autoFocus
          />
        </div>
        <Button
          type="submit"
          size="lg"
          disabled={retrieve.isPending || !query.trim()}
        >
          {retrieve.isPending ? (
            <>
              <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Searching…
            </>
          ) : (
            <>
              <Sparkles className="mr-2 h-4 w-4" /> Search
            </>
          )}
        </Button>
      </form>

      {retrieve.error ? (
        <Alert variant="destructive">
          <AlertTitle>Search failed</AlertTitle>
          <AlertDescription>
            {getErrorMessage(retrieve.error)}
          </AlertDescription>
        </Alert>
      ) : null}

      {!submitted ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Try a query</CardTitle>
            <CardDescription>
              Or click a suggestion to get started.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="flex flex-wrap gap-2">
              {SUGGESTIONS.map((s) => (
                <Button
                  key={s}
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setQuery(s);
                    onSearch(s);
                  }}
                >
                  {s}
                </Button>
              ))}
            </div>
          </CardContent>
        </Card>
      ) : retrieve.isPending ? (
        <div className="space-y-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-32 w-full" />
          ))}
        </div>
      ) : results && (results.length === 0 || !hasRelevant) ? (
        <EmptyState
          icon={<SearchIcon className="h-8 w-8" />}
          title="No relevant results"
          description={
            hasRelevant
              ? `No documents matched "${submitted}". Try a different query or upload more documents.`
              : `Your query "${submitted}" didn't match anything in this workspace closely enough to be useful. Try rephrasing, broadening the terms, or uploading a document that covers the topic.`
          }
          action={
            <Button asChild variant="outline">
              <Link href="/documents/upload">Upload documents</Link>
            </Button>
          }
        />
      ) : results ? (
        <div className="space-y-3">
          <div className="text-sm text-muted-foreground">
            {results.length} result{results.length === 1 ? "" : "s"} for{" "}
            <span className="font-medium text-foreground">
              &ldquo;{submitted}&rdquo;
            </span>
          </div>
          {results.map((chunk, i) => (
            <SearchResultCard key={`${chunk.chunk_id}-${i}`} chunk={chunk} />
          ))}
        </div>
      ) : null}
    </div>
  );
}

function SearchResultCard({ chunk }: { chunk: SearchChunk }) {
  return (
    <Card>
      <CardContent className="space-y-2 p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2">
            <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
            <Link
              href={`/documents/${chunk.document_id}`}
              className="truncate text-sm font-medium hover:underline"
            >
              {chunk.document_name || chunk.document_id}
            </Link>
            {chunk.page_number != null ? (
              <Badge variant="outline" className="text-[10px]">
                p.{chunk.page_number}
              </Badge>
            ) : null}
            {chunk.confidence_score != null ? (
              <Badge variant="secondary" className="text-[10px]">
                {Math.round(chunk.confidence_score * 100)}% match
              </Badge>
            ) : null}
          </div>
          <Button asChild variant="ghost" size="sm">
            <Link href={`/documents/${chunk.document_id}`}>
              Open <ExternalLink className="ml-1 h-3 w-3" />
            </Link>
          </Button>
        </div>
        <p className="line-clamp-4 text-sm text-foreground/90">
          {chunk.cited_text}
        </p>
        <div className="flex items-center gap-3 text-xs text-muted-foreground">
          <span className="flex items-center gap-1">
            <Hash className="h-3 w-3" />
            {chunk.chunk_id.slice(0, 8)}
          </span>
          <span>Score: {chunk.score.toFixed(3)}</span>
        </div>
      </CardContent>
    </Card>
  );
}
