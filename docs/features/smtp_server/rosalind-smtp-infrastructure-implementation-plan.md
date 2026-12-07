# Rosalind SMTP Infrastructure — Implementation Plan

**Status:** Proposed implementation plan  
**Date:** 7 December 2026  
**Scope:** Shared SMTP ingress and outbound relay for a service that runs one Stalwart instance and one persistence boundary per user.

## 1. Executive summary

Use existing mail-transfer software. Do not implement SMTP, queue management, retry logic, or remote-MTA delivery from scratch.

The proposed initial architecture is:

- **Postfix ingress:** public MX endpoint on TCP/25. Accepts mail for hosted domains, validates recipients, queues accepted messages durably, and routes each recipient to the correct Stalwart instance.
- **Postfix outbound relay:** private submission endpoint for per-user Stalwart instances. Enforces authenticated submission and sender authorization, queues outbound mail, and delivers to external MX servers.
- **Stalwart per user:** remains the mailbox server and persistence boundary. It exposes JMAP/IMAP/SMTP submission as required and an internal LMTP listener for final delivery from ingress.
- **Routing registry:** a narrow, read-only lookup projection of mailbox routing state. Postfix can query it using native PostgreSQL lookup maps. The control plane owns changes to this projection.
- **Rspamd:** add as a separate filtering/signing component after the basic SMTP routes work. It integrates with Postfix through Milter.

Ingress and egress should be separate Postfix roles/deployments, even if they initially use the same container image and configuration repository. They have different trust boundaries, queues, traffic profiles, and failure modes.

### Why this design

Postfix natively supports SQL-backed lookup tables, recipient validation, and recipient-specific transport routing. The routing lookup can return an LMTP next hop for a mailbox, so mailbox provisioning does not require regenerating static Postfix maps or reloading Postfix. Postfix also provides durable queues and retry behavior.

Stalwart supports LMTP as a final-delivery protocol and supports routing outbound mail through a configured smart host. Its proxy does **not** solve unauthenticated inbound SMTP routing by account: SMTP/LMTP pass-through is sent to one fixed backend. Therefore, use Postfix or another SMTP-aware MTA in front of the per-user Stalwart instances.

## 2. Scope and non-goals

### In scope

1. Receive inbound SMTP for Rosalind-hosted domains.
2. Reject invalid recipients during the SMTP transaction where possible.
3. Route valid recipients to the correct per-user Stalwart instance.
4. Queue and retry delivery when a mailbox instance is temporarily unavailable.
5. Accept outbound messages from authenticated Stalwart instances.
6. Prevent open-relay behavior and sender-address spoofing by tenants.
7. Deliver outbound messages to external domains with centralized queueing and operational visibility.
8. Support internal delivery between two Rosalind mailboxes.
9. Integrate spam filtering and DKIM signing in a later controlled stage.
10. Expose metrics, logs, alerts, and operational procedures.

### Not in the first implementation

- Building a custom SMTP server or MTA.
- Replacing Stalwart's mailbox, JMAP, or IMAP functionality.
- High-volume marketing/bulk-email infrastructure.
- Multi-region active/active mail delivery.
- A custom spam-classification engine.
- A custom SMTP routing protocol or Postfix plugin.

## 3. Target architecture

