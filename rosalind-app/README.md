# rosalind-app

Minimal onboarding app, served at `https://app.rosalind.test`.

It is deliberately separate from `rosalind-web/` (the landing page). The app
reuses the public `rosalind-web` Keycloak client, calls the authenticated
control-plane onboarding API, waits for the mail environment to become `ready`,
and then redirects to Bulwark.

## Keycloak adapter

Keycloak 26 no longer serves the legacy `/js/keycloak.js` adapter. This app
vendors the official `keycloak-js` package instead:

- version: `26.2.5`
- source: <https://www.npmjs.com/package/keycloak-js>
- files: `keycloak.js`, `deprecations.js`
- license: `keycloak.LICENSE.txt` (Apache-2.0)

`app.js` is an ES module and imports the vendored adapter directly:

```js
import Keycloak from "/keycloak.js";
```

The adapter is served locally by Caddy from this directory. Do not point the
app back at `auth.rosalind.test/js/keycloak.js`; Keycloak 26 returns 404 for
that path.

## HTTPS is required

The app must be served as `https://app.rosalind.test`. The Keycloak adapter
uses Web Crypto for state/PKCE, and Web Crypto is unavailable in an insecure
context such as plain-HTTP `app.rosalind.test`.

Use mkcert and the local Caddy HTTPS edge (see the root `README.md` and
`docs/auth.md`). The mkcert root is mounted as `/certs/rootCA.pem` for the
server-side services and copied to `~/.rosalind/ca/rootCA.pem` for Stalwart.

## Auth behavior

- Sign-in is explicit: the app initializes the adapter without silent
  `check-sso`/`login-required` behavior and shows **Sign in** / **Create
  account** buttons.
- Sign-out performs a full Keycloak logout (`keycloak.logout`) and returns to
  the app.
- The app never passes its control-plane token to Bulwark. Bulwark performs its
  own SSO flow and gets a `stalwart-mail` audience token.
