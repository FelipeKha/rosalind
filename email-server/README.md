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
(cd .. && docker compose up -d)     # Keycloak and Rosalind infrastructure
(cd .. && just keycloak-bootstrap)  # beta users + Bulwark OAuth/session secrets
cp .env.example .env                # optional; compose has the same defaults
just up                             # provision, enable OIDC, start servers
just oauth-smoke                    # Keycloak token -> IMAP/SMTP XOAUTH2
```

Start the Bulwark web client from the sibling sub-project:

```sh
cd ../bulwark && just up
```

Open <http://localhost:8081>, choose Alice or Bob, and sign in through Keycloak.

## How provisioning works

Stalwart v1 stores configuration in its data store, not only in
`config.json`. The first run therefore:

1. Generates the dev TLS certificate and starts PostgreSQL/SeaweedFS.
2. Starts each Stalwart instance in recovery mode.
3. Applies `provisioning/<profile>.ndjson` with `stalwart-cli`: domain,
   blob/search stores, STARTTLS listeners, admin user and profile user.
4. Registers the TLS certificate and (before OIDC) the read-only connector
   app password.
5. Stops recovery mode, starts the normal servers, and enables the Keycloak
   OIDC directory.

Plans are rendered from `provisioning/*.ndjson.tmpl` using `.env` values.
Re-running `just init` is idempotent.

`config/<profile>/config.json` contains only that profile's data store
connection. Moving a profile's data later means pointing that file at another
PostgreSQL database and migrating the database/bucket; the other profile is
unaffected.

## Keycloak OIDC and TLS

Human mail authentication uses Keycloak. `scripts/enable-oidc.sh` creates a
Stalwart `Directory` of type `Oidc` for both profiles through JMAP and sets it
as the default authentication directory. Stalwart validates the access token's
issuer and `stalwart-mail` audience against the realm.

Stalwart accepts XOAUTH2/OAUTHBEARER **only over TLS**, so the provisioning
steps generate a self-signed dev certificate (`scripts/generate-dev-certs.sh`)
and register it with Stalwart. IMAP and submission listeners use STARTTLS.

Bulwark talks JMAP over the loopback HTTP listeners. Provisioning enables
`Http.usePermissiveCors` and makes Stalwart read the browser address from
`X-Forwarded-For`. For an existing local mail stack, run `just enable-bulwark`
once so the browser can reach JMAP from the webmail origin.

The source-integration connector does not use OAuth: Stalwart app passwords
continue to work with an external directory. Provisioning creates that
read-only credential before enabling OIDC; if you re-provision an existing
OIDC-enabled stack, create the credential first or reset the mail volumes.

Useful commands:

```sh
just certs          # generate the dev TLS certificate
just enable-oidc    # set the Keycloak OIDC directory for both profiles
just oauth-smoke    # obtain a token and test IMAP/SMTP XOAUTH2
```

The issuer URL must be reachable from the host and the Stalwart containers:
`http://host.docker.internal:8080/realms/rosalind` in this beta setup.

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
| Alice JMAP (browser-facing) | `127.0.0.1:8180` |
| Bob JMAP (browser-facing) | `127.0.0.1:8181` |

## Local-development security notes

This stack uses plaintext IMAP, SMTP and JMAP on a private Docker network and
loopback so local development stays simple. Do not expose these ports beyond
loopback. A TLS profile (self-signed or mkcert certificates) is a follow-up,
not part of v1.

## Data and backups

Mail metadata lives in PostgreSQL and message blobs live in SeaweedFS. Back up
both or neither: a PostgreSQL-only backup cannot restore messages.

`just reset` deletes the email sub-project's volumes. It does not touch the
main Rosalind PostgreSQL or SeaweedFS volumes.
