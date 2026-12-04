# Local Email Server Architecture — Version 1

> **Status: Superseded (historical).** The static Alice/Bob stack described here
> has been replaced by the control-plane-managed per-user architecture: shared
> mail PostgreSQL/S3 infrastructure, one JMAP gateway, one Bulwark deployment,
> and one isolated Stalwart pod per user. See
> `docs/rosalind-docker-mvp-implementation-plan.md` and `jmap-gateway/`.

**Environment:** MacBook Pro M2 · macOS · Docker Compose  
**Status:** Superseded by the control-plane-managed per-user mail architecture

## Decisions

- **One Stalwart instance per profile.** Stalwart's data store is configured per
  server process, so per-user databases require per-user Stalwart processes.
  The email-server sub-project launches one instance per profile.
- **Each profile owns its authoritative mail data.** Profile A uses
  `stalwart_alice` in PostgreSQL and the `stalwart-alice` SeaweedFS bucket;
  profile B uses `stalwart_bob` and `stalwart-bob`.
- **One Bulwark instance.** Bulwark exposes both Stalwart instances as JMAP
  server entries behind one login page. It keeps no mailbox data; its own data
  volume stores only settings, sessions and admin state.
- **Self-contained sub-projects.** `email-server/` and `bulwark/` own their
  services and share only the external `rosalind-mail` Docker network.
- **External mail is postponed.** Inbound/outbound internet mail and public TLS
  are deliberately out of scope for v1.

## Architecture diagram

```mermaid
flowchart TB
    subgraph MAC["MacBook Pro M2 · macOS"]
        subgraph EMAILPROJECT["email-server sub-project"]
            PG[("PostgreSQL 18")]
            PG_A[("stalwart_alice")]
            PG_B[("stalwart_bob")]
            S3[("SeaweedFS S3")]
            B_A[("stalwart-alice")]
            B_B[("stalwart-bob")]
            A["Stalwart · Alice"]
            B["Stalwart · Bob"]

            PG --- PG_A
            PG --- PG_B
            S3 --- B_A
            S3 --- B_B
            A --> PG_A
            A --> B_A
            B --> PG_B
            B --> B_B
        end

        subgraph BW["bulwark sub-project"]
            BWDATA[("Bulwark data volume<br/>settings + sessions")]
            BWUI["Bulwark<br/>one login page, two servers"]
            BWUI --> BWDATA
        end

        USER["Web browser"] -->|"HTTP · mail.rosalind.test"| BWUI
        BWUI -->|"JMAP · mail-alice:8080"| A
        BWUI -->|"JMAP · mail-bob:8080"| B
        USER -->|"JMAP · localhost:8180/8181 (CORS)"| A
        USER -->|"JMAP · localhost:8180/8181 (CORS)"| B
        A <-->|"SMTP relay · local profiles"| B
    end

    EXTERNAL["External mail servers"] -.->|"Future"| A
    A -.->|"Future"| EXTERNAL
```

## Component responsibilities

| Component | Responsibility |
|---|---|
| Stalwart (per profile) | Mail server: IMAP, SMTP submission, JMAP, mailbox management |
| PostgreSQL (email stack) | One database per profile: accounts, mailboxes, metadata, indexes |
| SeaweedFS (email stack) | One bucket per profile: raw MIME messages and attachments |
| Bulwark | Browser webmail, one login page, two JMAP server entries |
| Bulwark data volume | Settings, sessions and admin state; never mailbox data |
| Docker Compose | Container orchestration and the shared `rosalind-mail` network |

## Storage organisation

| Storage | Contents |
|---|---|
| PostgreSQL — `stalwart_alice` | Alice's accounts, mailbox metadata and indexes |
| PostgreSQL — `stalwart_bob` | Bob's accounts, mailbox metadata and indexes |
| SeaweedFS — `stalwart-alice` | Alice's raw messages and attachments |
| SeaweedFS — `stalwart-bob` | Bob's raw messages and attachments |
| Bulwark volume — `bulwark_data` | Webmail settings, sessions and admin state |

Moving a profile's data to another host later means updating only that profile's
`config/<profile>/config.json` and migrating its database/bucket. The other
profile is unaffected. Bulwark's server entry for that profile must be updated
to the new JMAP URL.

## Provisioning

Stalwart v1 stores almost all configuration in its data store. On the first run
the email-server sub-project:

1. Starts PostgreSQL and SeaweedFS and creates both buckets.
2. Starts both Stalwart instances in recovery mode.
3. Applies `provisioning/<profile>.ndjson` with `stalwart-cli`:
   domain, S3 blob store, search store, listeners, administrator and profile
   user, browser-facing JMAP CORS, and the cross-profile SMTP relay route.
4. Stops recovery mode and starts the normal instances.

Plans are rendered from `provisioning/*.ndjson.tmpl` using `.env` values.
Re-running provisioning is idempotent: it upserts domains and accounts by
natural key and updates singleton objects in place.

For an existing local stack, `just enable-bulwark` applies the browser-facing
JMAP settings (`Http.usePermissiveCors`, `clientIpSource`, `forwardedHops`)
without resetting mail data.

## Login routing

| Login | JMAP backend | Server entry |
|---|---|---|
| `alice@alice.rosalind.test` | `mail-alice` | `alice` |
| `bob@bob.rosalind.test` | `mail-bob` | `bob` |

Bulwark lists both entries on its login page. Users choose a profile and sign
in through Keycloak. Password login can auto-pick the profile from the typed
email domain. Each server entry uses the same Keycloak realm as its OIDC issuer.

## Network and ports

Everything stays on the private `rosalind-mail` Docker network. Only loopback
debugging ports are published to the host.

| Service | Host address |
|---|---|
| Email PostgreSQL | `127.0.0.1:5433` |
| Email SeaweedFS S3 | `127.0.0.1:8334` |
| Alice IMAP / submission / SMTP | `1143` / `1587` / `1025` |
| Bob IMAP / submission / SMTP | `2143` / `2587` / `2025` |
| Alice JMAP (browser-facing) | `127.0.0.1:8180` |
| Bob JMAP (browser-facing) | `127.0.0.1:8181` |
| Bulwark web UI | `https://mail.rosalind.test` |

## Local mail delivery

- Self-send is handled by each Stalwart instance's local route.
- Alice → Bob and Bob → Alice use explicit `Relay` routes to the other
  Stalwart container on the `rosalind-mail` network.
- No DNS, public MX, SPF, DKIM publication or ACME is required for local
  development.

## Security notes

Plaintext IMAP, SMTP and JMAP are used only on the private Docker network and
loopback. Debugging ports are bound to `127.0.0.1`. Bulwark's browser reaches
Stalwart JMAP directly, so Stalwart enables permissive CORS and trusts
`X-Forwarded-For` from Bulwark for local rate limiting. Replace both with an
explicit CORS allowlist and a TLS reverse proxy before exposing this stack
beyond the local machine.

## Backup and restore

Message metadata and message blobs are stored separately. Back up both the
email PostgreSQL databases and the SeaweedFS volumes, or neither: a
PostgreSQL-only backup cannot restore message contents.

The Bulwark volume holds only UI settings and sessions; it can be recreated
without losing mail.

`just mail-reset` deletes only the email sub-project's volumes. It does not
touch the main Rosalind PostgreSQL or SeaweedFS data. Do not use the root
`docker compose down -v` to reset the mail stack.