```text
                              INTERNET
                                 |
                    MX: mx.rosalind.example
                                 |
                                 v
                    +-----------------------+
                    | Postfix INGRESS        |
                    | Public TCP/25          |
                    |                       |
                    | - SMTP/TLS             |
                    | - relay-domain checks  |
                    | - valid-recipient check|
                    | - durable queue        |
                    +-----------+-----------+
                                |
                recipient -> LMTP next-hop lookup
                                |
                                v
                    +-----------------------+
                    | Mail routing registry  |
                    | PostgreSQL projection  |
                    | Read-only Postfix role |
                    +-----------+-----------+
                                |
             +------------------+------------------+
             |                                     |
             v                                     v
    +--------------------+                +--------------------+
    | Stalwart: user A   |                | Stalwart: user B   |
    | private LMTP :24   |                | private LMTP :24   |
    | private JMAP/IMAP  |                | private JMAP/IMAP  |
    | own persistence    |                | own persistence    |
    +--------------------+                +--------------------+
             ^                                     ^
             |                                     |
             +------------------+------------------+
                                |
                       authenticated SMTP
                                |
                                v
                    +-----------------------+
                    | Postfix EGRESS         |
                    | Private TCP/587 or     |
                    | dedicated internal port|
                    |                       |
                    | - auth / sender policy |
                    | - durable queue        |
                    | - DKIM/filter hook     |
                    | - outbound rate limits |
                    +-----------+-----------+
                                |
                          DNS MX lookup
                                |
                                v
                            INTERNET

        Control plane provisions Stalwart instances and updates the
        routing registry only after the mailbox service is healthy.
```

Ingress and egress are logically separate services. Do not expose the egress relay to the public Internet as an unauthenticated relay. Do not expose user-specific LMTP listeners publicly.

## 4. Message flows

### 4.1 Inbound message from an external provider

Example: `sender@example.net` sends to `alice@rosalind.example`.

1. The sender's MTA resolves the domain's MX record and connects to the public Postfix ingress on TCP/25.
2. Postfix performs SMTP connection checks, TLS negotiation where available, and validates that the destination domain is hosted by Rosalind.
3. At `RCPT TO`, Postfix checks `relay_recipient_maps` (or an equivalent recipient lookup) against the routing registry. Unknown recipients receive a permanent SMTP rejection. A registry outage must produce a temporary failure, not a false `550 unknown user` response.
4. Postfix accepts the complete message and writes it to its durable queue before returning successful acceptance to the sending MTA.
5. Postfix's delivery transport looks up the recipient's current route in `transport_maps`. The result identifies the user's private Stalwart endpoint, using LMTP for final delivery (for example, conceptually `lmtp:[stalwart-user-a.internal]:24`).
6. Postfix delivers the message to that Stalwart instance. Stalwart performs mailbox-level processing and writes the message to the user's persistence.
7. On successful LMTP final delivery, Postfix removes the recipient from its delivery queue. On a temporary backend failure, it retains the message and retries. A permanent mailbox/policy failure is recorded and handled according to SMTP delivery semantics.
8. The user's JMAP/IMAP clients subsequently synchronize the mailbox.

**Acknowledgement rule:** the public ingress may return `250` after the message is durably queued by Postfix. It must not acknowledge based only on an in-memory routing decision. Keep the queue on persistent storage and monitor queue age and disk usage.

### 4.2 Outbound message from a Rosalind user

Example: `alice@rosalind.example` sends to `bob@gmail.com`.

1. Alice submits through her own Stalwart instance using authenticated SMTP submission or the product's JMAP send operation.
2. Stalwart checks that Alice is allowed to use the envelope sender and header From address.
3. Stalwart routes external recipients to the configured shared smart host (Postfix egress).
4. Postfix egress authenticates the Stalwart instance (prefer per-instance credentials or another cryptographically strong workload identity) and validates that the instance may send as the claimed address/domain.
5. Postfix durably queues the message and applies outbound policies, quotas, and rate limits.
6. Postfix resolves the destination domain's MX records and attempts SMTP delivery, using TLS where supported and required by policy.
7. Temporary failures are retried with backoff. Permanent failures produce the appropriate delivery failure notification to the envelope sender.
8. Delivery attempts, deferrals, bounces, and final outcomes are observable by the operations team and, where appropriate, the user.

### 4.3 Rosalind-to-Rosalind delivery

This case must be designed explicitly; do not let an instance accidentally treat every address at a hosted domain as a local mailbox.

1. Stalwart A submits a message to `bob@rosalind.example`.
2. The message is routed to a Rosalind-controlled internal route, not out to the public Internet.
3. The internal routing path resolves Bob's address and delivers it through Postfix ingress/internal delivery routing to Bob's Stalwart instance.
4. The message is stored in Bob's persistence.

