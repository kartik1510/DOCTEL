"use client";

import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  CheckCircle2,
  AlertCircle,
  Loader2,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { useToast } from "@/components/ui/toast";
import {
  useCompleteOAuthCallback,
  clearPendingOAuth,
  readPendingOAuth,
} from "@/lib/hooks/use-connectors";
import { getErrorMessage } from "@/lib/errors";

/**
 * Google OAuth callback landing page.
 *
 * Google redirects the user's browser here with ``?code=...&state=...``
 * after they approve (or deny) the DocIntel connection. The flow is:
 *
 * 1. ``ConnectDriveButton`` stashes the freshly-issued ``state`` token
 *    in sessionStorage before redirecting to Google.
 * 2. Google sends the user back here with the same ``state`` plus the
 *    authorisation ``code``.
 * 3. This page POSTs ``{ code, state }`` to
 *    ``/googledrive/oauth/callback``; the API exchanges the code for
 *    tokens, validates that the state still matches the principal who
 *    started the flow (P2.1 hardening), and returns a
 *    ``GoogleDriveConnectionResponse``.
 * 4. On success we drop the user back on the Connectors page and let
 *    them pick which Drive to track (the OAuth exchange creates the
 *    *connection*, not the tracked Drive).
 */
export default function GoogleDriveCallbackPage() {
  const router = useRouter();
  const params = useSearchParams();
  const { toast } = useToast();
  const complete = useCompleteOAuthCallback();

  const [status, setStatus] = React.useState<
    "pending" | "success" | "error"
  >("pending");
  const [errorMessage, setErrorMessage] = React.useState<string | null>(null);
  const startedRef = React.useRef(false);

  React.useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;

    const code = params.get("code");
    const stateFromUrl = params.get("state");
    const error = params.get("error");

    if (error) {
      // Google redirects with ``?error=access_denied`` when the user
      // clicks "Cancel" on the consent screen. Surface it cleanly
      // instead of pretending the flow succeeded.
      setStatus("error");
      setErrorMessage(
        params.get("error_description") ||
          `Google returned an error: ${error}`,
      );
      clearPendingOAuth();
      return;
    }

    if (!code || !stateFromUrl) {
      setStatus("error");
      setErrorMessage(
        "Missing OAuth code or state. Please restart the connection from the Connectors page.",
      );
      clearPendingOAuth();
      return;
    }

    const pending = readPendingOAuth();
    // The state token must round-trip through sessionStorage. If it
    // doesn't match what we stashed, refuse to complete the flow —
    // that's the whole point of the CSRF state parameter.
    if (!pending || pending.state !== stateFromUrl) {
      setStatus("error");
      setErrorMessage(
        "OAuth state mismatch. Please restart the connection from the Connectors page.",
      );
      clearPendingOAuth();
      return;
    }

    complete
      .mutateAsync({ code, state: stateFromUrl })
      .then(() => {
        clearPendingOAuth();
        setStatus("success");
        toast({
          title: "Google Drive connected",
          description: "Pick a Drive on the Connectors page to start syncing.",
          variant: "success",
        });
      })
      .catch((err: unknown) => {
        setStatus("error");
        setErrorMessage(getErrorMessage(err));
        clearPendingOAuth();
      });
  }, [params, complete, toast]);

  return (
    <div className="mx-auto max-w-xl space-y-6 py-10">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            {status === "pending" ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : status === "success" ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-500" />
            ) : (
              <AlertCircle className="h-4 w-4 text-destructive" />
            )}
            Google Drive connection
          </CardTitle>
          <CardDescription>
            {status === "pending"
              ? "Finishing your Google Drive connection…"
              : status === "success"
                ? "Your Google account is connected to DocIntel."
                : "We couldn't finish the Google Drive connection."}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {status === "error" && errorMessage ? (
            <Alert variant="destructive">
              <AlertTitle>Connection failed</AlertTitle>
              <AlertDescription>{errorMessage}</AlertDescription>
            </Alert>
          ) : null}

          {status === "success" ? (
            <Alert>
              <AlertTitle>You're connected</AlertTitle>
              <AlertDescription>
                Head back to the Connectors page and pick which Drive to
                track.
              </AlertDescription>
            </Alert>
          ) : null}

          <div className="flex gap-2">
            <Button
              variant="outline"
              onClick={() => router.push("/connectors")}
            >
              Back to Connectors
            </Button>
            {status === "success" ? (
              <Button onClick={() => router.push("/connectors?tab=drives")}>
                Pick a Drive
              </Button>
            ) : null}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}