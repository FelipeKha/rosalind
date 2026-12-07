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
| Browser webmail URL | `https://mail.rosalind.test` |
| Browser JMAP URL | `https://jmap.rosalind.test` |
| Bulwark server JMAP URL | `https://jmap.rosalind.test` (via `extra_hosts: jmap.rosalind.test:host-gateway`) |
| OAuth issuer | `https://auth.rosalind.test/realms/rosalind` |

All browser-facing origins live under `*.rosalind.test` behind the Caddy dev
edge. Add this line to `/etc/hosts`:

```text
127.0.0.1 rosalind.test app.rosalind.test auth.rosalind.test mail.rosalind.test jmap.rosalind.test
```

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

Open <https://mail.rosalind.test> and sign in through Keycloak. Bulwark uses the
one shared gateway; the gateway routes each user to their own environment.
The intended signup path is <https://rosalind.test> → <https://app.rosalind.test>
→ Keycloak → `ensure`/`status` → automatic redirect to this webmail URL.

## Keycloak OAuth

Bulwark is the `bulwark-webmail` Keycloak client. `just keycloak-bootstrap`
creates or updates that client and writes the OAuth, session and admin secrets
to `bulwark/.env` (mode 600). The client includes the `stalwart-mail-audience`
scope, so its access tokens carry the audience the gateway and Stalwart require.

The OAuth callback is locale-prefixed
(`https://mail.rosalind.test/<locale>/auth/callback`), so the development client
allows `https://mail.rosalind.test/*`. The legacy `localhost:8081` origins remain
registered for direct local debugging. Production deployments should register
exact callback URIs.

The `bulwark-webmail` client also carries the `email-verified` hardcoded claim
mapper (`email_verified=true`) because Rosalind owns and provisions the
`@rosalind.test` address.

Bulwark runs behind the HTTPS Caddy edge with `COOKIE_SECURE=true`. Its
server-side OIDC calls trust the mkcert root via
`NODE_EXTRA_CA_CERTS=/certs/rootCA.pem`; the same CA is also available at
`~/.rosalind/ca/rootCA.pem` for Stalwart pods.

## Notes

- This is a local-development setup. Bulwark is reachable on loopback only.
- Stalwart remains the source of truth; Bulwark keeps no mailbox data.
- `just down` keeps the Bulwark settings volume. Remove `bulwark_data` manually
  for a clean Bulwark state.