For the MVP, use the same internal ingress delivery path for local cross-user mail, with a private listener or explicitly trusted internal route. Add loop-prevention tests and ensure the route does not resolve back to the same sending instance indefinitely.

## 5. Routing registry design

The control plane should own lifecycle decisions. Postfix should consume a small routing projection, not call the control-plane HTTP API for every SMTP transaction.

Create a dedicated schema or database view for mail routing. Example logical records:

### `mail_domains`

| Field | Purpose |
|---|---|
| `domain` | Canonical hosted domain, lower-case IDNA form |
| `status` | `active`, `suspended`, `provisioning`, `retiring` |
| `created_at`, `updated_at` | Audit and lifecycle tracking |

### `mailbox_routes`

| Field | Purpose |
|---|---|
| `address` | Canonical full recipient address; unique while active |
| `mailbox_id` | Stable internal mailbox/user identifier |
| `instance_id` | Stalwart instance identifier |
| `lmtp_host` | Private DNS/service endpoint, not a public IP |
| `lmtp_port` | Internal LMTP port, normally 24 if configured that way |
| `status` | `provisioning`, `active`, `suspended`, `migrating`, `retiring` |
| `route_version` | Monotonic version for migrations/cache invalidation |
| `updated_at` | Last projection update |

Keep aliases and forwarding rules explicit. Do not assume one mailbox has exactly one email address. Resolve aliases to a canonical destination before final transport routing, or model alias expansion deliberately in the lookup layer.

### Postfix lookup strategy

**MVP recommendation:** use Postfix's native PostgreSQL lookup maps for:

- `relay_recipient_maps`: determine whether an address is a valid recipient for a hosted relay domain.
- `transport_maps`: map the exact recipient address to its LMTP transport and private Stalwart endpoint.

Use a dedicated read-only database role with access only to the routing projection. Use parameterized Postfix SQL query templates, connection limits, short bounded timeouts, and TLS for database connections where they cross a host/network boundary. Confirm the installed Postfix build has PostgreSQL support (`postconf -m`). Consider Postfix `proxymap` to reduce the number of concurrent database connections.

**Do not** expose a privileged control-plane database credential in Postfix containers. Do not make Postfix write to the registry.

**Alternative if routing logic outgrows SQL maps:** implement a small socketmap adapter that provides the same key/value lookup contract. It may add caching, policy, and a stable interface, but it is additional custom software to operate. Do not build it until native SQL maps prove inadequate.

### Registry consistency and failure policy

- Publish a route as `active` only after the Stalwart instance is healthy, its LMTP listener is ready, and its persistence is initialized.
- When suspending or deprovisioning a mailbox, stop accepting new deliveries before tearing down the instance. Retain queued mail until it is safely delivered or an explicit retention/deletion policy is applied.
- On database lookup timeout/unavailability, temporary-fail the SMTP recipient check (`4xx`) rather than accepting an address whose existence cannot be confirmed or incorrectly rejecting a valid recipient permanently.
- If a route is missing or the backend is offline after the message is queued, defer delivery and retry. Never silently discard mail.
- For instance migration, update the route only after the target is ready; ensure queued messages can be delivered to either old or new target during a defined transition window, or pause delivery during the cutover.

## 6. Postfix ingress implementation

### Responsibilities

- Listen publicly on TCP/25 for hosted domains only.
- Offer STARTTLS with a valid certificate for the MX hostname.
- Restrict accepted relay domains to configured Rosalind domains.
- Validate recipients at SMTP `RCPT TO` time.
- Apply connection, message-size, recipient-count, and concurrency limits.
- Queue messages durably before acknowledging acceptance.
- Deliver to Stalwart over private LMTP.
- Keep ingress and outbound submission policies separate.

### Configuration work

