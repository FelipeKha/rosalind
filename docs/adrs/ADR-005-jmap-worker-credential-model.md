# ADR-005: JMAP credential model for source-integration workers

- **Status:** Accepted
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

Use **Option 1**, with an internal gateway route:

1. **Per-source-account Stalwart app password.** At provisioning the control
   plane creates a Stalwart `AppPassword` for the mailbox with
   `permissions = Replace` limited to read-only JMAP mail operations
   (`authenticate`, `jmapEmail*`, `jmapMailbox*`, `jmapBlobGet`) and
   `allowedIps` restricted to the environment's gateway address. The server-set
   secret is stored in the secret store at
   `source/{environment_id}/{account_id}`; only the opaque reference is stored in
   `source.source_accounts.credential_secret_ref` and the control registry.
2. **Internal mTLS JMAP route.** `jmap-gateway` exposes an internal-only
   listener (not published through Caddy) that requires a source-integration
   client certificate. It accepts HTTP Basic only (password must be an `app_`
   app password), resolves `mailbox → account → ready mail environment` from the
   control registry, and forwards to Stalwart. Stalwart validates the app
   password and enforces the read-only permissions. User bearer tokens are
   rejected on this route.
3. **Worker identity is separate.** The source worker uses its Keycloak service
   client (`rosalind-source-worker`) only for Rosalind/control-plane calls. It
   never receives or stores a user access token.

## Implementation note (Stalwart v1.2.2)

Validated against the pinned image:

- Secondary credentials cannot be set through the `Account` object in a plan
  (`Secondary credentials cannot be set directly`).
- The CLI cannot target another account's app passwords, but the raw JMAP
  `x:AppPassword/set` and `x:AppPassword/get` methods accept an `accountId`
  argument and work with the recovery admin (impersonation).
- The app-password `secret` is returned **only in the create response**;
  subsequent `get` calls mask it. The control plane therefore creates the
  credential once (idempotently, keyed by description), stores the secret in the
  secret store, and never re-reads it.
- The normal `admin` account has no password (authentication is delegated to the
  OIDC directory). App-password provisioning therefore runs against a
  short-lived recovery-mode Stalwart container using the recovery admin
  credential; the normal mail container is never modified or stopped for this.

## Consequences

- Source integration resolves the source account's endpoint and secret
  reference at activity time and builds a per-source JMAP client. Cached clients
  are keyed by secret version so rotation invalidates them.
- Credential lifecycle (create/rotate/revoke) is owned by the control plane
  alongside mail provisioning; compute workers only read the secret reference.
- The `allowedIps` value tracks the gateway (the network peer Stalwart sees),
  not the worker.
- Read-only enforcement depends on the pinned Stalwart version supporting
  app-password permission scoping; verify against `stalwartlabs/stalwart:v1.2.2`
  before rollout (if absent, upgrade Stalwart rather than weaken the model).
- The public user-facing gateway route is unchanged and remains the interactive
  client path.
