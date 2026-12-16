"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type Keycloak from "keycloak-js";

import type { PortalConfig } from "@/lib/api";

export interface TokenClaims {
  preferred_username?: string;
  email?: string;
}

type AuthStatus = "loading" | "signed-out" | "authenticated" | "error";

export interface RosalindAuth {
  status: AuthStatus;
  config: PortalConfig | null;
  keycloak: Keycloak | null;
  claims: TokenClaims | null;
  error: string | null;
  signIn: () => Promise<void>;
  signUp: () => Promise<void>;
  signOut: () => Promise<void>;
  sessionExpired: () => void;
}

export function useRosalindAuth(): RosalindAuth {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [config, setConfig] = useState<PortalConfig | null>(null);
  const [claims, setClaims] = useState<TokenClaims | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [keycloak, setKeycloak] = useState<Keycloak | null>(null);
  const keycloakRef = useRef<Keycloak | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function initialize() {
      try {
        const response = await fetch("/api/portal/config");
        if (!response.ok) {
          throw new Error("Could not load the sign-in configuration.");
        }
        const portal = (await response.json()) as PortalConfig;
        const keycloakModule = await import("keycloak-js");
        const KeycloakClient = keycloakModule.default;
        const instance = new KeycloakClient({
          url: portal.keycloak_url,
          realm: portal.keycloak_realm,
          clientId: portal.client_id,
        });
        const authenticated = await instance.init({
          pkceMethod: "S256",
          checkLoginIframe: false,
        });
        if (cancelled) {
          return;
        }
        keycloakRef.current = instance;
        setKeycloak(instance);
        setConfig(portal);
        setClaims((instance.tokenParsed as TokenClaims | undefined) ?? null);
        setStatus(authenticated ? "authenticated" : "signed-out");
      } catch (caught) {
        if (cancelled) {
          return;
        }
        setError(
          caught instanceof Error
            ? caught.message
            : "An unexpected error occurred. Please try again.",
        );
        setStatus("error");
      }
    }

    void initialize();
    return () => {
      cancelled = true;
    };
  }, []);

  const redirectUri = () => `${window.location.origin}/`;

  const signIn = useCallback(async () => {
    await keycloakRef.current?.login({ redirectUri: redirectUri() });
  }, []);

  const signUp = useCallback(async () => {
    await keycloakRef.current?.register({ redirectUri: redirectUri() });
  }, []);

  const signOut = useCallback(async () => {
    const instance = keycloakRef.current;
    if (!instance) {
      setStatus("signed-out");
      return;
    }
    try {
      await instance.logout({ redirectUri: redirectUri() });
    } catch {
      setStatus("signed-out");
    }
  }, []);

  const sessionExpired = useCallback(() => {
    keycloakRef.current?.clearToken();
    setStatus("signed-out");
  }, []);

  return useMemo<RosalindAuth>(
    () => ({
      status,
      config,
      keycloak,
      claims,
      error,
      signIn,
      signUp,
      signOut,
      sessionExpired,
    }),
    [
      status,
      config,
      keycloak,
      claims,
      error,
      signIn,
      signUp,
      signOut,
      sessionExpired,
    ],
  );
}