1. Build a minimal Postfix ingress deployment and a version-controlled configuration template.
2. Confirm PostgreSQL map support and configure the read-only lookup role.
3. Configure `relay_domains` for hosted domains.
4. Configure `relay_recipient_maps` for valid addresses. Unknown users must be rejected during SMTP, avoiding backscatter.
5. Configure `transport_maps` to return recipient-specific LMTP next hops.
6. Configure LMTP delivery concurrency and destination limits conservatively.
7. Configure TLS certificates, hostname, protocol policy, and logging.
8. Ensure a routing database outage causes temporary deferral/failure rather than an incorrect permanent rejection.
9. Persist the Postfix queue directory on durable storage.
10. Restrict network access so ingress can reach only required infrastructure and private mailbox listeners.

### LMTP on Stalwart

- Enable a dedicated LMTP listener on a private interface/network only.
- Do not expose LMTP on a public interface.
- Configure the Stalwart AUTH-stage policy deliberately: Stalwart's documented default SMTP authentication requirement can also affect LMTP, so explicitly configure the LMTP listener's authentication policy. Do not simply disable authentication globally.
- Restrict accepted LMTP connections at the network layer to ingress nodes.
- Decide whether private-network isolation is sufficient for the first deployment or whether TLS/mutual TLS is required from the beginning.
- Verify how Stalwart reports temporary and permanent delivery errors over LMTP.

## 7. Postfix outbound relay implementation

### Responsibilities

- Accept submissions only from known Stalwart instances on a private network.
- Require per-instance SASL credentials or an equivalent workload identity.
- Authorize envelope sender and header From against the authenticated instance/mailbox.
- Queue outbound mail durably.
- Apply global and per-tenant sending limits.
- Perform DNS MX lookups and remote SMTP delivery.
- Retry temporary failures and generate delivery-status notifications for permanent failures.
- Centralize egress IPs and deliverability monitoring.

### Configuration work

1. Deploy a separate Postfix egress role with no public unauthenticated listener.
2. Configure an internal submission listener (for example, TCP/587 with STARTTLS, or a dedicated private port with equivalent security).
3. Require authentication; do not rely solely on private IP allowlisting.
4. Bind each credential to an allowed sender identity or sender domain. Reject sender spoofing.
5. Ensure the relay is not an open relay (`smtpd_relay_restrictions` and sender/recipient policy must be explicit).
6. Configure message size, per-tenant quotas, per-domain concurrency, and rate limits.
7. Persist its queue on durable storage.
8. Configure delivery retries, backoff, queue lifetime, and bounce handling.
9. Configure controlled DNS resolution and monitor DNS failures.
10. Keep the egress relay's authentication secrets in a secret manager; provision and rotate them through the control plane.

### Egress IP and DNS prerequisites

Before sending production mail, arrange:

- Static public egress IP address(es).
- Matching PTR/rDNS for each sending IP and a forward A/AAAA record for the SMTP hostname.
- SPF authorizing the actual egress IPs/services.
- DKIM signing for every sending domain.
- A DMARC policy and reporting address/process.
- Valid TLS certificates for the mail hostnames.
- A documented IP warm-up and sending-limit policy.

Do not assume that a technically successful SMTP delivery means inbox placement. Reputation, complaints, bounce rates, authentication alignment, and volume patterns all matter.

## 8. Filtering and DKIM

Add Rspamd after basic routing and queue reliability are proven.

- Integrate Rspamd with Postfix using its supported Milter interface.
- Run inbound scanning on ingress and outbound policy/scanning on egress, with separate policy profiles where appropriate.
- Start in monitoring/score-only mode where practical. Observe false positives before enabling rejection or quarantine actions.
- Decide on exactly one authoritative DKIM signing layer for each domain: either Stalwart or the shared egress/filter tier. Avoid accidental double-signing or inconsistent key selection.
- Store DKIM private keys in a protected secret store or mounted secret volume; do not commit keys to source control or bake them into images.
- Keep SPF, DKIM, and DMARC alignment tests in the release checklist.

Rspamd can be introduced as a separate service and scaled independently. Do not make it an unbounded synchronous dependency without defining timeout and failure behavior. Choose explicitly whether scanner unavailability causes temporary deferral or fail-open acceptance for each traffic class.

