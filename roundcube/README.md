# roundcube

Per-profile Roundcube webmail instances backed by Keycloak OAuth2.

Roundcube is presentation software: it reads mail over IMAP and submits over
SMTP. It does not own authoritative mailbox data. Its own PostgreSQL database
stores only Roundcube UI state (preferences, identities, sessions).

## How profile routing works

Each beta instance has a fixed backend, because Roundcube OAuth2 requires fixed
IMAP/SMTP hosts:

| Instance | Stalwart backend |
|---|---|
| `roundcube-alice` (`8081`) | `mail-alice` |
| `roundcube-bob` (`8082`) | `mail-bob` |

The old `virtuser_query` mapping remains only for the password fallback path
(`ROUNDCUBE_OAUTH_ENABLED=false`).

## Quick start

The email-server sub-project must be running first because both shares the
external `rosalind-mail` Docker network.

```sh
(cd .. && docker compose up -d)          # Keycloak
(cd .. && just keycloak-bootstrap)       # beta users + Roundcube secret
(cd ../email-server && just up)          # Stalwart + OIDC directory
cp .env.example .env                     # optional; compose has defaults
just up
```

Open <http://localhost:8081> for Alice or <http://localhost:8082> for Bob; each
redirects to Keycloak.

Verify routing for both profiles:

```sh
just smoke
```

## OAuth2 with Keycloak

OAuth2 requires **fixed** IMAP/SMTP hosts, so the beta runs one Roundcube per
profile instead of the `virtuser_query` dynamic host mapping:

| URL | Backend | Keycloak user |
|---|---|---|
| <http://localhost:8081> | `mail-alice` | `alice@alice.rosalind.test` |
| <http://localhost:8082> | `mail-bob` | `bob@bob.rosalind.test` |

Both instances use the `roundcube-webmail` Keycloak client. The client secret is
written to `roundcube/.env` by `just keycloak-bootstrap`; it is never committed.
`config/99-oauth.php` enables OAuth and uses STARTTLS for IMAP/SMTP so Stalwart
can accept XOAUTH2 tokens. The self-signed dev certificate is trusted only for
this local beta.

`config/99-rosalind.php` keeps the old `virtuser_query` password path only for
`ROUNDCUBE_OAUTH_ENABLED=false` debugging.

## Notes

- This is a local-development setup. Roundcube is reachable on loopback only.
- Roundcube connects to Stalwart over plaintext on the private Docker network.
  Add TLS (self-signed or mkcert) before exposing anything beyond localhost.
- `just down` keeps volumes. Remove `roundcube_db_data` manually for a clean
  Roundcube database.
