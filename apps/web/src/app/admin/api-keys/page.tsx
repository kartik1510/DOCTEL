/** Admin API Keys — live CRUD against /v1/admin/api-keys.

The previous build rendered three hardcoded ``di_abc123`` keys and a
``Create API Key`` button that fired an ``alert()``. This page reads
real keys from the API and wires create / revoke through the documented
mutations.
*/

"use client";

import * as React from "react";
import {
  Key,
  Plus,
  Trash2,
  Copy,
  Check,
  AlertCircle,
} from "lucide-react";
import {
  useApiKeys,
  useCreateApiKey,
  useRevokeApiKey,
  type ApiKey,
} from "@/lib/hooks/use-misc";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { useToast } from "@/components/ui/toast";
import { getErrorMessage } from "@/lib/errors";

export default function ApiKeysPage() {
  const { data, isLoading, error } = useApiKeys();
  const create = useCreateApiKey();
  const revoke = useRevokeApiKey();
  const { toast } = useToast();
  const [open, setOpen] = React.useState(false);
  const [name, setName] = React.useState("");
  const [scopes, setScopes] = React.useState("read,write");
  const [issued, setIssued] = React.useState<{ name: string; secret: string } | null>(null);
  const [copied, setCopied] = React.useState(false);

  async function submit() {
    try {
      const result = await create({
        name: name.trim(),
        scopes: scopes
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      });
      setIssued({ name: result.name, secret: result.secret });
      setName("");
      setOpen(false);
    } catch (err) {
      toast({
        title: "Could not create API key",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  async function revokeKey(k: ApiKey) {
    if (!confirm(`Revoke "${k.name}"? This cannot be undone.`)) return;
    try {
      await revoke(k.id);
      toast({ title: "API key revoked", variant: "success" });
    } catch (err) {
      toast({
        title: "Could not revoke",
        description: getErrorMessage(err),
        variant: "destructive",
      });
    }
  }

  function copySecret() {
    if (!issued) return;
    navigator.clipboard.writeText(issued.secret);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertCircle className="h-4 w-4" />
        <AlertTitle>Could not load API keys</AlertTitle>
        <AlertDescription>
          The admin API requires the <code>admin.api_keys.read</code>{" "}
          permission. If you just revoked your own session, sign out and
          sign back in.
        </AlertDescription>
      </Alert>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">API Keys</h1>
          <p className="text-muted-foreground">
            Issue and revoke operator tokens for the admin API.
          </p>
        </div>
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogTrigger asChild>
            <Button>
              <Plus className="mr-2 h-4 w-4" />
              New API key
            </Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Create API key</DialogTitle>
              <DialogDescription>
                The secret is shown once. Copy it before closing this dialog.
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-3">
              <div className="space-y-1.5">
                <Label>Name</Label>
                <Input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. CI pipeline"
                />
              </div>
              <div className="space-y-1.5">
                <Label>Scopes (comma-separated)</Label>
                <Input
                  value={scopes}
                  onChange={(e) => setScopes(e.target.value)}
                  placeholder="read,write"
                />
              </div>
            </div>
            <DialogFooter>
              <Button variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
              <Button onClick={submit} disabled={!name.trim()}>
                Create
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>

      {issued ? (
        <Alert>
          <Key className="h-4 w-4" />
          <AlertTitle>API key created: {issued.name}</AlertTitle>
          <AlertDescription>
            <div className="mt-2 flex items-center gap-2">
              <code className="rounded bg-muted px-2 py-1 text-xs">
                {issued.secret}
              </code>
              <Button
                variant="outline"
                size="icon"
                onClick={copySecret}
                aria-label="Copy secret"
              >
                {copied ? (
                  <Check className="h-4 w-4" />
                ) : (
                  <Copy className="h-4 w-4" />
                )}
              </Button>
            </div>
          </AlertDescription>
        </Alert>
      ) : null}

      <div className="rounded-lg border bg-card">
        <div className="grid grid-cols-12 gap-2 border-b p-3 text-xs font-medium uppercase text-muted-foreground">
          <div className="col-span-4">Name</div>
          <div className="col-span-3">Prefix</div>
          <div className="col-span-2">Scopes</div>
          <div className="col-span-2">Created</div>
          <div className="col-span-1 text-right">Actions</div>
        </div>
        {isLoading ? (
          <div className="space-y-2 p-3">
            {Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : data && data.length > 0 ? (
          data.map((k) => (
            <div
              key={k.id}
              className="grid grid-cols-12 items-center gap-2 border-b p-3 text-sm last:border-b-0"
            >
              <div className="col-span-4 truncate font-medium">{k.name}</div>
              <div className="col-span-3 font-mono text-xs text-muted-foreground">
                {k.prefix}
              </div>
              <div className="col-span-2 flex flex-wrap gap-1">
                {k.scopes.map((s) => (
                  <Badge key={s} variant="secondary" className="text-[10px]">
                    {s}
                  </Badge>
                ))}
              </div>
              <div className="col-span-2 text-xs text-muted-foreground">
                {new Date(k.created_at).toLocaleDateString()}
              </div>
              <div className="col-span-1 text-right">
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Revoke key"
                  onClick={() => revokeKey(k)}
                >
                  <Trash2 className="h-4 w-4 text-destructive" />
                </Button>
              </div>
            </div>
          ))
        ) : (
          <div className="p-10 text-center text-sm text-muted-foreground">
            No API keys yet. Click <strong>New API key</strong> to create one.
          </div>
        )}
      </div>
    </div>
  );
}
