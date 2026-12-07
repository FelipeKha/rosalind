# ADR-002: Shared SMTP ingress and egress for per-user mail environments

- **Status:** Accepted (implementation in progress)
- **Date:** 2026-12-07
- **Scope:** SMTP ingress, outbound relay, LMTP transport, routing projection

## Context

Each Rosalind user runs an isolated Stalwart instance. Treating the shared
domain as local inside every instance makes cross-user delivery fail with
`550 5.1.1` because the recipient exists only in another tenant. A shared SMTP
edge is required to resolve recipients across environments and to centralise
outbound delivery.

## Decision

1. **Separate ingress and egress Postfix roles.** Ingress owns public TCP/25 and
   an internal listener; egress owns authenticated submission only. They share
   an image but have distinct trust boundaries and queues.
2. **LMTP with mutual TLS.** Each Stalwart environment exposes a private LMTP
   listener on port 24 (`implicitTls`) that requires a client certificate from
   the ingress. A single internal CA issues per-environment server certificates
   and one ingress client certificate.
3. **Routing projection.** Postfix reads `mail_routing.mail_domains` and
   `mail_routing.mailbox_routes` through a least-privilege PostgreSQL role. The
   projection is derived from `control.principals` and `control.mail_environments`;
   routes become `active` only when the environment is `ready`.
4. **Dedicated edge networks.** Stalwart environments join the
   `rosalind-mail-edge` network in addition to their private network. The
   ingress↔egress internal delivery link uses a separate
   `rosalind-mail-edge-internal` network that tenants never join. Ingress and
   egress are never attached to private environment networks.
5. **Authenticated, sender-bound egress.** Each environment gets a unique SASL
   credential. Egress verifies it through Dovecot's SQL passdb and binds the
   authenticated identity to allowed envelope senders.
6. **Internal A→B delivery.** Stalwart routes all outbound mail to the egress
   smart host. For a hosted domain, egress hands the message to the ingress
   internal listener, which validates the recipient and delivers over mTLS LMTP.
   This avoids public MX hairpinning and loopback.

## Consequences

- Stalwart's default `local` outbound route must be overridden by a `smarthost`
  route expression; otherwise cross-user delivery regresses to `550`.
- LMTP must be exempted from the SMTP AUTH requirement with
  `MtaStageAuth.require = local_port != 25 && protocol != 'lmtp'`; otherwise
  final delivery fails with `503 5.5.1 You must authenticate first`.
- Client certificates require implicit TLS, so the LMTP listener uses
  `implicitTls` and Postfix uses `lmtp_tls_wrappermode`.
- The local `admin` account carries no password. Recovery access uses the
  recovery-mode credential, and the permanent admin is managed by the OIDC
  directory. Re-applying a password after the external directory is configured
  is forbidden by Stalwart.
- Postfix and Dovecot share a Unix SASL socket rather than a TCP endpoint, so
  the chrooted/isolated smtpd never depends on Docker DNS for authentication.
  Postfix chroot is disabled in these containers so pgsql routing lookups can
  resolve the control database.
- Certificates and relay credentials become part of environment provisioning and
  must be rotated deliberately. The first implementation issues one-year
  certificates; automated rotation is deferred.
- The routing projection and relay verifier table must be readable by the
  Postfix/Dovecot roles and by nothing else.
- DKIM/SPF/DMARC and Rspamd are deliberately deferred; their signing layer is not
  chosen here.

## References

- `docs/features/smtp_server/rosalind-smtp-infrastructure-implementation-plan.md`
- `docs/adrs/ADR-001-per-user-mail-environment.md`
- Stalwart: listeners, client certificates, outbound routing and strategies.
- Postfix: PostgreSQL maps, `transport_maps`, `relay_recipient_maps`, LMTP TLS.
