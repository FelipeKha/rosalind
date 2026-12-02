# email-server

Local development mail infrastructure for Rosalind.

One Stalwart instance runs per profile. Each profile has its own PostgreSQL
database and SeaweedFS bucket, so a user's authoritative mail data is isolated
from every other user. The sub-project is self-contained and owns its own
PostgreSQL and SeaweedFS services.

## Profiles

| Profile | Email | Stalwart service | PostgreSQL database | S3 bucket |
|---|---|---|---|---|
| Alice | `alice@alice.rosalind.test` | `mail-alice` | `stalwart_alice` | `stalwart-alice` |
| Bob | `bob@bob.rosalind.test` | `mail-bob` | `stalwart_bob` | `stalwart-bob` |

Default local passwords are in `.env.example`. They are development-only.

## Quick start

```sh
cp .env.example .env   # optional; compose has the same defaults
just up                # provisions on first run, then starts both servers
just smoke             # sends self and cross-profile messages
```

Start the Roundcube web client from the sibling sub-project:

```sh
cd ../roundcube && just up
```

Open <http://localhost:8081> and sign in as either profile using its full
email address.

## How provisioning works

Stalwart v1 stores configuration in its data store, not only in
`config.json`. The first run therefore:

1. Starts PostgreSQL and SeaweedFS, and creates one bucket per profile.
2. Starts each Stalwart instance in recovery mode.
3. Applies `provisioning/<profile>.ndjson` with `stalwart-cli`: domain,
   blob/search stores, listeners, admin user and profile user.
4. Stops recovery mode and starts the normal servers.

Plans are rendered from `provisioning/*.ndjson.tmpl` using `.env` values.
Re-running `just init` is idempotent.

`config/<profile>/config.json` contains only that profile's data store
connection. Moving a profile's data later means pointing that file at another
PostgreSQL database and migrating the database/bucket; the other profile is
unaffected.

## Optional Keycloak OIDC (proof of concept)

`scripts/stalwart-oidc.py` creates a Stalwart `Directory` of type `Oidc` and
sets it as the default authentication directory through Stalwart's JMAP
management API. It is opt-in and does not change mailbox provisioning.

The issuer URL must be reachable **from the Stalwart containers**, and the
token audience must match the realm's `stalwart-mail` client. Use `--dry-run`
to inspect the exact payloads first:

```sh
python3 scripts/stalwart-oidc.py \
  --url http://127.0.0.1:8182 \
  --user admin --password "$STALWART_RECOVERY_PASSWORD" \
  --issuer-url http://keycloak:8080/realms/rosalind \
  --username-domain alice.rosalind.test \
  --audience stalwart-mail \
  --dry-run
```

Validate JMAP, IMAP and SMTP with a real access token before making the
directory the default for a profile. Keep password login available until that
test passes.

## Local mail flow

- Self-send (Alice -> Alice, Bob -> Bob) uses Stalwart's local route.
- Cross-profile send (Alice -> Bob) uses an explicit SMTP relay route to the
  other container on the `rosalind-mail` network.
- External inbound/outbound mail is intentionally out of scope.

## Ports

Only loopback debugging ports are published. IMAP/SMTP between containers
stays on the private `rosalind-mail` Docker network.

| Service | Host address |
|---|---|
| PostgreSQL | `127.0.0.1:5433` |
| SeaweedFS S3 | `127.0.0.1:8334` |
| Alice IMAP / submission / SMTP | `1143` / `1587` / `1025` |
| Bob IMAP / submission / SMTP | `2143` / `2587` / `2025` |

## Local-development security notes

This stack uses plaintext IMAP and SMTP on a private Docker network so local
development stays simple. Do not expose these ports beyond loopback. A TLS
profile (self-signed or mkcert certificates) is a follow-up, not part of v1.

## Data and backups

Mail metadata lives in PostgreSQL and message blobs live in SeaweedFS. Back up
both or neither: a PostgreSQL-only backup cannot restore messages.

`just reset` deletes the email sub-project's volumes. It does not touch the
main Rosalind PostgreSQL or SeaweedFS volumes.
