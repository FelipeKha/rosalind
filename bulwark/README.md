# bulwark

One Bulwark webmail instance backed by both local Stalwart profiles.

Bulwark is presentation software: it talks JMAP to Stalwart and keeps no copy
of the mail. Its `/app/data` volume stores only Bulwark settings, sessions and
admin state.

## How routing works

Bulwark exposes both Stalwart instances as selectable JMAP servers:

| Server entry | Stalwart backend | Browser JMAP URL |
|---|---|---|
| `alice` | `mail-alice` | `http://localhost:8180` |
| `bob` | `mail-bob` | `http://localhost:8181` |

Both entries use the same Keycloak realm as their OAuth issuer. The login page
lists the servers; users choose the profile and then use "Sign in with SSO".
Password login can auto-pick the profile from the typed email domain.

Bulwark's own server reaches Stalwart through Docker service names
(`http://mail-alice:8080`, `http://mail-bob:8080`), while the browser uses the
loopback JMAP ports.

## Quick start

The email-server sub-project must be running first because both share the
external `rosalind-mail` Docker network.

```sh
(cd .. && docker compose up -d)          # Keycloak
(cd .. && just keycloak-bootstrap)       # beta users + Bulwark OAuth/session secrets
(cd ../email-server && just up)          # Stalwart + OIDC + browser JMAP CORS
cp .env.example .env                     # optional; bootstrap writes the secrets
just up
```

Open <http://localhost:8081>. Choose Alice or Bob and sign in through Keycloak.

Verify the health endpoint and both SSO routes:

```sh
just smoke
```

## Keycloak OAuth

Bulwark is the `bulwark-webmail` Keycloak client. `just keycloak-bootstrap`
creates or updates that client and writes the OAuth, session and admin secrets
to `bulwark/.env` (mode 600).

The OAuth callback is locale-prefixed
(`http://localhost:8081/<locale>/auth/callback`), so the development client
allows `http://localhost:8081/*` and `http://127.0.0.1:8081/*`. Production
deployments should register exact callback URIs.

## Stalwart requirements

The browser talks directly to Stalwart JMAP from the webmail origin, so both
Stalwart instances must allow CORS. The email-server provisioning sets:

- `Http.usePermissiveCors = true`
- `Http.clientIpSource = xForwardedFor`
- `Http.forwardedHops = 1`

For an existing local mail stack, run `just enable-bulwark` (or
`cd ../email-server && just enable-bulwark`) once before starting Bulwark.

## Notes

- This is a local-development setup. Bulwark is reachable on loopback only.
- Stalwart remains the source of truth; Bulwark keeps no mailbox data.
- `just down` keeps the Bulwark settings volume. Remove `bulwark_data` manually
  for a clean Bulwark state.
