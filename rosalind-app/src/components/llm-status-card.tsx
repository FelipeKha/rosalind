"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw, Server } from "lucide-react";

import { Alert, AlertDescription } from "@/components/ui/alert";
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
  type LlmStatus,
} from "@/lib/api";
import type Keycloak from "keycloak-js";

export function LlmStatusCard({
  keycloak,
  onSessionExpired,
}: {
  keycloak: Keycloak;
  onSessionExpired: () => void;
}) {
  const [status, setStatus] = useState<LlmStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const next = await apiFetch<LlmStatus>(
        keycloak,
        "/api/rag/v1/llm/status",
      );
      setStatus(next);
      setError(null);
    } catch (caught) {
      if (caught instanceof SessionExpiredError) {
        onSessionExpired();
        return;
      }
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Could not reach the RAG service.",
      );
    } finally {
      setLoading(false);
    }
  }, [keycloak, onSessionExpired]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 15000);
    return () => window.clearInterval(timer);
  }, [load]);

  const connected = status?.connected === true && status.model_available !== false;
  const label = !status
    ? "Checking"
    : connected
      ? "Connected"
      : status.connected
        ? "Model missing"
        : "Disconnected";

  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-4">
        <div className="space-y-1">
          <CardTitle className="flex items-center gap-2 text-lg">
            <Server className="size-4 text-primary" />
            LLM connection
          </CardTitle>
          <CardDescription>
            The model endpoint configured for the Rosalind RAG service.
          </CardDescription>
        </div>
        <Button
          size="icon"
          variant="ghost"
          aria-label="Refresh LLM status"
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
            <Badge variant={connected ? "default" : "destructive"}>
              {label}
            </Badge>
            {status ? (
              <span className="font-mono text-sm text-muted-foreground">
                {status.model}
              </span>
            ) : null}
          </div>
        )}
        {status?.error_code ? (
          <p className="text-sm text-muted-foreground">
            Status code: <span className="font-mono">{status.error_code}</span>
          </p>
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
