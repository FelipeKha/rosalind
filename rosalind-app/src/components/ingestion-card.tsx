"use client";

import { useCallback, useEffect, useState } from "react";
import { Inbox, Loader2 } from "lucide-react";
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
import { Separator } from "@/components/ui/separator";
import {
  ApiError,
  SessionExpiredError,
  apiFetch,
  type IngestionCounts,
  type IngestionStatus,
} from "@/lib/api";

function humanize(value: string): string {
  return value.replaceAll("_", " ");
}

function countCards(counts: IngestionCounts | null) {
  const values: Array<[string, number | null]> = [
    ["Captured emails", counts?.emails_captured ?? null],
    ["Extracted content", counts?.contents_extracted ?? null],
    ["Indexed emails", counts?.resources_indexed ?? null],
    ["Chunks", counts?.chunks_indexed ?? null],
  ];
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {values.map(([label, value]) => (
        <div
          key={label}
          className="rounded-lg border border-border bg-muted/30 p-3"
        >
          <div className="text-2xl font-semibold tabular-nums">
            {value ?? "—"}
          </div>
          <div className="text-xs text-muted-foreground">{label}</div>
        </div>
      ))}
    </div>
  );
}

export function IngestionCard({
  keycloak,
  mailAddress,
  onSessionExpired,
}: {
  keycloak: Keycloak;
  mailAddress: string | null;
  onSessionExpired: () => void;
}) {
  const [status, setStatus] = useState<IngestionStatus | null>(null);
  const [counts, setCounts] = useState<IngestionCounts | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const load = useCallback(async () => {
    try {
      const next = await apiFetch<IngestionStatus>(
        keycloak,
        "/api/ingestion/status",
      );
      setStatus(next);
      setError(null);
      try {
        const nextCounts = await apiFetch<IngestionCounts>(
          keycloak,
          "/api/retrieval/v1/ingestion/status",
        );
        setCounts(nextCounts);
      } catch (caught) {
        if (caught instanceof SessionExpiredError) {
          throw caught;
        }
        if (caught instanceof ApiError && caught.status === 403) {
          setCounts(null);
        } else {
          throw caught;
        }
      }
    } catch (caught) {
      if (caught instanceof SessionExpiredError) {
        onSessionExpired();
        return;
      }
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Could not load ingestion status.",
      );
    }
  }, [keycloak, onSessionExpired]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [load]);

  const startIngestion = useCallback(async () => {
    setStarting(true);
    setError(null);
    try {
      await apiFetch<{ status: string; workflow_id: string }>(
        keycloak,
        "/api/ingestion/start",
        { method: "POST" },
      );
      await load();
    } catch (caught) {
      if (caught instanceof SessionExpiredError) {
        onSessionExpired();
        return;
      }
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Could not start ingestion.",
      );
    } finally {
      setStarting(false);
    }
  }, [keycloak, load, onSessionExpired]);

  const mailReady = status?.mail_ready ?? false;
  const preparation = status?.preparation_status ?? "not_started";
  const sync = status?.sync_status ?? "not_started";

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-lg">
          <Inbox className="size-4 text-primary" />
          Email ingestion
        </CardTitle>
        <CardDescription>
          Pull messages from {mailAddress ?? "your mailbox"} into your private
          Rosalind data environment for retrieval.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Badge variant={mailReady ? "default" : "secondary"}>
            Mailbox {humanize(status?.mail_status ?? "unknown")}
          </Badge>
          <Badge variant={preparation === "failed" ? "destructive" : "outline"}>
            Setup {humanize(preparation)}
          </Badge>
          <Badge variant={sync === "failed" ? "destructive" : "outline"}>
            Sync {humanize(sync)}
          </Badge>
        </div>
        <Button
          onClick={() => void startIngestion()}
          disabled={starting || !mailReady}
        >
          {starting ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <Inbox className="size-4" />
          )}
          Ingest email into Rosalind
        </Button>
        {!mailReady ? (
          <p className="text-sm text-muted-foreground">
            Waiting for your mailbox to finish provisioning.
          </p>
        ) : null}
        <Separator />
        {countCards(counts)}
        {error ? (
          <Alert variant="destructive">
            <AlertTitle>Ingestion request failed</AlertTitle>
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}
