"use client";

import { useCallback, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";

import { Dashboard } from "@/components/dashboard";
import { OnboardingCard } from "@/components/onboarding-card";
import { SignedOut } from "@/components/signed-out";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  ApiError,
  SessionExpiredError,
  apiFetch,
  type OnboardingStatus,
} from "@/lib/api";
import { useRosalindAuth } from "@/lib/use-rosalind-auth";

export function RosalindApp() {
  const auth = useRosalindAuth();
  const [onboarding, setOnboarding] = useState<OnboardingStatus | null>(null);
  const [onboardingError, setOnboardingError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const ensureOnboarding = useCallback(async () => {
    if (!auth.keycloak || !auth.config) {
      return;
    }
    setBusy(true);
    setOnboardingError(null);
    try {
      const status = await apiFetch<OnboardingStatus>(
        auth.keycloak,
        "/api/mail/onboarding/ensure",
        { method: "POST" },
      );
      setOnboarding(status);
    } catch (caught) {
      if (caught instanceof SessionExpiredError) {
        auth.sessionExpired();
        return;
      }
      setOnboardingError(
        caught instanceof ApiError
          ? caught.message
          : "Could not start mailbox setup.",
      );
    } finally {
      setBusy(false);
    }
  }, [auth]);

  useEffect(() => {
    if (auth.status !== "authenticated" || !auth.keycloak || !auth.config) {
      return;
    }
    if (onboarding === null && !busy) {
      void ensureOnboarding();
    }
  }, [auth, onboarding, busy, ensureOnboarding]);

  useEffect(() => {
    if (
      auth.status !== "authenticated" ||
      !auth.keycloak ||
      !onboarding ||
      onboarding.ready ||
      onboarding.status === "failed"
    ) {
      return;
    }
    const keycloak = auth.keycloak;
    let cancelled = false;
    const timer = window.setInterval(async () => {
      try {
        const status = await apiFetch<OnboardingStatus>(
          keycloak,
          "/api/mail/onboarding/status",
        );
        if (!cancelled) {
          setOnboarding(status);
          setOnboardingError(null);
        }
      } catch (caught) {
        if (cancelled) {
          return;
        }
        if (caught instanceof SessionExpiredError) {
          auth.sessionExpired();
          return;
        }
        setOnboardingError(
          caught instanceof ApiError
            ? caught.message
            : "Could not check mailbox setup.",
        );
      }
    }, 2000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [auth, onboarding]);

  const mailAddress =
    onboarding?.mail_address ?? auth.claims?.preferred_username ?? null;

  return (
    <main className="mx-auto w-full max-w-5xl px-4 py-8 sm:px-6 sm:py-12">
      <header className="mb-8 flex items-center gap-3">
        <span className="grid size-9 place-items-center rounded-full bg-primary font-bold text-primary-foreground">
          R
        </span>
        <span className="text-sm font-medium tracking-[0.18em] text-muted-foreground uppercase">
          Rosalind
        </span>
      </header>

      {auth.status === "loading" ? (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Loader2 className="size-4 animate-spin" />
              Starting Rosalind…
            </CardTitle>
          </CardHeader>
          <CardContent />
        </Card>
      ) : null}

      {auth.status === "error" ? (
        <Alert variant="destructive">
          <AlertTitle>Could not start the app</AlertTitle>
          <AlertDescription>{auth.error}</AlertDescription>
        </Alert>
      ) : null}

      {auth.status === "signed-out" ? <SignedOut auth={auth} /> : null}

      {auth.status === "authenticated" && auth.keycloak ? (
        onboarding?.ready ? (
          <Dashboard
            keycloak={auth.keycloak}
            config={auth.config}
            mailAddress={mailAddress}
            onSignOut={auth.signOut}
            onSessionExpired={auth.sessionExpired}
          />
        ) : (
          <OnboardingCard
            status={onboarding}
            error={onboardingError}
            busy={busy}
            onRetry={() => void ensureOnboarding()}
          />
        )
      ) : null}

      <p className="mt-8 text-center text-xs text-muted-foreground">
        Rosalind never sees your password. Authentication is handled by
        Keycloak.
      </p>
    </main>
  );
}
