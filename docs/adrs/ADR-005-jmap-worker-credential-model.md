# ADR-005: JMAP credential model for source-integration workers

- **Status:** Proposed — blocking for production source sync
- **Date:** 2026-12-10
- **Scope:** Source integration worker authentication to Stalwart via JMAP

## TL;DR

Source integration must read a user's mailbox as a service, but the user-facing
JMAP gateway authorizes only a validated user token `(iss, sub)` and forwards that
token to Stalwart. Workers must not impersonate users or persist user JWTs in
workflow state. Source integration therefore needs a per-source-account
integration credential referenced by `source.source_accounts.credential_secret_ref`,
and a service-to-Stalwart access path that does not reuse the user-facing gateway
unless it is extended with a trusted delegation flow. This decision is not yet
finalized.

## Context

- Keycloak is the authentication authority; Rosalind validates but never issues
  tokens.
- `jmap-gateway` resolves a route from a validated user token and forwards the
  bearer token to the user's Stalwart instance.
- The offline pipeline requires a long-running, server-side sync that cannot rely
  on an interactive user session.
- The plan requires workers to authenticate as services and never carry a user's
  access token through asynchronous execution.

These constraints conflict with simply reusing the gateway: a service token does
not map to a user account in the gateway's `(iss, sub) -> account` rule, and a
long-lived user token would be impersonation.

## Options

1. **Per-source-account integration credential (recommended).** Issue a
   mailbox-scoped credential (for example a Stalwart app credential or an
   equivalent delegated credential) for the source integration service, store it
   in the secret store, and reference it from the source-account record. Source
   integration connects directly/mTLS to Stalwart. The credential is reachable only
   by source-integration activities and never enters workflow history.
2. **Service delegation via token exchange.** Extend Keycloak and the gateway so a
   service identity can obtain a short-lived token bound to a specific account
   through a trusted delegation grant. This preserves the gateway as the only
   Stalwart-facing edge but requires a new delegation contract and gateway logic.
3. **Reuse user tokens.** Rejected: violates the no-impersonation and no-JWT-in-
   workflow-state rules.

## Decision

Pending. Option 1 is the working recommendation. Until this is resolved, source
integration uses configured development credentials and is not production-ready
for multi-tenant mailbox access.

## Consequences

- The source-account record already carries `endpoint_reference` and
  `credential_secret_ref`; the remaining work is credential issuance, rotation,
  and a resolver that loads it only inside source-integration activities.
- Credential rotation must invalidate cached JMAP clients.
- The user-facing gateway remains for interactive clients and is not a worker
  data path.