## 9. Control-plane integration and provisioning lifecycle

Implement the lifecycle as an explicit state machine.

### Provision mailbox

1. Create mailbox/account record in the control plane.
2. Allocate a unique Stalwart instance and its persistence resources.
3. Generate instance-specific credentials/secrets.
4. Start the instance and wait for health checks, database readiness, and LMTP readiness.
5. Create addresses and aliases in the canonical account model.
6. Publish active routes to the mail-routing projection.
7. Verify Postfix recipient validation and transport resolution.
8. Mark provisioning complete and expose the address to the user.

### Suspend mailbox

1. Mark mailbox as suspended in the canonical model.
2. Update the routing projection so new inbound messages receive the selected policy response (normally temporary failure during a recoverable suspension; permanent rejection only when the address is intentionally retired).
3. Decide what happens to previously accepted queued messages.
4. Preserve data and queue state according to the retention policy.

### Deprovision mailbox

1. Disable new outbound submission credentials.
2. Remove/disable address routing and aliases according to the deletion policy.
3. Drain or explicitly expire queued messages; do not silently drop them.
4. Stop the Stalwart instance only after the defined drain/retention point.
5. Revoke secrets and remove routing records after the retention window.
6. Record an auditable lifecycle event.

### Move mailbox to another instance

1. Provision target and replicate/restore required mailbox data.
2. Verify target mailbox contents and LMTP readiness.
3. Update route version and routing projection.
4. Allow old queued deliveries to drain or forward safely.
5. Monitor delivery and synchronization errors.
6. Retire the source only after verification.

## 10. Security requirements

- Public TCP/25 is exposed only by ingress nodes.
- Public user-facing protocols terminate at the intended Stalwart/JMAP proxy layer, not at arbitrary mailbox container IPs.
- LMTP is private and firewall-restricted to ingress nodes.
- Egress submission is private and authenticated per instance.
- Sender authorization is enforced independently of the Stalwart instance's own checks.
- No open relay; test this from an unrelated external host.
- Postfix database credentials are read-only and scoped to routing views.
- Secrets are not included in images, logs, environment dumps, or source control.
- TLS certificates and private keys have an automated renewal/rotation process.
- Logs must not include full message bodies or attachment contents.
- Apply least privilege to control-plane, database, SMTP, and storage identities.
- Audit account creation, route changes, credential rotation, suspension, and deletion.
- Define abuse response, outbound throttling, and account suspension procedures before enabling public sending.

## 11. Reliability and operational design

### Queue durability

- Mount a persistent volume for each Postfix queue.
- Alert on queue depth, oldest-message age, deferred queue growth, disk utilization, and queue write errors.
- Define a disk-capacity threshold that stops accepting new traffic before the queue volume fills.
- Document how to inspect, retry, hold, and selectively remove queued messages.
- Do not treat the Postfix queue as a backup of mailbox data.

### Availability

For development, start with one ingress and one egress instance. For production, plan for at least two ingress nodes and two egress nodes if the availability target requires it.

- Publish multiple MX hosts with appropriate priorities/health operations, or use an SMTP-aware load-balancing design that preserves client IP information and SMTP/TLS semantics.
- Each Postfix node has its own persistent queue; do not assume multiple instances can safely share a queue directory.
- Ensure the routing registry is highly available and backed up.
- Keep independent queues and resource limits for ingress and egress so outbound traffic cannot starve inbound delivery.
- Test node loss and restoration, including messages queued on the failed node.

### Observability

Capture at minimum:

- Inbound accepted, rejected, and deferred message counts.
- Recipient-validation lookup latency and failures.
- Route lookup latency and missing routes.
- LMTP delivery success, temporary failure, permanent failure, and latency.
- Outbound submission authentication failures and sender-policy rejections.
- Outbound delivery success, deferrals, bounces, and destination-domain latency.
- Queue depth and oldest message age by queue class.
- Message size, recipient count, and per-tenant sending volume (without storing message content in metrics).
- Postfix process health, CPU, memory, disk, and network metrics.
- Rspamd availability, scan latency, and verdict distribution once introduced.

