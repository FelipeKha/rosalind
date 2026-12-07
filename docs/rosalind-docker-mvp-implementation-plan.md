# Rosalind MVP: Docker-Based Isolated Mail Environments

## 1. Objective

Implement an MVP where each user receives an isolated Stalwart mail
environment. Shared services provide identity, webmail, routing,
provisioning, and lifecycle management.

Use Docker Engine for the MVP, not Kubernetes/k3s. Keep runtime
operations behind an adapter so another runtime can be added later.

## 2. Scope

### In scope

-   Shared Bulwark frontend.
-   Shared JMAP Gateway.
-   Keycloak authentication.
-   Control plane and environment registry.
-   Docker-backed provisioner.
-   One Stalwart container and persistent volume per user.
-   Private networking; no public Stalwart/storage ports.
-   Signup, readiness, suspension, deletion, recovery.
-   Tenant-isolation tests and backup/restore.

### Deferred

-   Kubernetes/k3s and multi-host scheduling.
-   IMAP/SMTP client multiplexing.
-   Shared multi-tenant Stalwart process.
-   OPA/Cedar policy engines.
-   Automatic scaling and advanced placement.
-   Dedicated database container per user unless proven necessary. Start
    with a supported embedded Stalwart storage backend and a dedicated
    persistent volume; revisit process-level database isolation
    separately.

## 3. Architecture

``` mermaid
flowchart TB
    User[User Browser]
    Bulwark[Shared Bulwark]
    Gateway[JMAP Gateway]
    IdP[Keycloak]
    CP[Control Plane]
    Registry[(Environment Registry)]
    Provisioner[Docker Provisioner]
    Docker[Docker Engine]

    User --> Bulwark
    Bulwark -->|JMAP| Gateway
    Bulwark -->|OIDC| IdP
    Gateway -->|Validate identity| IdP
    Gateway --> Registry
    CP --> Registry
    CP --> Provisioner
    Provisioner --> Docker

    Docker --> A
    Docker --> B
    subgraph A[User Environment A]
      SA[Stalwart A]
      VA[(Persistent Volume A)]
      SA --> VA
    end
    subgraph B[User Environment B]
      SB[Stalwart B]
      VB[(Persistent Volume B)]
      SB --> VB
    end
    Gateway -->|Private route| SA
    Gateway -->|Private route| SB
```

### Responsibilities

-   **Keycloak:** authentication and identity issuance.
-   **Control plane:** account/environment lifecycle and orchestration
    requests.
-   **Environment registry:** authoritative account-to-environment
    mapping, status, and private endpoint.
-   **Provisioner:** Docker-specific create/configure/inspect/delete
    operations.
-   **JMAP Gateway:** authenticate/authorize, resolve environment, proxy
    JMAP. Not a provisioning service.
-   **Stalwart:** user's mail service and data.
-   **Bulwark:** shared UI; public JMAP URLs must point to the gateway,
    never private container endpoints.

## 4. Design decisions

1.  One Stalwart container per user/environment.
2.  One persistent volume per environment; never rely on container
    writable layers for durable state.
3.  Compose defines shared services; Docker Engine API provisions
    dynamic user environments.
4.  Only a dedicated provisioner may access the Docker socket/API.
    Docker access is effectively host-root.
5.  Store private service endpoints or stable Docker network aliases,
    not ephemeral container IPs.
6.  Control plane is not in the mail data path. Gateway uses
    registry/read API and optional bounded cache.
7.  Fail closed for missing, ambiguous, suspended, provisioning,
    deleting, or unhealthy mappings.
8.  Keep Docker-specific IDs and objects inside runtime adapter
    metadata.

## 5. Logical data model

### Account / Identity

-   `account_id` (immutable UUID)
-   Identity provider issuer (`iss`)
-   Identity provider subject (`sub`)
-   Account status
-   Timestamps

Use `(iss, sub)` as the external identity key; do not treat email as
immutable identity.

### Environment

-   `environment_id` (immutable UUID)
-   `account_id`
-   Lifecycle status
-   Runtime type (initially `docker`)
-   Private endpoint/network alias
-   Persistent volume reference
-   Stalwart configuration reference
-   Provisioning operation ID
-   Timestamps and last readiness result

### Lifecycle states

`requested → provisioning → ready → suspended → deleting → deleted`

Include `failed` plus retry/reconciliation metadata. Validate
transitions and make operations idempotent.

## 6. Networking

-   Expose Bulwark and JMAP Gateway through controlled HTTPS ingress.
-   Keep control plane and registry private or protected by service
    authentication.
-   Stalwart ports are not published to host/internet.
-   Storage backends, if separately deployed, remain on private
    environment-specific networks.
-   The gateway must not trust user-supplied tenant headers, hostnames,
    or environment IDs.

**Caveat:** a shared Docker bridge network provides connectivity, not
strong tenant isolation; attached containers may reach one another's
listening ports. For a prototype, use strict port exposure and
filtering. Before production, evaluate per-environment networks or a
gateway-controlled connectivity design that prevents lateral access.

## 7. Implementation phases

### Phase 0 --- Prove Bulwark/JMAP routing

-   Run two Stalwart containers with distinct volumes.
-   Run one Bulwark and candidate gateway.
-   Authenticate two test users.
-   Route each user only to their assigned backend.
-   Verify JMAP session discovery, API, upload/download,
    EventSource/push, and URL rewriting.
