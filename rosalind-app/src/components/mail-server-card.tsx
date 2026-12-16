"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw, RotateCw, Server } from "lucide-react";
import type Keycloak from "keycloak-js";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  ApiError,
  SessionExpiredError,
  apiFetch,
  type MailServerStatus,
} from "@/lib/api";

function humanize(value: string): string {
  return value.replaceAll("_", " ");
}

function statusLabel(status: MailServerStatus | null, restarting: boolean): string {
  if (restarting) {
    return "Restarting";
  }
  if (!status) {
    return "Checking";
  }
  if (status.environment_status === "not_provisioned") {
    return "Not provisioned";
  }
  if (
    status.environment_status !== "ready" &&
    status.environment_status !== "failed"
  ) {
    return humanize(status.environment_status);
  }
  if (status.environment_status === "failed") {
    return "Failed";
  }
  if (status.runtime_status === "running") {
    return status.healthy ? "Running" : "Starting";
  }
  if (status.runtime_status === "missing") {
    return "Missing";
  }
  if (status.runtime_status === "stopped") {
    return "Stopped";
  }
  return humanize(status.runtime_status);
}

function badgeVariant(
  status: MailServerStatus | null,
  restarting: boolean,
): "default" | "secondary" | "destructive" | "outline" {
  if (restarting || !status) {
    return "secondary";
  }
  if (
    status.environment_status === "failed" ||
    (status.environment_status === "ready" && !status.healthy)
  ) {
    return "destructive";
  }
  if (
    status.environment_status === "ready" &&
    status.runtime_status === "running" &&
    status.healthy
  ) {
    return "default";
  }
  return "outline";
}

export function MailServerCard({
  keycloak,
  onSessionExpired,
}: {
  keycloak: Keycloak;
  onSessionExpired: () => void;
}) {
  const [status, setStatus] = useState<MailServerStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [pendingRestart, setPendingRestart] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const next = await apiFetch<MailServerStatus>(
        keycloak,
        "/api/mail/server/status",
      );
      setStatus(next);
      setError(null);
      if (
        next.runtime_status === "running" ||
        next.environment_status === "failed" ||
        next.error_code
      ) {
        setPendingRestart(false);
      }
    } catch (caught) {
      if (caught instanceof SessionExpiredError) {
        onSessionExpired();
        return;
      }
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Could not check the mail server status.",
      );
    } finally {
      setLoading(false);
    }
  }, [keycloak, onSessionExpired]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [load]);

  const restart = useCallback(async () => {
    setPendingRestart(true);
    setError(null);
    try {
      await apiFetch<{ status: string; workflow_id: string }>(
        keycloak,
        "/api/mail/server/restart",
        { method: "POST" },
      );
      await load();
    } catch (caught) {
      setPendingRestart(false);
      if (caught instanceof SessionExpiredError) {
        onSessionExpired();
        return;
      }
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Could not restart the mail server.",
      );
    }
  }, [keycloak, load, onSessionExpired]);

  const restarting =
    pendingRestart ||
    status?.restarting === true ||
    status?.runtime_status === "restarting";
  const canRestart =
    !restarting &&
    status !== null &&
    (status.environment_status === "failed" ||
      (status.environment_status === "ready" &&
        status.runtime_status !== "running"));

  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-4">
        <div className="space-y-1">
          <CardTitle className="flex items-center gap-2 text-lg">
            <Server className="size-4 text-primary" />
            Mail server
          </CardTitle>
          <CardDescription>
            Your private Stalwart mailbox runtime.
          </CardDescription>
        </div>
        <Button
          size="icon"
          variant="ghost"
          aria-label="Refresh mail server status"
          onClick={() => void load()}
          disabled={loading}
        >
          <RefreshCw className={loading ? "size-4 animate-spin" : "size-4"} />
        </Button>
      </CardHeader>
      <CardContent className="space-y-3">
        {loading && !status ? (
          <Skeleton className="h-8 w-40" />
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={badgeVariant(status, restarting)}>
              {restarting ? (
                <RotateCw className="size-3 animate-spin" />
              ) : null}
              {statusLabel(status, restarting)}
            </Badge>
            {status?.detail ? (
              <span className="font-mono text-xs text-muted-foreground">
                {status.detail}
              </span>
            ) : null}
          </div>
        )}
        {restarting ? (
          <p className="text-sm text-muted-foreground">
            Restarting the mail server and restoring routing…
          </p>
        ) : null}
        {!restarting && status?.runtime_status === "running" ? (
          <p className="text-sm text-muted-foreground">
            The mail server is running and available for ingestion.
          </p>
        ) : null}
        {!restarting &&
        status?.environment_status === "ready" &&
        status.runtime_status !== "running" ? (
          <p className="text-sm text-muted-foreground">
            The mail server is down. Restart it before ingesting email.
          </p>
        ) : null}
        {!restarting && status?.environment_status === "not_provisioned" ? (
          <p className="text-sm text-muted-foreground">
            No mail environment has been provisioned for this account yet.
          </p>
        ) : null}
        {canRestart ? (
          <Button onClick={() => void restart()} disabled={restarting}>
            <RotateCw className="size-4" />
            Restart mail server
          </Button>
        ) : null}
        {status?.error_message ? (
          <Alert variant="destructive">
            <AlertTitle>Mail server operation failed</AlertTitle>
            <AlertDescription>{status.error_message}</AlertDescription>
          </Alert>
        ) : null}
        {error ? (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}