Use structured logs with a stable queue ID/message ID and tenant/mailbox correlation identifiers where safe. Avoid logging message bodies, authentication secrets, and unnecessary personal data.

## 12. Implementation phases and exit criteria

### Phase 0 — Architecture decisions and operational prerequisites

**Tasks**

- Confirm the hosted-domain model: one shared domain, custom user domains, or both.
- Confirm canonical address and alias semantics.
- Decide whether ingress uses LMTP (recommended) or SMTP for final delivery.
- Decide private-network/TLS/authentication requirements for LMTP.
- Decide the internal Rosalind-to-Rosalind delivery path.
- Choose the authoritative DKIM signing layer.
- Choose static IP and hosting/network provider; verify inbound and outbound TCP/25 availability.
- Define expected mailbox count, message volume, message size, retention, and availability targets.

**Exit criteria**

- Architecture decision record approved.
- DNS and network prerequisites documented.
- Failure/acknowledgement behavior agreed.

### Phase 1 — Local development environment

**Tasks**

- Add Postfix ingress and egress services to the development deployment.
- Add a dedicated routing schema/table/view and test data.
- Configure Stalwart with an internal LMTP listener.
- Configure Postfix PostgreSQL lookup maps.
- Keep TLS and secrets realistic even in development (development CA/secrets, not production credentials).
- Add scripts to send test inbound/outbound messages and inspect queues/logs.

**Exit criteria**

- A message from an external test MTA can be accepted by ingress and delivered to a test Stalwart mailbox.
- A Stalwart test account can submit outbound mail to a controlled external test domain through egress.
- No manual Postfix reload is needed when a test mailbox route is added or changed.

### Phase 2 — Dynamic recipient routing

**Tasks**

- Implement the canonical route projection and indexes.
- Implement the read-only Postfix DB role.
- Configure `relay_domains`, `relay_recipient_maps`, and recipient-level `transport_maps`.
- Confirm lookup precedence and normalization for case, internationalized domains, aliases, and plus-addressing policy.
- Configure LMTP delivery to each test instance.
- Implement routing publication only after instance health checks pass.

**Exit criteria**

- Valid recipients route to the correct Stalwart instance.
- Unknown recipients are rejected during SMTP RCPT validation.
- Address additions/removals/route changes become visible without Postfix reload.
- Registry failure produces a temporary failure, not false permanent rejection.

### Phase 3 — Durable queues and failure handling

**Tasks**

- Persist Postfix queue directories on durable volumes.
- Configure deferred delivery retry behavior and queue lifetime.
- Set bounded LMTP connection and delivery concurrency.
- Implement queue monitoring and alerts.
- Define behavior for suspended users, missing routes, and unavailable Stalwart containers.
- Test ingress node restart and mailbox instance restart while messages are queued.

**Exit criteria**

- A message accepted by ingress survives Postfix process/container restart.
- If the target Stalwart instance is offline, mail remains queued and is delivered after recovery.
- The ingress never reports success before queue persistence.
- Queue growth and oldest-message age are visible and alertable.

### Phase 4 — Authenticated outbound relay

**Tasks**

- Configure Stalwart instances to use Postfix egress as a smart host for external recipients.
- Provision a unique relay credential per Stalwart instance/mailbox identity.
- Enforce sender-login mapping or an equivalent policy tying credentials to allowed envelope senders.
- Enforce per-tenant and global limits.
- Configure retry, bounce, and queue-expiry behavior.
- Add explicit internal-domain routing to prevent loops and public MX hairpinning.

**Exit criteria**

- Valid Stalwart submissions are relayed successfully.
- Unauthenticated external clients cannot relay through egress.
- A tenant cannot send using another tenant's sender address.
- Internal Rosalind-to-Rosalind delivery reaches the destination user's Stalwart instance exactly once.
- Temporary remote failures are retried; permanent failures are surfaced correctly.

