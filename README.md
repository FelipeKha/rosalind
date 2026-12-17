# rosalind

Rosalind is a self-hosted personal-data warehouse. The backend exposes a
client-independent API; the CLI is a client of that API.

## Prerequisites

- [uv](https://docs.astral.sh/uv/)
- [Docker](https://www.docker.com/) (for PostgreSQL, SeaweedFS, and integration tests)
- [just](https://github.com/casey/just) (task runner)

## Start the local stack

```bash
cp .env.example .env    # optional; defaults match the compose file
just up
```

`just up` waits for Keycloak, configures the Keycloak clients and writes the
Bulwark secrets, then starts the rest of the stack:

| Service | Address |
|---|---|
| PostgreSQL (Rosalind) | `localhost:5432` |
| SeaweedFS (Rosalind S3) | `localhost:8333` |
| Keycloak | `https://auth.rosalind.test` (container admin port `auth.rosalind.test:8080`) |
| Landing page | `https://rosalind.test` |
| Rosalind UI (mailbox + connectors) | `https://app.rosalind.test` |
| Mail PostgreSQL | `localhost:5433` |
| Mail SeaweedFS (S3) | `localhost:8334` |
| Temporal | `localhost:7233` (UI `localhost:8233`) |
| JMAP gateway | `https://jmap.rosalind.test` |
| Bulwark webmail | `https://mail.rosalind.test` |
| Retrieval API | `http://127.0.0.1:8002` (internal) |
| TEI embeddings (host Metal) | `http://127.0.0.1:8005` (internal) |
| Remote MCP connector | `https://mcp.rosalind.test` |

Retrieval and MCP run as Docker Compose services. AI providers run outside
Rosalind and connect through the remote MCP endpoint with Keycloak OAuth and a
connector grant; Rosalind does not run an LLM runtime. For local Apple Silicon
development, query embeddings come from a host TEI process with Metal
acceleration (`brew install text-embeddings-inference` via `just tei-install`,
started by `just up rag` or `just tei-up` on `127.0.0.1:8005`); retrieval
reaches it at `host.docker.internal`, and BGE-M3 weights are cached under
`~/.rosalind/tei`. Production should run TEI as a dedicated container or GPU
service. Host-process recipes (`just retrieval-serve`, `just mcp-serve`) remain
available for local code iteration.

All browser-facing origins are `*.rosalind.test` and are served through the
local Caddy dev edge over **HTTPS** on port 443. Web Crypto (required by the
Keycloak adapter for PKCE) is only available in a secure context, so the app
must be HTTPS.

Create and trust a local certificate with mkcert:

```bash
mkcert -install
mkcert rosalind.test '*.rosalind.test'
```

Place `rosalind.test+1.pem` and `rosalind.test+1-key.pem` in
`infra/caddy/certs/`. `just up` copies the mkcert root to
`~/.rosalind/ca/rootCA.pem`; the mail-worker/Stalwart pods and the Node/Python
containers use it to trust `https://auth.rosalind.test`.

Add this line to `/etc/hosts` (requires sudo), then restart your browser:

```text
127.0.0.1 rosalind.test app.rosalind.test auth.rosalind.test mail.rosalind.test jmap.rosalind.test mcp.rosalind.test
```

`just doctor` validates the HTTPS edge, Keycloak issuer, gateway, Bulwark,
onboarding API and vendored Keycloak adapter, and prints the hosts/CA guidance
if something is missing. The Keycloak admin console is available at
`https://auth.rosalind.test`; the container's direct HTTP port
`auth.rosalind.test:8080` remains for the bootstrap tooling.

When you run recipes through `just`, the root `.env` file is loaded into the
environment (see `set dotenv-load` in the `justfile`). This feeds both
`docker compose` and the backend/CLI processes, so values such as
`ROSALIND_DATABASE_URL`, the S3 settings, and the Google OAuth credentials are
picked up automatically. Already-exported shell variables take precedence.

Mail environments are provisioned by the control-plane workflow (Temporal);
there is no local CLI or PoC entrypoint. The worker creates one isolated
Stalwart pod per user via the Docker socket. On startup and on every reconcile
interval it also reattaches the shared JMAP gateway to each **ready**
environment network, so recreating the gateway/Caddy does not leave an existing
mailbox unreachable.

- `https://rosalind.test` is the landing page (`rosalind-web/`).
- `https://app.rosalind.test` is the static Next.js + shadcn/ui app
  (`rosalind-app/`). It reuses the public `rosalind-web` Keycloak client,
  handles mailbox onboarding (`ensure`/`status`), and then shows the workspace:
  mail server status, email ingestion, and AI connectors. External AI clients
  connect through the remote MCP endpoint; the app does not run or configure an
  LLM runtime. The app proxies `/api/retrieval/*` through Caddy and uses
  same-origin `/api/*` for the control-plane API. Sign-in is explicit (no
  silent SSO redirect) and sign-out performs a full Keycloak logout. It must be
  served over HTTPS so the browser exposes Web Crypto for PKCE.
- When the environment is `ready`, the app shows an **Open webmail** link to
  `https://mail.rosalind.test` (Bulwark) using the same Keycloak SSO session.
- Build the static UI with `just ui-install` once, then `just ui-build` or
  `just up` (which builds it automatically before starting Caddy).

New users click **Register** on the Keycloak page and choose a mailbox local
part — the form appends `@rosalind.test` — plus first name, last name, and
password. No external email is required. The onboarding API creates the control
account/principal and starts `ProvisionMailEnvironmentWorkflow`; the app polls
until the reconciler/workflow reports `ready`. See
[`jmap-gateway/`](jmap-gateway/) for the gateway and
[`docs/rosalind-docker-mvp-implementation-plan.md`](docs/rosalind-docker-mvp-implementation-plan.md)
for the architecture. The legacy static mail stack (`email-server/`) has been
retired.

## Connect an MCP client

Rosalind exposes its remote MCP server at `https://mcp.rosalind.test/mcp`
(Streamable HTTP). Authentication uses Keycloak OAuth with Authorization Code +
PKCE and token audience binding. Keycloak runs with the experimental `cimd`
and `resource-indicators` features enabled in `docker-compose.yml`.

External AI clients can use **OAuth Client ID Metadata Documents (CIMD)**:
host a metadata JSON document at an HTTPS URL with a non-root path, then use
that URL as the client ID. Example metadata:

```json
{
  "client_id": "https://client.example/oauth/rosalind-client.json",
  "client_name": "My AI client",
  "redirect_uris": ["http://127.0.0.1:6274/oauth/callback"],
  "grant_types": ["authorization_code", "refresh_token"],
  "response_types": ["code"],
  "token_endpoint_auth_method": "none"
}
```

The CIMD client policy and profile are in `keycloak/rosalind-realm.json` and
reconciled by `keycloak/scripts/bootstrap-dev.sh`. The trusted metadata/domain
allowlist is configurable with `ROSALIND_CIMD_TRUSTED_DOMAINS`; local development
can allow HTTP metadata URLs with `ROSALIND_CIMD_ALLOW_HTTP_SCHEME=true`
(production must keep it `false`). Connector scopes `email:search` and
`email:read` are granted as default realm client scopes. The CIMD profile also
allows the MCP resource indicator
`https://mcp.rosalind.test/`; tokens are bound to the MCP resource audience.

Pre-registered public clients remain supported for MCP Inspector, first-party
integrations, and clients without CIMD:

- `rosalind-mcp` — generic pre-registered MCP client; add its loopback redirect
  URI to the client if your client needs a different callback.
- `rosalind-mcp-inspector` — MCP Inspector, with callback
  `http://127.0.0.1:6274/oauth/callback` and default scopes `email:search` and
  `email:read`.

For MCP Inspector, trust the local Caddy CA in the Node process and connect
using either CIMD or the pre-registered `rosalind-mcp-inspector` client:

```bash
export NODE_EXTRA_CA_CERTS="$HOME/.rosalind/ca/rootCA.pem"
npx @modelcontextprotocol/inspector
```

The first successful MCP call activates a connector grant visible in the app's
**AI connectors** card.

## Run the backend

```bash
just migrate            # apply database migrations (once)
just backend-serve      # starts uvicorn at http://localhost:8000
```

Or bring everything up in one command:

```bash
just dev                # up + install embedding deps + migrate + serve
```

## Local embeddings (BGE-M3)

By default the backend embeds in-process via [FlagEmbedding](https://github.com/FlagOpen/FlagEmbedding)
on Apple's MPS GPU — no separate serving container. This needs the optional
`ml` dependency group (PyTorch + FlagEmbedding):

```bash
just backend-install-ml   # one-time (also done by `just dev`)
uv run --directory backend python -c \
  "import torch; print('MPS:', torch.backends.mps.is_available())"
```

The first embedding run downloads the `BAAI/bge-m3` weights (~2.2 GB) to the
Hugging Face cache. Configuration knobs (all `ROSALIND_`-prefixed):

| Setting | Default | Meaning |
|---------|---------|---------|
| `ROSALIND_EMBEDDER_BACKEND` | `flagembedding` | `flagembedding` (in-process) or `tei` (remote server via `ROSALIND_EMBEDDER_URL`) |
| `ROSALIND_EMBEDDER_DEVICE` | `auto` | `auto` (MPS if available), `mps`, or `cpu` |
| `ROSALIND_EMBEDDER_USE_FP16` | `false` | FP32 baseline; set `true` for FP16 |
| `ROSALIND_EMBEDDER_BATCH_SIZE` | `8` | Inference batch size |
| `ROSALIND_EMBEDDER_MAX_LENGTH` | `512` | Max token length (chunks are capped at 480) |

## Reranking (bge-reranker-v2-m3)

Reranking is opt-in: set `ROSALIND_SEARCH_RERANKER=bge-reranker-v2-m3/v1` to
enable the cross-encoder reorder step. It runs in-process via FlagEmbedding on
MPS by default (the same `ml` group as above), and downloads `BAAI/bge-reranker-v2-m3`
(~1.1 GB) on first use.

| Setting | Default | Meaning |
|---------|---------|---------|
| `ROSALIND_SEARCH_RERANKER` | *(unset)* | Version stamp that enables reranking (e.g. `bge-reranker-v2-m3/v1`) |
| `ROSALIND_SEARCH_RERANKER_BACKEND` | `flagembedding` | `flagembedding` (in-process) or `tei` (remote server via `ROSALIND_SEARCH_RERANKER_URL`) |
| `ROSALIND_SEARCH_RERANKER_MODEL` | `BAAI/bge-reranker-v2-m3` | Model id for the in-process backend |
| `ROSALIND_SEARCH_RERANKER_DEVICE` | `auto` | `auto` (MPS if available), `mps`, or `cpu` |
| `ROSALIND_SEARCH_RERANKER_USE_FP16` | `false` | FP32 baseline; set `true` for FP16 |

## Run the CLI client

In another terminal:

```bash
cd cli
uv sync                 # once, if deps are not installed yet
uv run rosalind --help
uv run rosalind status
uv run rosalind source create google --name google
uv run rosalind import create --source google ~/Downloads/Takeout
uv run rosalind import list
uv run rosalind process run <import-id>
uv run rosalind query people
```

The CLI reads `ROSALIND_API_URL` (default `http://localhost:8000`) and the S3
settings from the environment (see `.env.example`).

## Connect Google

Rosalind can import data from Google using the People API. The backend owns the
OAuth flow; the CLI only drives it.

### 1. Create Google OAuth credentials

1. Open the [Google Cloud Console](https://console.cloud.google.com/apis/credentials).
2. Create an **OAuth client ID** of type **Web application**.
3. Add an authorized redirect URI matching `ROSALIND_GOOGLE_REDIRECT_URI`
   (default `http://localhost:8000/auth/google/callback`).
4. Copy the client ID and secret into your environment (`.env`):

```bash
ROSALIND_GOOGLE_CLIENT_ID=<your-client-id>
ROSALIND_GOOGLE_CLIENT_SECRET=<your-client-secret>
```

### 2. Generate a token-encryption key

OAuth tokens are stored encrypted at rest using a Fernet key:

```bash
uv run --directory backend python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set it as `ROSALIND_TOKEN_ENCRYPTION_KEY`.

### 3. Connect and import

```bash
cd cli
uv run rosalind source connect google        # opens a browser, stores credentials
uv run rosalind import create --source google --type api
uv run rosalind source disconnect google   # revokes access, keeps imported data
```

The Google authorization flow requests offline access so the backend can
refresh the access token without further interaction.





Launch backend:
`just dev`                  # launch backend
`just cli-tool-install`     # install rosalind-cli

Create eval run:
Sign in:
`rosalind auth sign-in`

Create import:
`rosalind import create e2e/fixtures/google/takeout/Mail/rosalind_synthetic_emails.mbox`

Index import:
`rosalind index 80eddc3e-0154-4b5b-913d-9470a18ffff8`

Run search:
`rosalind search "What is the invoice number?"`

Run eval on search:
`rosalind eval run --config eval/email-rag-synthetic/experiments/cap-1.yaml`