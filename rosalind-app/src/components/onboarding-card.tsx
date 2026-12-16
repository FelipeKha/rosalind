"use client";

import { AlertCircle, Loader2, RefreshCw } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import type { OnboardingStatus } from "@/lib/api";

function progressValue(status: string): number {
  if (status === "ready") {
    return 100;
  }
  if (status === "provisioning") {
    return 66;
  }
  if (status === "requested") {
    return 33;
  }
  return 15;
}

export function OnboardingCard({
  status,
  error,
  busy,
  onRetry,
}: {
  status: OnboardingStatus | null;
  error: string | null;
  busy: boolean;
  onRetry: () => void;
}) {
  const mailbox = status?.mail_address ?? "your mailbox";
  const state = status?.status ?? "requested";

  return (
    <Card>
      <CardHeader>
        <p className="text-xs font-medium tracking-widest text-primary uppercase">
          Setting up your private mailbox
        </p>
        <CardTitle className="break-all text-3xl">{mailbox}</CardTitle>
        <CardDescription>
          {state === "ready"
            ? "Your mailbox is ready."
            : "Creating your private storage and mail service. This usually takes under a minute."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <Progress value={progressValue(state)} />
        <ol className="grid gap-2 text-sm text-muted-foreground">
          <li className={state !== "requested" ? "text-foreground" : undefined}>
            1. Account secured
          </li>
          <li
            className={
              state === "provisioning" || state === "ready"
                ? "text-foreground"
                : undefined
            }
          >
            2. Private storage and mail service
          </li>
          <li className={state === "ready" ? "text-foreground" : undefined}>
            3. Ready
          </li>
        </ol>
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          {busy ? <Loader2 className="size-4 animate-spin" /> : null}
          {state === "failed"
            ? "Mailbox provisioning failed."
            : "Provisioning is in progress."}
        </div>
        {state === "failed" || error ? (
          <Alert variant="destructive">
            <AlertCircle />
            <AlertTitle>We could not finish setup</AlertTitle>
            <AlertDescription>
              {error ??
                status?.failure_message ??
                status?.failure_code ??
                "Please try again."}
            </AlertDescription>
          </Alert>
        ) : null}
        {state === "failed" ? (
          <Button variant="outline" onClick={onRetry}>
            <RefreshCw className="size-4" />
            Try again
          </Button>
        ) : null}
      </CardContent>
    </Card>
  );
}
