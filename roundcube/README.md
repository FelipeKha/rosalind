# roundcube

One Roundcube webmail login for all local Stalwart profiles.

Roundcube is presentation software: it reads mail over IMAP and submits over
SMTP. It does not own authoritative mailbox data. Its own PostgreSQL database
stores only Roundcube UI state (preferences, identities, sessions).

## How profile routing works

The built-in `virtuser_query` plugin reads `mail_accounts` from the Roundcube
database and sets the IMAP host for the login:

| Login | Stalwart backend |
|---|---|
| `alice@alice.rosalind.test` | `mail-alice` |
| `bob@bob.rosalind.test` | `mail-bob` |

SMTP uses `%h`, which resolves to the same host, so a session stays on one
profile's Stalwart instance.

## Quick start

The email-server sub-project must be running first because both shares the
external `rosalind-mail` Docker network.

```sh
cp .env.example .env   # optional; compose has the same defaults
(cd ../email-server && just up)
just up
```

Open <http://localhost:8081> and sign in with a profile's full email address.

Verify routing for both profiles:

```sh
just smoke
```

## Notes

- This is a local-development setup. Roundcube is reachable on loopback only.
- Roundcube connects to Stalwart over plaintext on the private Docker network.
  Add TLS (self-signed or mkcert) before exposing anything beyond localhost.
- `just down` keeps volumes. Remove `roundcube_db_data` manually for a clean
  Roundcube database.