### Phase 5 — Domain authentication and deliverability

**Tasks**

- Configure static egress IPs and matching PTR/rDNS.
- Publish SPF records for the actual egress path.
- Configure DKIM keys and signing at the selected single signing layer.
- Publish DMARC in monitoring mode, review reports, then define an enforcement policy.
- Configure TLS certificates, MTA-STS, and evaluate DANE/DNSSEC where appropriate.
- Establish initial outbound limits and IP/domain warm-up policy.
- Add bounce and complaint monitoring.

**Exit criteria**

- SPF, DKIM, and DMARC alignment pass tests for representative messages.
- Forward/reverse DNS is correct.
- TLS is valid and remote delivery tests show no avoidable certificate or hostname errors.
- Sending limits and abuse response procedures are documented.

### Phase 6 — Spam filtering and content policy

**Tasks**

- Deploy Rspamd and integrate it with Postfix using Milter.
- Start in observation/scoring mode and collect test results.
- Configure inbound spam/phishing policies and outbound abuse controls separately.
- Decide fail-open versus temporary-failure behavior if Rspamd is unavailable.
- Add attachment scanning if required, with size and timeout limits.
- Protect Rspamd administration interfaces and Redis/state storage.

**Exit criteria**

- Known test spam and ham samples produce expected scores.
- False-positive review process exists.
- Scanner outage behavior is tested and documented.
- Outbound abuse patterns trigger limits or suspension as designed.

### Phase 7 — Production hardening and rollout

**Tasks**

- Deploy at least two ingress/egress nodes if required by the availability target.
- Configure MX records and production certificates.
- Establish backup/recovery for routing registry and mailbox data; document that Postfix queue recovery is handled separately through persistent queue volumes and node recovery.
- Load-test recipient lookups, ingress connections, LMTP concurrency, queue throughput, and egress delivery.
- Run chaos/failure tests: registry unavailable, Stalwart offline, Postfix node restart, DNS failure, Rspamd outage, full disk, and remote MX deferrals.
- Create runbooks for queue inspection, retries, stuck deliveries, credential revocation, spam incidents, and mailbox migration.
- Canary production sending with a limited number of accounts/domains.

**Exit criteria**

- Load and failure tests meet the defined service objectives.
- Alerts and on-call procedures are in place.
- No open-relay or cross-tenant sender-spoofing path remains in security tests.
- Canary mail is authenticated and deliverable, with queue/retry behavior verified.

### Phase 8 — Scale and optimization (only when justified)

**Potential work**

- Add a socketmap routing adapter if SQL lookup maps become insufficient.
- Add local caching only with explicit invalidation/version semantics.
- Separate queue workers or egress pools by tenant tier or traffic class.
- Add dedicated egress IP pools only when reputation/volume requirements justify them.
- Add multi-region ingress/egress and mailbox migration orchestration if required.
- Evaluate whether the mailbox routing registry should become a replicated read model.

**Exit criteria**

- Each optimization addresses a measured bottleneck or a defined availability requirement.
- Complexity is justified by operational evidence, not anticipated scale alone.

## 13. Test matrix

| Scenario | Expected behavior |
|---|---|
| Valid inbound recipient; Stalwart healthy | Message accepted and delivered to correct mailbox |
| Unknown recipient | SMTP permanent rejection at RCPT; no queue/backscatter |
| Routing DB unavailable at RCPT | Temporary SMTP failure; sender retries |
| Stalwart offline after message acceptance | Message remains in ingress queue and retries |
| Stalwart route changed | New messages use new endpoint; in-flight delivery is safe during migration |
| Postfix ingress restarts | Persisted queue resumes delivery |
| Unauthenticated external client submits outbound mail | Rejected |
| Authenticated Stalwart submits authorized sender | Accepted subject to policy/limits |
| Tenant A authenticates and claims Tenant B sender | Rejected |
| External MX temporarily unavailable | Deferred and retried |
| External MX permanently rejects recipient | Bounce/DSN handled correctly |
| Rosalind user A sends to Rosalind user B | Delivered internally once; no external delivery loop |
| Rspamd unavailable | Configured fail-open/defer policy is followed and observable |
| Egress queue disk near capacity | Alert fires and acceptance policy prevents disk exhaustion |
| One ingress node unavailable | Remaining MX/ingress capacity accepts new mail |
| One egress node unavailable | Remaining relay capacity works; queued mail on failed node is recoverable |

