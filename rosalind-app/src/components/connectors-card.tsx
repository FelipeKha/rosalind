"use client";

import { useCallback, useEffect, useState } from "react";
import type Keycloak from "keycloak-js";
import {
  Check,
  Copy,
  Link2,
  RefreshCw,
  Trash2,
} from "lucide-react";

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
  type ConnectorGrant,
} from "@/lib/api";

export function ConnectorsCard({
  keycloak,
  mcpUrl,
  onSessionExpired,
}: {
  keycloak: Keycloak;
  mcpUrl: string;
  onSessionExpired: () => void;
}) {
  const [connectors, setConnectors] = useState<ConnectorGrant[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [revoking, setRevoking] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const next = await apiFetch<ConnectorGrant[]>(
        keycloak,
        "/api/connectors",
      );
      setConnectors(next);
      setError(null);
    } catch (caught) {
      if (caught instanceof SessionExpiredError) {
        onSessionExpired();
        return;
      }
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Could not load AI connectors.",
      );
    } finally {
      setLoading(false);
    }
  }, [keycloak, onSessionExpired]);

  useEffect(() => {
    void load();
  }, [load]);

  async function copyEndpoint() {
    try {
      await navigator.clipboard.writeText(mcpUrl);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setError("Could not copy the connector endpoint.");
    }
  }

  async function revoke(connectionId: string) {
    setRevoking(connectionId);
    setError(null);
    try {
      await apiFetch<null>(keycloak, `/api/connectors/${connectionId}`, {
        method: "DELETE",
      });
      await load();
    } catch (caught) {
      if (caught instanceof SessionExpiredError) {
        onSessionExpired();
        return;
      }
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Could not disconnect the AI connector.",
      );
    } finally {
      setRevoking(null);
    }
  }

  const active = connectors?.filter((item) => item.status === "active") ?? [];

  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-4">
        <div className="space-y-1">
          <CardTitle className="flex items-center gap-2 text-lg">
            <Link2 className="size-4 text-primary" />
            AI connectors
          </CardTitle>
          <CardDescription>
            External AI clients connect through Rosalind&apos;s remote MCP
            endpoint.
          </CardDescription>
        </div>
        <Button
          size="icon"
          variant="ghost"
          aria-label="Refresh AI connectors"
          onClick={() => void load()}
          disabled={loading}
        >
          <RefreshCw className={loading ? "size-4 animate-spin" : "size-4"} />
        </Button>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-2 rounded-lg border border-border bg-muted/20 p-3">
          <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
            MCP endpoint
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <code className="min-w-0 flex-1 break-all font-mono text-sm">
              {mcpUrl}
            </code>
            <Button
              size="sm"
              variant="outline"
              onClick={() => void copyEndpoint()}
            >
              {copied ? (
                <Check className="size-3.5" />
              ) : (
                <Copy className="size-3.5" />
              )}
              {copied ? "Copied" : "Copy"}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            Configure your MCP-capable AI client with this URL and authorize it
            through Keycloak. Rosalind does not run or configure the model
            runtime.
          </p>
        </div>

        {loading && connectors === null ? (
          <Skeleton className="h-10 w-full" />
        ) : active.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No AI connectors are connected yet.
          </p>
        ) : (
          <div className="space-y-2">
            {active.map((connector) => (
              <div
                key={connector.connection_id}
                className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-border p-3"
              >
                <div className="min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">
                      {connector.client_display_name ??
                        connector.oauth_client_id}
                    </span>
                    <Badge variant="outline">Active</Badge>
                  </div>
                  <p className="font-mono text-xs break-all text-muted-foreground">
                    {connector.oauth_client_id}
                  </p>
                  {connector.granted_scopes.length > 0 ? (
                    <p className="text-xs text-muted-foreground">
                      Scopes: {connector.granted_scopes.join(", ")}
                    </p>
                  ) : null}
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={revoking === connector.connection_id}
                  onClick={() => void revoke(connector.connection_id)}
                >
                  <Trash2 className="size-3.5" />
                  Disconnect
                </Button>
              </div>
            ))}
          </div>
        )}

        {error ? (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}