-   Confirm Bulwark can use one shared gateway endpoint rather than a
    static tenant backend list.
-   Confirm private backend URLs never reach browser responses.

**Exit criterion:** two users operate through shared Bulwark, correctly
routed to isolated backends.

### Phase 1 --- Define interfaces

Define contracts for identity mapping, registry lookup, environment
lifecycle, provisioning commands/results, runtime adapter, gateway route
resolution, and health status. Keep domain logic free of Docker API
types.

### Phase 2 --- Control plane and registry

Implement: - Account/environment association. - Lifecycle transition
validation. - Idempotency keys. - Lookup by authenticated internal
account ID. - Audit events for provisioning, route changes, suspension,
deletion. - Service-to-service authentication.

Registry is authoritative; any gateway cache is derived and
invalidatable.

### Phase 3 --- Docker provisioner

Provisioning should: 1. Accept idempotent create command. 2. Allocate
environment ID and lifecycle record. 3. Set up private connectivity. 4.
Create persistent volume with appropriate permissions. 5. Generate/store
secrets securely. 6. Create Stalwart container from pinned image. 7.
Apply restart policy and CPU/memory limits. 8. Mount persistent data. 9.
Configure gateway-facing/public URL behavior. 10. Start container. 11.
Run readiness/configuration checks. 12. Register endpoint only after
readiness. 13. Mark environment `ready`.

Deletion should disable routing first, then stop service and apply
explicit data-retention policy before removing resources. Container
replacement must not accidentally destroy volumes.

### Phase 4 --- JMAP Gateway

-   Validate token issuer, audience, expiry, and claims.
-   Map `(iss, sub)` to internal account ID.
-   Authorize access to that account's environment.
-   Resolve a ready endpoint.
-   Proxy required JMAP operations.
-   Rewrite session/API/upload/download/EventSource URLs to public
    gateway URLs.
-   Strip untrusted identity/forwarding headers.
-   Apply body-size, timeout, and connection limits.
-   Audit route decisions without logging email content or credentials.
-   Fail closed for unknown or non-ready environments.

Clients must never choose backend by supplying an environment ID,
hostname, or tenant header.

### Phase 5 --- Bulwark and Keycloak integration

-   Configure shared Bulwark OIDC/authentication.
-   Point its JMAP endpoint at the shared gateway.
-   Verify exact token acceptance and integration; OIDC login does not
    automatically make Stalwart accept the same token.
-   Prevent private endpoint or tenant list leakage in frontend
    config/session responses.
-   Test logout, expiry, refresh, and account switching.

### Phase 6 --- Signup and lifecycle workflows

1.  User signs up/authenticates.
2.  Control plane creates account and environment records.
3.  Provisioner creates Docker resources.
4.  Readiness checks pass.
5.  Registry marks endpoint routable.
6.  Signup completes.

Add retry/reconciliation for partial failures. Retries must not create
duplicate containers or volumes. Implement suspension and deletion as
lifecycle workflows.

### Phase 7 --- Operations and hardening

-   Pin image versions and document upgrade/rollback.
-   Health checks, resource quotas, disk monitoring.
-   Backups and tested restore into replacement containers.
-   Monitor provisioning failures, unhealthy environments, gateway
    errors, registry inconsistency.
-   Secret rotation and recovery procedures.
-   Restrict/audit Docker Engine access.
-   Never put credentials in logs or image layers.

## 8. Testing

### Unit

Lifecycle transitions, identity mapping, registry behavior, idempotency,
adapter errors, gateway authorization and URL rewriting.

### Integration

-   Provision two environments.
-   Verify distinct users and volumes.
-   Restart/recreate Stalwart and verify persistence.
-   Inject failures at provisioning steps and retry.
-   Suspend/delete and verify unroutability.
-   Exercise stale/missing registry entries.

### Security

-   User A cannot reach B by changing headers, URLs, account IDs, or
    JMAP parameters.
-   Unknown identities fail closed.
-   Suspended/deleting environments are inaccessible.
-   Backend ports are not public.
-   User containers cannot reach other users' data stores.
-   Private endpoints are not returned to browser.
-   Logs contain no tokens, passwords, or message bodies.

## 9. MVP acceptance criteria

-   Two users share one Bulwark deployment.
-   Each has a distinct Stalwart container and persistent storage.
-   Gateway routes requests correctly.
-   Session discovery, core JMAP, attachments, and required push/event
    behavior work.
-   No backend/storage service is publicly exposed.
-   Cross-tenant tests pass.
-   Provisioning, restart, suspension, deletion, and recovery are
    repeatable/idempotent.
-   Data survives container replacement and can be restored.
-   Docker-specific implementation is confined to runtime
    adapter/provisioner.

## 10. Revisit k3s when

Adopt k3s only when concrete requirements emerge for multi-host
scheduling, rescheduling after node failure, automated rollouts, or
fleet-level placement. Until then, keep the MVP focused on product and
isolation risks.

## 11. POC questions to settle

-   Does the chosen Bulwark configuration support the shared gateway URL
    and intended auth flow?
-   Which Stalwart storage backend best meets durability, backup, and
    isolation needs?
-   Shared gateway network with filtering, or per-environment networks
    with controlled gateway connectivity?
-   What retention policy applies to deleted account data?
-   What CPU, memory, and disk quotas should be enforced?
-   Is SMTP inbound delivery in MVP, or is the first milestone
    webmail/JMAP access?