## 14. Decisions still to make

1. **Domain model:** Does each Rosalind user receive an address on a shared Rosalind domain, bring a custom domain, or both?
2. **Inbound delivery protocol:** Use LMTP from Postfix to Stalwart (recommended) or SMTP on a private authenticated listener?
3. **LMTP trust:** Is a private isolated network plus firewall sufficient for MVP, or is TLS/mTLS required immediately?
4. **Internal delivery:** Should same-domain messages pass through ingress routing, or should a dedicated internal delivery route use the same registry?
5. **DKIM signer:** Stalwart per instance or shared egress/Rspamd tier? Select one authoritative signer per domain.
6. **Outbound identity:** Per-instance SASL credentials or another workload identity mechanism, and how sender permissions map to that identity.
7. **Availability target:** One gateway node initially, or redundant ingress/egress from first production release?
8. **Hosting:** Confirm provider support for inbound and outbound TCP/25, static public IPs, PTR records, and reputation management.

## 15. Recommended first engineering milestone

Keep the first milestone deliberately narrow:

1. One Postfix ingress instance.
2. One Postfix egress instance.
3. Two test Stalwart instances, each with its own persistence.
4. One PostgreSQL routing projection with read-only Postfix credentials.
5. Dynamic `relay_recipient_maps` and recipient-level `transport_maps`.
6. Private LMTP delivery to the two Stalwart instances.
7. Authenticated outbound submission from both Stalwart instances through egress.
8. Automated tests for recipient isolation, sender authorization, unavailable mailbox instances, queue persistence, and internal user-to-user delivery.

Do not add Rspamd, multi-region support, custom routing microservices, or Kubernetes-specific complexity until this end-to-end milestone is reliable.

## 16. Official technical references

- [Postfix lookup table overview](https://www.postfix.org/DATABASE_README.html) — lookup tables and SQL-backed maps.
- [Postfix PostgreSQL how-to](https://www.postfix.org/PGSQL_README.html) — PostgreSQL map configuration and connection considerations.
- [Postfix transport table](https://www.postfix.org/transport.5.html) — `transport_maps`, `transport:nexthop`, SMTP/LMTP destination syntax.
- [Postfix relay domains and recipient maps](https://www.postfix.org/postconf.5.html) — `relay_domains` and `relay_recipient_maps` behavior.
- [Postfix socketmap table](https://www.postfix.org/socketmap_table.5.html) — alternative dynamic lookup adapter if needed later.
- [Postfix SMTP access controls](https://www.postfix.org/SMTPD_ACCESS_README.html) — relay restrictions and policy delegation.
- [Stalwart MTA overview](https://stalw.art/docs/mta/) — SMTP stages, queue acceptance, and LMTP listener behavior.
- [Stalwart SMTP/LMTP proxy routing](https://www.stalw.art/docs/cluster/proxy/routing/smtp/) — why unauthenticated SMTP/LMTP pass-through uses a fixed backend rather than per-account routing.
- [Stalwart outbound routing](https://stalw.art/docs/mta/outbound/routing/) — relay routes and smart-host configuration.
- [Stalwart outbound strategies](https://stalw.art/docs/mta/outbound/strategy/) — route selection for remote mail.
- [Rspamd Postfix integration](https://docs.rspamd.com/tutorials/integration/) — Milter integration.
- [Rspamd proxy worker](https://docs.rspamd.com/workers/rspamd_proxy/) — Milter proxying, load balancing, and scanner integration.
