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

## OAuth2 (proof of concept, disabled by default)

Keycloak can act as Roundcube's OAuth2 provider, but Roundcube's documented
OAuth2 setup requires **fixed** IMAP/SMTP hosts. That conflicts with the
`virtuser_query` dynamic host routing used to serve several Stalwart profiles
from one login page.

Before enabling OAuth2, prove end-to-end:

1. Keycloak login and `/index.php/login/oauth` callback succeed.
2. Roundcube exchanges the code (`client_secret_post`) and refreshes tokens.
3. The identity claim resolves to the correct mailbox/profile.
4. `virtuser_query` or a replacement selects the right Stalwart instance.
5. IMAP and SMTP XOAUTH2 authenticate to that instance.
6. Logout, expiry and account suspension behave correctly.

The scaffold at `config/99-oauth.php.example` shows the required settings.
Copy it to `99-oauth.php` only after selecting a routing approach (a stable
mail gateway or per-profile Roundcube). Keep the current password login until
the full flow passes.

## Notes

- This is a local-development setup. Roundcube is reachable on loopback only.
- Roundcube connects to Stalwart over plaintext on the private Docker network.
  Add TLS (self-signed or mkcert) before exposing anything beyond localhost.
- `just down` keeps volumes. Remove `roundcube_db_data` manually for a clean
  Roundcube database.
