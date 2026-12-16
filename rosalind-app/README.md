# rosalind-app

Static Next.js + shadcn/ui workspace served at `https://app.rosalind.test`.

The app is a client-side-only static export (`output: "export"`). It uses the
public `rosalind-web` Keycloak client, handles mailbox onboarding, and then
shows the RAG workspace:

- Mail server runtime status and manual restart (`/api/mail/server/*`)
- LLM connection status (`/api/rag/v1/llm/status`)
- Email ingestion button and progress (`/api/ingestion/*`,
  `/api/retrieval/v1/ingestion/status`)
- RAG Q&A with citations (`/api/rag/v1/answer`)

All requests use the logged-in Keycloak bearer token. The app never sends an
account or environment id; the backend resolves the account from the token.

## Development

```bash
just ui-install     # npm ci
just ui-dev         # Next.js dev server at http://localhost:3000
just ui-build       # static export to rosalind-app/out
just ui-check       # lint + typecheck + build
```

`just up` builds the static export and serves `rosalind-app/out` through
Caddy. Keycloak redirect URIs for `localhost:3000` and
`https://app.rosalind.test` are already configured for the `rosalind-web`
client.
