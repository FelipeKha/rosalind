"use client";

import { ExternalLink, LogOut } from "lucide-react";
import type Keycloak from "keycloak-js";

import { IngestionCard } from "@/components/ingestion-card";
import { LlmStatusCard } from "@/components/llm-status-card";
import { MailServerCard } from "@/components/mail-server-card";
import { RagChat } from "@/components/rag-chat";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type { PortalConfig } from "@/lib/api";

export function Dashboard({
  keycloak,
  config,
  mailAddress,
  onSignOut,
  onSessionExpired,
}: {
  keycloak: Keycloak;
  config: PortalConfig | null;
  mailAddress: string | null;
  onSignOut: () => Promise<void>;
  onSessionExpired: () => void;
}) {
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-4">
          <div className="space-y-1">
            <p className="text-xs font-medium tracking-widest text-primary uppercase">
              Rosalind workspace
            </p>
            <CardTitle className="break-all text-2xl">
              {mailAddress ?? "Your account"}
            </CardTitle>
            <CardDescription>
              Ingestion, retrieval, and answers are scoped to the account signed
              in through Keycloak.
            </CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline">Signed in</Badge>
            {config?.bulwark_url ? (
              <Button variant="outline" asChild>
                <a
                  href={config.bulwark_url}
                  target="_blank"
                  rel="noreferrer"
                >
                  <ExternalLink className="size-4" />
                  Open webmail
                </a>
              </Button>
            ) : null}
            <Button variant="ghost" onClick={() => void onSignOut()}>
              <LogOut className="size-4" />
              Sign out
            </Button>
          </div>
        </CardHeader>
        <CardContent />
      </Card>
      <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
        <MailServerCard
          keycloak={keycloak}
          onSessionExpired={onSessionExpired}
        />
        <LlmStatusCard
          keycloak={keycloak}
          onSessionExpired={onSessionExpired}
        />
        <IngestionCard
          keycloak={keycloak}
          mailAddress={mailAddress}
          onSessionExpired={onSessionExpired}
        />
      </div>
      <RagChat keycloak={keycloak} onSessionExpired={onSessionExpired} />
    </div>
  );
}
