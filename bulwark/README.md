# bulwark

One shared Bulwark webmail instance backed by the Rosalind JMAP gateway.

Bulwark is presentation software: it talks JMAP to the gateway and keeps no copy
of the mail. Its `/app/data` volume stores only Bulwark settings, sessions and
admin state.

## How routing works

Bulwark exposes a single JMAP server entry — the gateway — and never holds a
per-user Stalwart endpoint or a tenant list.

| Entry | Value |
|---|---|
| Browser JMAP URL | `http://localhost:8088` |
| Bulwark server JMAP URL | `http://rosalind-jmap-gateway:8088` |
| OAuth issuer | `http://auth.rosalind.test:8080/realms/rosalind` |

The Keycloak dev host is `auth.rosalind.test`; add `127.0.0.1 auth.rosalind.test`
to `/etc/hosts` before using the browser.

The gateway validates the Keycloak token (audience `stalwart-mail`), maps
`(iss, sub)` to the account's **ready** mail environment, and proxies JMAP. It
rewrites session/API/upload/download URLs to the gateway origin, so private
Stalwart endpoints and per-user inventory never reach the browser. Unknown,
suspended, or not-ready environments fail closed.

Keycloak is the **only** login method: Bulwark runs with `OAUTH_ONLY=true` and
`AUTO_SSO_ENABLED=true`, so opening the webmail immediately starts the OAuth
flow and lands on the Keycloak login page. There is no Bulwark password form;
new users click **Register** on the Keycloak page.

## Quick start

Bulwark runs from the root compose stack. From the repository root:

```sh
just up    # Keycloak, Temporal, control plane, gateway, and Bulwark
```

Open <http://localhost:8081> and sign in through Keycloak. Bulwark uses the one
shared gateway; the gateway routes each user to their own environment.

## Keycloak OAuth

Bulwark is the `bulwark-webmail` Keycloak client. `just keycloak-bootstrap`
creates or updates that client and writes the OAuth, session and admin secrets
to `bulwark/.env` (mode 600). The client includes the `stalwart-mail-audience`
scope, so its access tokens carry the audience the gateway and Stalwart require.

The OAuth callback is locale-prefixed
(`http://localhost:8081/<locale>/auth/callback`), so the development client
allows `http://localhost:8081/*` and `http://127.0.0.1:8081/*`. Production
deployments should register exact callback URIs.

## Notes

- This is a local-development setup. Bulwark is reachable on loopback only.
- Stalwart remains the source of truth; Bulwark keeps no mailbox data.
- `just down` keeps the Bulwark settings volume. Remove `bulwark_data` manually
  for a clean Bulwark state.
