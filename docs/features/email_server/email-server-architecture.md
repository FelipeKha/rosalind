# Local Email Server Architecture — Version 1

**Environment:** MacBook Pro M2 · macOS · Docker Compose  
**Status:** Implemented baseline for local development

## Decisions

- **One Stalwart instance per profile.** Stalwart's data store is configured per
  server process, so per-user databases require per-user Stalwart processes.
  The email-server sub-project launches one instance per profile.
- **Each profile owns its authoritative mail data.** Profile A uses
  `stalwart_alice` in PostgreSQL and the `stalwart-alice` SeaweedFS bucket;
  profile B uses `stalwart_bob` and `stalwart-bob`.
- **One Roundcube login.** Roundcube's built-in `virtuser_query` plugin maps a
  full email login to the correct Stalwart instance. Roundcube's PostgreSQL
  database stores only UI state, not mailbox contents.
- **Self-contained sub-projects.** `email-server/` and `roundcube/` own their
  PostgreSQL/SeaweedFS services and share only the external `rosalind-mail`
  Docker network.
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

        subgraph RC["roundcube sub-project"]
            RCDB[("Roundcube PostgreSQL<br/>UI state + login → host map")]
            RCUI["Roundcube<br/>one login page"]
            RCUI --> RCDB
        end

        USER["Web browser"] -->|"HTTP · localhost:8081"| RCUI
        RCUI -->|"IMAP · SMTP"| A
        RCUI -->|"IMAP · SMTP"| B
        A <-->|"SMTP relay · local profiles"| B
    end

    EXTERNAL["External mail servers"] -.->|"Future"| A
    A -.->|"Future"| EXTERNAL
```

## Component responsibilities

| Component | Responsibility |
|---|---|
| Stalwart (per profile) | Mail server: IMAP, SMTP submission, mailbox management |
| PostgreSQL (email stack) | One database per profile: accounts, mailboxes, metadata, indexes |
| SeaweedFS (email stack) | One bucket per profile: raw MIME messages and attachments |
| Roundcube | Browser webmail, one login page, routed per profile |
| Roundcube PostgreSQL | Preferences, identities, sessions, login → IMAP host mapping |
| Docker Compose | Container orchestration and the shared `rosalind-mail` network |

## Storage organisation

| Storage | Contents |
|---|---|
| PostgreSQL — `stalwart_alice` | Alice's accounts, mailbox metadata and indexes |
| PostgreSQL — `stalwart_bob` | Bob's accounts, mailbox metadata and indexes |
| SeaweedFS — `stalwart-alice` | Alice's raw messages and attachments |
| SeaweedFS — `stalwart-bob` | Bob's raw messages and attachments |
| Roundcube PostgreSQL — `roundcube` | Webmail UI state and `mail_accounts` routing table |

Moving a profile's data to another host later means updating only that profile's
`config/<profile>/config.json` and migrating its database/bucket. The other
profile is unaffected.

## Provisioning

Stalwart v1 stores almost all configuration in its data store. On the first run
the email-server sub-project:

1. Starts PostgreSQL and SeaweedFS and creates both buckets.
2. Starts both Stalwart instances in recovery mode.
3. Applies `provisioning/<profile>.ndjson` with `stalwart-cli`:
   domain, S3 blob store, search store, listeners, administrator and profile
   user, and the cross-profile SMTP relay route.
4. Stops recovery mode and starts the normal instances.

Plans are rendered from `provisioning/*.ndjson.tmpl` using `.env` values.
Re-running provisioning is idempotent: it upserts domains and accounts by
natural key and updates singleton objects in place.

## Login routing

| Login | IMAP/SMTP backend |
|---|---|
| `alice@alice.rosalind.test` | `mail-alice` |
| `bob@bob.rosalind.test` | `mail-bob` |

Roundcube resolves the host through `virtuser_query` against the
`mail_accounts` table. SMTP uses `%h`, so submission follows the same profile.

## Network and ports

Everything stays on the private `rosalind-mail` Docker network. Only loopback
debugging ports are published to the host.

| Service | Host address |
|---|---|
| Email PostgreSQL | `127.0.0.1:5433` |
| Email SeaweedFS S3 | `127.0.0.1:8334` |
| Alice IMAP / submission / SMTP | `1143` / `1587` / `1025` |
| Bob IMAP / submission / SMTP | `2143` / `2587` / `2025` |
| Roundcube PostgreSQL | `127.0.0.1:5434` |
| Roundcube web UI | `http://localhost:8081` |

## Local mail delivery

- Self-send is handled by each Stalwart instance's local route.
- Alice → Bob and Bob → Alice use explicit `Relay` routes to the other
  Stalwart container on the `rosalind-mail` network.
- No DNS, public MX, SPF, DKIM publication or ACME is required for local
  development.

## Security notes

Plaintext IMAP and SMTP are used only on the private Docker network so local
development stays simple. Debugging ports are bound to `127.0.0.1`. A TLS
profile using self-signed or `mkcert` certificates is a follow-up before this
stack is exposed beyond the local machine.

## Backup and restore

Message metadata and message blobs are stored separately. Back up both the
email PostgreSQL databases and the SeaweedFS volumes, or neither: a
PostgreSQL-only backup cannot restore message contents.

`just mail-reset` deletes only the email sub-project's volumes. It does not
touch the main Rosalind PostgreSQL or SeaweedFS data. Do not use the root
`docker compose down -v` to reset the mail stack.
