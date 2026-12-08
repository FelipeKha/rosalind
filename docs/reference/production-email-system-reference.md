# How a Modern Production Email System Works

**Reference architecture and operational guide**  
**Scope:** a vendor-neutral, Internet-facing email hosting service. This document describes the system, not a particular product or deployment.  
**Last reviewed:** 8 December 2026

## 1. Executive summary

A production email service is a distributed store-and-forward system. It has three main planes:

1. **Mail transfer:** accept messages from the Internet, authenticate and filter them, queue them durably, and relay them to recipient domains.
2. **Mailbox access:** let users read, search, organise, and submit messages through IMAP, JMAP, webmail, or legacy POP3.
3. **Identity and operations:** manage users, domains, aliases, policy, keys, abuse controls, monitoring, backups, and service health.

The central design rule is to separate public protocol endpoints from internal stateful services. SMTP gateways, access gateways, and web front ends can scale horizontally. Mail queues and mailbox data must be durable, replicated, recoverable, and isolated from the public network.

Email is not inherently end-to-end encrypted. TLS protects individual network hops; encryption at rest protects stored media; OpenPGP or S/MIME can protect message content end-to-end when both parties use compatible tools and manage keys correctly.

## 2. Protocols and standards

### 2.1 Core protocols

| Protocol / standard | Purpose | Where it is used | Production guidance |
|---|---|---|---|
| **SMTP** (RFC 5321) | Transfers messages between mail servers. | Internet MTA-to-MTA delivery, normally TCP 25. | Required for Internet email. Accept mail only for hosted domains; never operate an open relay. Use STARTTLS opportunistically and add MTA-STS and/or DANE where appropriate. |
| **SMTP Submission** (RFC 6409) | Separates authenticated client sending from server-to-server relay. | Mail clients to the provider, normally TCP 587 (STARTTLS) or 465 (implicit TLS). | Required for users who send mail through the service. Require authentication and TLS; apply per-user and per-domain limits. Prefer implicit TLS on 465 for new client configuration. |
| **SMTP AUTH / SASL** (RFC 4954 and SASL standards) | Authenticates clients to the submission service. | On submission endpoints, not normally on public MX port 25. | Prefer OAuth 2.0 with a supported SASL mechanism. Password-based SASL mechanisms must be used only inside TLS. Never expose an unauthenticated relay. |
| **IMAP4rev2** (RFC 9051) | Reads and manages server-side mailboxes, folders, flags, and message state; supports synchronisation. | Mail clients to mailbox access servers, usually TCP 993. | Standard choice for broad client compatibility. It does not submit outgoing mail; clients use SMTP Submission for that. |
| **JMAP** (RFC 8620 and RFC 8621) | JSON-based synchronisation and access API for mail, with efficient batching, state changes, and push-oriented synchronisation. | Usually over HTTPS, TCP 443. | Strong modern API option for web and mobile clients. JMAP for Mail includes mail submission operations. It can coexist with IMAP. |
| **POP3** (RFC 1939) | Simple mailbox retrieval, traditionally download-oriented. | Legacy clients, usually TCP 995 with implicit TLS. | Optional compatibility feature. Less capable than IMAP for multi-device use. Disable unless customer demand justifies operating it. |
| **LMTP** (RFC 2033) | Hands a message from an MTA/queue manager to a local delivery or mailbox service. Provides per-recipient delivery results. | Internal MTA-to-mail-store handoff; often a private TCP connection or Unix socket. | Useful between separate MTA and mailbox tiers. It is not an Internet relay protocol and must not use TCP 25. Keep it on a trusted private network. |
| **HTTP / HTTPS** | Carries webmail, account-management APIs, JMAP, ACME challenges, and the MTA-STS policy file. | Browser and API traffic, normally TCP 443. | Required for webmail and JMAP. Apply standard web security controls, session protection, rate limits, and WAF rules where appropriate. |
| **LDAP / LDAPS** (RFC 4511) | Queries a directory containing users, groups, aliases, and other identity attributes. | Internal identity and address lookup; TCP 389 with StartTLS or TCP 636 with TLS. | Optional. LDAP is a directory protocol, not a mail transport protocol. Do not expose it publicly. An OIDC identity provider and an application database may be sufficient instead. |
| **DNS** | Resolves MX, A/AAAA, PTR, TXT, and policy records used for routing and sender authentication. | All mail components and public DNS resolvers. | Critical dependency. Use reliable authoritative DNS, redundant resolvers, sensible TTLs, DNSSEC where appropriate, and monitored change control. |
| **MIME** (RFC 2045 family) | Defines message bodies, attachments, content types, and transfer encodings. | Message creation, scanning, storage, and rendering. | Required for real-world email. Treat MIME parsing and attachment handling as untrusted-input processing. |
| **Sieve** (RFC 5228) / **ManageSieve** (RFC 5804) | Server-side mailbox rules, such as filing, forwarding, vacation replies, and rejection. | Mailbox delivery tier; ManageSieve commonly uses TCP 4190. | Useful for user rules. Restrict dangerous actions, validate scripts, and apply limits to redirects and automatic replies. |

### 2.2 Supporting identity and security mechanisms

| Mechanism | Role | Notes |
|---|---|---|
| **OAuth 2.0 / OpenID Connect (OIDC)** | Modern delegated authentication and user identity. | Use short-lived access tokens, scoped permissions, refresh-token rotation, revocation, and MFA at the identity provider. OIDC is an identity layer; OAuth 2.0 is an authorisation framework. |
| **SPF** (RFC 7208) | Publishes which sending hosts are authorised for a domain's SMTP envelope sender / HELO identities. | DNS TXT record. SPF alone does not authenticate the visible `From:` header. |
| **DKIM** (RFC 6376) | Adds a cryptographic signature to selected message headers and body content. | The signing domain publishes public keys in DNS. Protect private signing keys and rotate selectors. |
| **DMARC** (RFC 9989) | Connects SPF and DKIM results to the visible author domain using identifier alignment; publishes handling policy and requests reports. | Deploy with reporting first, then move toward quarantine/reject after all legitimate senders are inventoried. RFC 9989 superseded RFC 7489 in May 2026. |
| **ARC** (RFC 8617) | Preserves authentication results across intermediaries such as mailing lists and forwarders. | Can help receivers assess forwarded mail; it is not a replacement for SPF, DKIM, or DMARC. |
| **MTA-STS** (RFC 8461) | Lets a receiving domain publish a policy requiring supporting senders to use authenticated TLS to its MX hosts. | Requires a DNS TXT policy pointer and a policy file served over HTTPS. Roll out in testing mode before enforcement. |
| **TLS-RPT** (RFC 8460) | Collects reports about SMTP TLS delivery failures. | Complements MTA-STS and DANE. Monitor reports rather than treating publication as a set-and-forget task. |
| **DANE for SMTP** (RFC 7672) | Uses DNSSEC-protected TLSA records to authenticate SMTP TLS endpoints. | Strong option where DNSSEC is operated correctly. A DNSSEC failure can affect delivery, so operational competence is essential. |
| **DNSSEC** | Authenticates DNS data and enables trustworthy DANE records. | Protect signing keys and monitor delegation, DS, DNSKEY, and signature expiry. |
| **SMTPUTF8** (RFC 6531) | Enables internationalised email addresses and UTF-8 header transport. | Support only when the complete delivery path and downstream relays advertise the capability. |

### 2.3 Typical ports

Ports below are the usual TCP/UDP assignments. Firewall policy should be based on the actual topology, not simply opened because a service supports a port.

| Port | Protocol | Exposure | Guidance |
|---:|---|---|---|
| TCP 25 | SMTP server-to-server | Public inbound and outbound | Public MX ingress and outbound MTA delivery. No user authentication or open relay. |
| TCP 465 | SMTP Submission over implicit TLS | Public client endpoint | Recommended for new client submission configurations. Authentication required. |
| TCP 587 | SMTP Submission with STARTTLS | Public client endpoint | Widely supported. Require STARTTLS before authentication or message submission. |
| TCP 993 | IMAPS | Public client endpoint | Recommended IMAP endpoint using implicit TLS. |
| TCP 143 | IMAP with STARTTLS | Optional public endpoint | Legacy compatibility. Prefer 993; never permit credentials on an unencrypted connection. |
| TCP 995 | POP3S | Optional public endpoint | Enable only when POP3 compatibility is required. |
| TCP 110 | POP3 | Optional legacy endpoint | Prefer to disable. If retained, require TLS before authentication. |
| TCP 443 | HTTPS | Public web/API endpoint | Webmail, JMAP, account portal, and MTA-STS policy download. |
| TCP 80 | HTTP | Limited public endpoint | Usually redirect to HTTPS or serve ACME HTTP-01 challenges; do not serve authenticated mail content. |
| TCP 24 | Private mail system / implementation-specific LMTP | Private network only | IANA registers port 24 for a private mail system; it is not a universal LMTP port assignment. LMTP must not use TCP 25. Prefer a Unix socket on one host or a documented private port; expose TCP 24 only inside a trusted network if explicitly configured. |
| TCP 389 / 636 | LDAP / LDAPS | Private network only | Directory access. Use StartTLS or LDAPS; do not expose publicly. |
| TCP 4190 | ManageSieve | Optional client endpoint | Server-side rule management; require TLS and authentication. |
| UDP/TCP 53 | DNS | Controlled network paths | Queries to trusted resolvers; authoritative DNS should normally be hosted separately or in a protected DNS tier. |
| UDP 123 | NTP | Controlled network paths | Time synchronisation. Correct time is important for TLS, DKIM, logs, and incident investigation. |
| TCP 22 | SSH | Management path only | Restrict through VPN/ZTNA and a bastion or managed access plane. Never allow unrestricted public SSH. |

## 3. Logical architecture

### 3.1 High-level component diagram

```mermaid
flowchart LR
    Internet[Internet mail servers]
    Clients[Mail clients and browsers]
    DNS[Authoritative DNS<br/>MX / SPF / DKIM / DMARC / MTA-STS / TLS-RPT]

    subgraph Edge[Public edge]
        SMTPIn[SMTP ingress gateways<br/>MTA :25]
        Submit[Submission gateways<br/>MSA :465 / :587]
        Web[Webmail / JMAP gateways<br/>HTTPS :443]
        MailAccess[IMAP / POP gateways<br/>IMAPS :993 / POP3S :995]
        WAF[WAF / DDoS protection / rate limits]
    end

    subgraph MailCore[Private mail processing]
        Filter[Rspamd policy and spam filtering]
        AV[Malware and attachment scanning]
        Queue[Durable MTA queues]
        Router[Recipient and domain router]
        Sign[DKIM signing and outbound policy]
        Outbound[Outbound MTA pool]
        LMTP[LMTP delivery interface]
        Sieve[Sieve rules and mailbox policy]
    end

    subgraph Data[Private data plane]
        Mailbox[Mailbox service<br/>IMAP / JMAP back end]
        Meta[(Mailbox metadata database)]
        Blob[(Message and attachment storage)]
        Redis[(Filter state / cache / rate limits)]
    end

    subgraph Identity[Identity and control plane]
        IdP[Identity provider<br/>OIDC / OAuth2 / MFA]
        Directory[Directory / account database<br/>LDAP optional]
        Admin[Admin and provisioning API]
        Secrets[Secrets and key management]
    end

    Telemetry[Metrics / logs / traces / alerts]
    Backup[Encrypted, immutable backups]

    Internet -->|MX lookup and SMTP :25| SMTPIn
    DNS --- SMTPIn
    DNS --- Outbound
    Clients --> WAF --> Web
    Clients --> MailAccess
    Clients -->|SMTP Submission| Submit
    Web --> IdP
    MailAccess --> IdP
    Submit --> IdP
    SMTPIn --> Filter
    Filter <--> Redis
    Filter --> AV --> Queue
    Queue --> Router
    Router -->|Local recipients| LMTP --> Sieve --> Mailbox
    Mailbox <--> Meta
    Mailbox <--> Blob
    Mailbox -->|Read / search / sync| Web
    Mailbox -->|Read / synchronise| MailAccess
    Submit -->|Authenticated message| Sign --> Queue
    Queue --> Outbound -->|SMTP :25| Internet
    Directory --> IdP
    Admin --> Directory
    Admin --> Secrets
    Secrets --> Sign
    Mailbox --> Backup
    Meta --> Backup
    Queue --> Telemetry
    Filter --> Telemetry
    Mailbox --> Telemetry
    Outbound --> Telemetry
```

### 3.2 Component responsibilities

| Component | Responsibility | Important design points |
|---|---|---|
| **Authoritative DNS** | Publishes MX routing and domain authentication/security policies. | Must be independently available. DNS is on the critical path for inbound and outbound delivery. |
| **SMTP ingress MTA** | Accepts Internet mail for hosted domains. | Validates recipient domains and recipients during SMTP; applies connection limits; does not relay unauthorised mail. |
| **Message Submission Agent (MSA)** | Accepts mail from authenticated users and applications. | Separate listener and policy from public MX. Applies account quotas, sending limits, and abuse detection. |
| **Rspamd** | Scores spam, phishing, spoofing, and message reputation; can run SPF/DKIM/DMARC checks and policy actions. | Integrates with an MTA; it is not itself the mail store. Keep its controller and internal interfaces private. Redis is commonly used for shared state, Bayes, fuzzy hashes, and rate-limit data. |
| **Malware scanner** | Inspects attachments and, where appropriate, URLs or extracted archives. | Run with resource limits and isolation. Scanning is not a guarantee that a message is safe. |
| **Durable MTA queue** | Stores accepted but not yet delivered messages and retries transient failures. | Persist the message before returning final SMTP acceptance. Queue state must survive process and host failure. |
| **Recipient router** | Resolves local recipients, aliases, forwarding, quotas, and remote destinations. | Reject invalid recipients during the SMTP transaction to avoid backscatter. |
| **LMTP / delivery agent** | Transfers accepted local mail to the mailbox tier. | Use a private, authenticated/trusted channel. Preserve per-recipient delivery outcomes. |
| **Mailbox service** | Exposes user mailboxes through IMAP and/or JMAP and enforces mailbox permissions. | Stateless access nodes should be separated from mailbox state and storage. |
| **Mailbox metadata database** | Stores mailbox/folder definitions, flags, UIDs, quotas, indexes, and state. | Requires strong backup and recovery. Replication alone is not a backup. |
| **Message/blob storage** | Stores full message bodies and attachments. | Must be durable, encrypted, integrity-checked, and consistent with metadata. Could be filesystem, object storage, or a mail-native storage engine. |
| **Identity provider / directory** | Authenticates users and administrators; resolves account status and policy. | Centralise identity where practical, but keep mailbox authorisation checks close to the data. |
| **Admin and provisioning API** | Creates domains, mailboxes, aliases, quotas, policies, and service configuration. | Not Internet-public. Require strong admin MFA, audit logs, and least privilege. |
| **Outbound MTA** | Delivers queued messages to recipient MX servers. | Use controlled egress IPs, valid reverse DNS, DKIM signing, per-account rate limits, retries, and bounce processing. |

### 3.3 Inbound mail flow

```mermaid
sequenceDiagram
    participant S as Sender MTA
    participant D as Public DNS
    participant I as Ingress MTA
    participant F as Rspamd / AV
    participant Q as Durable queue
    participant R as Recipient router
    participant L as LMTP / delivery
    participant M as Mailbox store

    S->>D: Query recipient MX
    D-->>S: MX hostnames and addresses
    S->>I: SMTP connection on TCP 25
    I->>S: EHLO / STARTTLS where supported
    S->>I: MAIL FROM / RCPT TO / DATA
    I->>R: Validate domain and recipient
    R-->>I: Valid / invalid recipient result
    I->>F: SPF, DKIM, DMARC, reputation, spam and malware checks
    F-->>I: Pass / reject / defer / quarantine decision
    I->>Q: Persist accepted message
    Q-->>S: 250 accepted only after durable acceptance
    Q->>L: Deliver local recipient via LMTP
    L->>M: Store message and update mailbox metadata
    M-->>L: Delivery result
```

**Important behaviour:**

- A `250` response after `DATA` means the receiving system has accepted responsibility for the message. Do not issue it before the message is safely committed to durable queue storage.
- Return a permanent `5xx` error for a known-invalid recipient or a policy rejection. Return a temporary `4xx` error for recoverable conditions so the sender retries.
- Avoid accepting mail for arbitrary recipients and generating later non-delivery reports. This creates backscatter and abuse problems.
- SPF, DKIM, and DMARC are inputs to a receiving policy, not a complete spam verdict. A DMARC pass does not prove that a message is benign.

### 3.4 Outbound mail flow

```mermaid
sequenceDiagram
    participant C as User client
    participant A as Submission gateway
    participant I as Identity provider
    participant P as Outbound policy / scanner
    participant K as DKIM signer
    participant Q as Durable queue
    participant O as Outbound MTA
    participant D as Recipient DNS
    participant R as Recipient MX

    C->>A: SMTP Submission over TLS (465 or 587)
    A->>I: Validate credentials / token and account status
    I-->>A: Authenticated identity and scopes
    C->>A: Submit message
    A->>P: Check limits, abuse policy, and content
    P->>K: Apply signing policy
    K->>Q: Persist signed message
    Q-->>A: Accepted for delivery
    Q->>O: Dequeue for delivery
    O->>D: Resolve recipient MX
    D-->>O: MX hostnames and addresses
    O->>R: SMTP delivery, negotiate TLS where possible
    R-->>O: Delivery or temporary/permanent failure
    O->>Q: Retry deferred message or complete delivery
```

**Important behaviour:**

- Do not let an authenticated account send unlimited mail. Apply per-user, per-domain, per-IP, and global limits.
- Sign outbound messages with DKIM using a domain aligned with the visible `From:` domain where possible.
- Process bounces and delivery status notifications. Distinguish invalid recipients, policy blocks, greylisting, throttling, and temporary outages.
- Use controlled, reputation-monitored outbound IP pools. A compromised mailbox can damage the reputation of the entire service.

## 4. Production deployment architecture

The diagram below is a reference deployment across two availability zones in one region, with a separate disaster-recovery location. It is an example topology, not a requirement to use a specific cloud or orchestration platform.

### 4.1 Deployment diagram

```mermaid
flowchart TB
    Internet((Internet))
    PublicDNS[External authoritative DNS<br/>MX / SPF / DKIM / DMARC / MTA-STS / TLS-RPT]
    Users[Mail clients and browsers]
    RemoteMTA[Remote sending and receiving MTAs]

    Internet --- PublicDNS
    Users --> Internet
    RemoteMTA --> Internet

    subgraph Region[Primary region]
        subgraph Edge[Public edge / DMZ]
            DDoS[DDoS protection and network firewall]
            SmtpLB[L4 SMTP load balancer / public MX addresses]
            HttpsLB[HTTPS load balancer / WAF]
            ImapLB[IMAP / POP TCP load balancer]
        end

        subgraph AZ1[Availability Zone A]
            In1[SMTP ingress MTA A]
            Sub1[Submission MSA A]
            Out1[Outbound MTA A]
            Acc1[IMAP / JMAP access A]
            Spam1[Rspamd / AV workers A]
            Mail1[Mailbox shard workers A]
        end

        subgraph AZ2[Availability Zone B]
            In2[SMTP ingress MTA B]
            Sub2[Submission MSA B]
            Out2[Outbound MTA B]
            Acc2[IMAP / JMAP access B]
            Spam2[Rspamd / AV workers B]
            Mail2[Mailbox shard workers B]
        end

        subgraph PrivateData[Private data services]
            DB[(HA metadata database)]
            Obj[(Replicated message storage)]
            Redis[(Rspamd state / cache)]
            IdP[Identity provider / directory]
            Queue[(Durable queue storage)]
        end

        subgraph Management[Restricted management plane]
            Control[Provisioning and control API]
            Secrets[Secrets manager / KMS / HSM]
            Observability[Metrics / logs / traces / alerting]
            Bastion[VPN / ZTNA / privileged access]
        end
    end

    subgraph DR[Secondary region / DR site]
        Backup[(Immutable encrypted backups)]
        DRStore[(Replicated or restorable mailbox data)]
        DRMX[Standby MX / recovery ingress]
    end

    PublicDNS --> SmtpLB
    PublicDNS --> HttpsLB
    PublicDNS --> ImapLB
    RemoteMTA --> DDoS
    Users --> DDoS
    DDoS --> SmtpLB
    DDoS --> HttpsLB
    DDoS --> ImapLB

    SmtpLB --> In1
    SmtpLB --> In2
    HttpsLB --> Acc1
    HttpsLB --> Acc2
    ImapLB --> Acc1
    ImapLB --> Acc2

    In1 --> Spam1
    In2 --> Spam2
    Spam1 --> Queue
    Spam2 --> Queue
    Sub1 --> Queue
    Sub2 --> Queue
    Queue --> Out1
    Queue --> Out2
    Out1 --> Internet
    Out2 --> Internet

    Acc1 --> Mail1
    Acc2 --> Mail2
    Mail1 --> DB
    Mail2 --> DB
    Mail1 --> Obj
    Mail2 --> Obj
    In1 --> Redis
    In2 --> Redis
    Spam1 --> Redis
    Spam2 --> Redis
    Acc1 --> IdP
    Acc2 --> IdP
    Sub1 --> IdP
    Sub2 --> IdP

    Control --> IdP
    Control --> Secrets
    Secrets --> In1
    Secrets --> In2
    Secrets --> Out1
    Secrets --> Out2
    Bastion --> Control
    In1 --> Observability
    Out1 --> Observability
    Mail1 --> Observability
    DB --> Observability

    DB --> Backup
    Obj --> Backup
    Queue --> Backup
    Backup --> DRStore
    DRMX -. recovery routing .-> Internet
```

### 4.2 Deployment principles

- **Multiple failure domains:** at least two availability zones for public gateways and critical stateful services. A single region still has a regional failure risk; define a separate DR strategy.
- **Stateless front ends:** SMTP, submission, IMAP, JMAP, and web front ends should be horizontally scalable where the product architecture allows it.
- **Durable queues:** queue storage must not be ephemeral container storage. A node restart or replacement must not silently lose accepted mail.
- **Mailbox sharding:** partition mailboxes by tenant or user. Replicate metadata and message data with a clearly defined consistency and failover model.
- **Single-writer or consensus:** choose explicit ownership and failover rules for mailbox shards and metadata. Avoid improvised multi-master writes that can create split-brain mailbox state.
- **Separate data and control planes:** user message traffic should not require broad access to provisioning or administrative APIs.
- **Private dependencies:** databases, Redis, LMTP, LDAP, malware scanners, internal APIs, and management endpoints stay on private networks.
- **Dedicated outbound egress:** use stable public source IPs with controlled reputation, forward-confirmed reverse DNS, and provider-approved outbound TCP 25.
- **Independent DNS:** authoritative DNS should not depend solely on the email cluster it is routing to.
- **Backups outside the failure domain:** encrypt backups, make them immutable or write-protected, and test restores regularly.

## 5. Networking and message routing

### 5.1 DNS records and Internet reachability

For each mail domain, manage these records deliberately:

| Record | Example purpose | Operational notes |
|---|---|---|
| `MX` | Routes inbound email to one or more MX hostnames. | Publish redundant targets with priorities. Every target must resolve to reachable IPv4/IPv6 addresses if published. |
| `A` / `AAAA` | Resolves an MX hostname to its public address. | Do not publish an IPv6 record unless the service is genuinely reachable and monitored over IPv6. |
| `PTR` | Reverse DNS for an outbound sending IP. | Coordinate with the IP provider. Use a meaningful hostname and ensure forward/reverse consistency. |
| `TXT` SPF | Lists authorised outbound sending systems. | Maintain one SPF policy per domain; keep DNS lookup count within SPF limits; remove obsolete senders. |
| `TXT` DKIM selector | Publishes public key for a DKIM signing selector. | Support multiple selectors during key rotation. Keep private keys out of source code and images. |
| `TXT` DMARC | Publishes reporting addresses, alignment modes, and policy. | Start with `p=none` while identifying all legitimate senders; progress policy deliberately. |
| `TXT` MTA-STS | Announces the HTTPS location and identifier of the MTA-STS policy. | Keep the policy file reachable over HTTPS and update its ID when changing policy. |
| `TXT` TLS-RPT | Defines where SMTP TLS reports should be sent. | Monitor and action the reports. |
| `TLSA` | Binds an SMTP service to TLS certificate/key material through DANE. | Requires DNSSEC and careful certificate/key rollover planning. |

### 5.2 Network zones and allowed flows

A sensible segmentation model is:

| Zone | Inbound allowed | Outbound allowed | Must not be reachable from |
|---|---|---|---|
| Public SMTP edge | Internet TCP 25 to MX endpoints. | Trusted DNS, internal filtering/queue services, and controlled SMTP egress where combined. | Public database, Redis, LMTP, admin APIs, or mailbox storage. |
| Client access edge | TCP 443, 993, optional 465/587, optional 995/4190. | Identity provider, mailbox service, DNS, telemetry. | Public management plane or storage back ends. |
| Mail processing | Only from SMTP/MSA gateways and trusted internal components. | DNS, reputation feeds, AV/signature updates, queues, mailbox delivery. | Direct Internet client access. |
| Mailbox/data plane | Only from mailbox services, LMTP delivery, backup, and explicitly authorised admin operations. | Replication, backup, telemetry, identity lookups as needed. | Internet and general-purpose application workloads. |
| Identity/control plane | Only from approved application and admin networks. | Directory/database, secrets, telemetry, outbound identity integrations. | Public user and SMTP ingress networks. |
| Management plane | VPN/ZTNA or privileged access path only. | Monitoring, orchestration, package repositories, backup systems. | Public Internet except explicitly controlled update and notification paths. |

**Key routing rules:**

- TCP 25 is for server-to-server SMTP. Do not use it as the user submission endpoint.
- Submission ports 465/587 require authenticated users and must never provide unauthenticated relaying.
- IMAP/POP access is user-facing and should use implicit TLS endpoints by default.
- LMTP is a trusted internal handoff; use a Unix socket or private network and restrict clients.
- Do not expose the Rspamd controller, Redis, database, internal queues, directory, or mailbox storage directly to the Internet.
- Apply egress filtering. Mail nodes should not be able to connect to arbitrary internal networks or cloud metadata endpoints.
- Ensure the infrastructure provider permits outbound TCP 25. Some cloud providers block or restrict it by default.
- Keep firewall policy, DNS changes, certificates, and IP ownership documented and version-controlled.

### 5.3 Network load balancing and SMTP identity

- SMTP is a long-lived TCP protocol. Use an L4 load balancer or a carefully designed SMTP-aware proxy; do not assume an HTTP reverse proxy can handle SMTP.
- Preserve the original client IP where possible, because IP reputation, rate limits, SPF evaluation, and abuse detection depend on it. If a proxy is used, pass source identity through a trusted mechanism and prevent spoofing of that metadata.
- Publish several MX hosts or independent targets so a single host or zone outage does not stop inbound delivery.
- Outbound MTAs should use stable egress addresses. Set PTR records for those addresses and make the matching hostname resolve forward to the same address.
- Do not use an outbound NAT gateway with a changing or shared source IP unless the IP reputation and reverse DNS are controlled.

## 6. Sender authentication, spam filtering, and deliverability

### 6.1 SPF, DKIM, and DMARC

These controls solve different problems and must be configured together.

| Control | What it verifies | What it does not prove |
|---|---|---|
| SPF | Whether the sending IP is authorised by the domain used in the SMTP envelope sender (and optionally HELO identity). | It does not directly authenticate the visible `From:` header. It can fail after forwarding. |
| DKIM | Whether signed parts of the message remain intact and were signed by a domain controlling the signing key. | It does not prove that the sender or content is trustworthy; compromised authorised accounts can send validly signed spam. |
| DMARC | Whether at least one SPF or DKIM identity passes and aligns with the visible author domain; publishes the domain owner's requested policy and reporting preferences. | It does not detect all phishing, malware, or malicious content. |

**Recommended rollout:**

1. Inventory all legitimate sending systems: human mail, applications, ticketing tools, billing systems, marketing platforms, and third-party providers.
2. Publish SPF for the exact envelope-sender domains used. Avoid multiple SPF records and unnecessary DNS lookups.
3. Sign all outbound mail with DKIM. Use per-domain or appropriately isolated signing keys, selectors, key rotation, and restricted signing access.
4. Publish DMARC with `p=none` and aggregate reporting. Inspect reports until legitimate sources and alignment failures are understood.
5. Fix or remove unauthorised senders. Then move to `p=quarantine` and eventually `p=reject` where operationally safe.
6. Keep DMARC reports protected: they can reveal sending infrastructure, volume, and domain usage.

RFC 9989 is the current DMARC base specification as of this document date. It supersedes RFC 7489. Aggregate and failure reporting are specified separately in RFC 9990 and RFC 9991.

### 6.2 Rspamd and content filtering

Rspamd is a widely used, modular policy engine for spam and message analysis. It commonly integrates with an MTA through a milter or proxy interface.

Typical checks include:

- SPF, DKIM, and DMARC authentication results.
- Sender, IP, domain, and URL reputation.
- Heuristics, Bayesian classification, fuzzy hashing, and rate limits.
- Phishing indicators, suspicious HTML, and dangerous attachment types.
- Malware scanning through an AV engine or external scanning service.
- Tenant- and user-specific allow/deny lists, with controlled precedence.

**Production recommendations:**

- Keep Rspamd internal interfaces private. Do not expose the controller or Redis to public networks.
- Use multiple workers and isolate expensive scanning from SMTP connection handling.
- Define explicit score bands and actions: accept, add headers, deliver to junk, quarantine, defer, or reject.
- Prefer rejection during the SMTP transaction when the decision is reliable and the sender can receive a meaningful error. Use quarantine for uncertain high-risk decisions.
- Avoid rejecting solely on one weak signal. False positives can cause serious delivery loss.
- Separate inbound anti-abuse policy from outbound account-compromise detection.
- Track false-positive and false-negative rates. Provide a process to review user-reported spam and legitimate mail.
- Set CPU, memory, archive-depth, decompression, and processing-time limits to resist denial-of-service payloads.

Rspamd is one component, not a complete security boundary. Combine it with connection controls, authentication, malware handling, account protection, and abuse operations.

### 6.3 Deliverability and sender reputation

Deliverability is an ongoing operational function, not a one-time DNS setup.

- Use stable outbound IPs with valid PTR and forward DNS.
- Keep EHLO hostnames, PTR, A/AAAA, and certificate identity consistent and defensible.
- Warm up new IPs and domains gradually. Avoid sudden large-volume sending.
- Separate transactional and bulk/marketing streams where possible, including distinct subdomains and IP pools.
- Process hard bounces and complaints promptly. Suppress invalid and opted-out recipients.
- Publish SPF, DKIM, and DMARC for every sending domain/subdomain in use.
- Monitor provider feedback loops where available, reputation dashboards, DMARC reports, blocklists, and SMTP response codes.
- Provide abuse contacts and respond quickly to spam, phishing, malware, and compromised-account reports.
- Implement unsubscribe handling for applicable bulk mail, including the relevant one-click mechanism where required by receiving-provider policies and standards.

## 7. High availability, durability, and disaster recovery

### 7.1 Availability design

| Layer | HA approach | Failure behaviour to design for |
|---|---|---|
| DNS | Independent authoritative DNS with multiple nameservers and provider-level resilience. | A DNS provider or zone configuration failure must not make all MX targets disappear. |
| SMTP ingress | Multiple instances across zones and multiple MX targets. | A failed node or zone should cause senders to retry another MX; accepted messages must remain durable. |
| Submission / access | Multiple stateless front ends behind TCP/HTTP load balancers. | Connections may drop during failover; clients must reconnect and resynchronise safely. |
| Filtering | Multiple workers with bounded queues and health checks. | If filtering is unavailable, choose an explicit fail-open or fail-closed policy per risk. Do not let resource exhaustion silently bypass all controls. |
| MTA queues | Durable per-node spool or replicated queue design with documented recovery. | Acknowledged mail must not be lost when a process, node, disk, or zone fails. |
| Mailbox metadata | HA database or mail-native replication with tested failover. | Prevent split-brain writes and UID/state corruption. |
| Message storage | Replicated storage across failure domains, integrity checks, and backups. | A storage outage must not create metadata/blob inconsistency or silently destroy messages. |
| Identity | Redundant identity service and controlled cached authorisation behaviour. | Define what mail access/submission can do during identity-provider outage. Avoid indefinite stale privileges. |
| Outbound delivery | Multiple outbound MTAs and queue persistence. | Retry temporary remote failures without losing messages or overwhelming recipient domains. |

### 7.2 Durability and recovery

- Define **RPO** and **RTO** for mailbox data, metadata, queues, identity, and configuration separately.
- Treat replication and backup as different controls. Replication can replicate accidental deletion, ransomware, and corruption.
- Back up mailbox metadata and message content with a coordinated recovery plan.
- Use immutable or logically isolated backups with separate credentials and access policies.
- Test single-mailbox restore, full-shard restore, full-region recovery, and queue recovery.
- Document data consistency requirements when restoring metadata and message blobs from different points in time.
- Monitor replication lag, disk latency, capacity, inode usage, object-store errors, and queue growth.
- Define how secondary MX hosts behave. A backup MX should be a controlled store-and-forward service, not an unfiltered spam sink.
- Test failover and failback. A failover procedure that has never been exercised is not a reliable recovery capability.

### 7.3 Operational runbooks

Every runbook should contain: symptoms, severity, dashboards, diagnostic commands, mitigation, recovery steps, escalation owner, customer communication, and post-incident actions.

Minimum runbooks:

- Inbound SMTP unavailable or all MX hosts degraded.
- Outbound queue growth, delivery deferrals, or recipient-provider throttling.
- Mailbox service unavailable, metadata database failover, or storage degradation.
- Rspamd / AV outage, overload, or false-positive spike.
- DKIM signing failure, SPF/DMARC misconfiguration, or broken DNSSEC/DANE/MTA-STS policy.
- Expired or misissued TLS certificate.
- Compromised user account, bulk spam, or stolen administrator credentials.
- IP reputation damage, blocklisting, and abuse complaints.
- Lost, corrupted, or ransomware-affected mailbox data.
- Backup restoration and regional disaster recovery.
- Data breach triage and regulatory notification assessment.

## 8. Encryption and user privacy

### 8.1 Distinguish the three encryption layers

| Layer | Protects | Does not protect |
|---|---|---|
| **TLS in transit** | A network connection between two endpoints. | Does not protect the message after termination at either endpoint. SMTP TLS is commonly hop-by-hop and may be opportunistic. |
| **Encryption at rest** | Disks, database files, object storage, snapshots, and backups if keys remain protected. | Does not prevent an authorised application or administrator with plaintext access from reading messages. |
| **End-to-end encryption (E2EE)** | Message content from sender's client to recipient's client, when keys are correctly managed. | Usually does not hide all routing metadata, and limits server-side search, spam inspection, indexing, and recovery. |

### 8.2 Transport encryption

- Require TLS for all client access and message submission. Follow RFC 8314: use modern TLS (TLS 1.2 minimum; TLS 1.3 preferred) and prefer implicit TLS on client-facing services.
- Disable obsolete protocol versions, weak ciphers, and cleartext authentication.
- Use automated certificate issuance and renewal, alerting on expiry, and documented key rotation.
- For server-to-server SMTP, use opportunistic TLS as a baseline. Add MTA-STS and TLS-RPT; consider DANE where DNSSEC can be operated reliably.
- Be explicit with users: ordinary SMTP TLS does not guarantee that every hop is encrypted, nor does it provide end-to-end confidentiality.

### 8.3 Encryption at rest and key management

- Encrypt database volumes, message/object storage, snapshots, replicas, backups, and exported archives.
- Use envelope encryption with a managed KMS or HSM where appropriate. Keep key-encryption keys separate from encrypted data.
- Restrict key use by service identity and purpose. Log key access and alert on anomalous use.
- Rotate keys and certificates with overlap periods and tested rollback procedures.
- Consider per-tenant data-encryption keys to reduce blast radius and simplify tenant offboarding.
- Do not bake secrets or private DKIM keys into container images, source control, or ordinary environment files.
- Make backup decryption keys recoverable under a separate, controlled disaster-recovery process.

### 8.4 End-to-end encryption options

Common interoperable approaches include:

- **OpenPGP:** public/private key encryption and signatures, often managed by users or their mail clients.
- **S/MIME:** certificate-based message encryption and signatures, often used in enterprise environments.

E2EE requires a complete product design: key discovery, trust verification, rotation, revocation, device changes, recovery, lost-key handling, recipient compatibility, and protected message composition. Server-side password reset cannot restore an E2EE private key that the service never possessed.

E2EE also creates trade-offs:

- The server cannot inspect encrypted content for spam or malware in the normal way.
- Server-side full-text search, previews, indexing, and content-based rules may be unavailable or limited.
- Subject lines, sender/recipient metadata, timestamps, routing information, and message size may remain visible, depending on the format and client implementation.
- Key backup or escrow improves recoverability but weakens the claim that only users can decrypt messages.

Do not describe storage encryption or TLS as E2EE. State precisely which data is encrypted, where decryption happens, and who can access the keys.

## 9. Security requirements and best practices

### 9.1 Identity and account protection

- Require MFA for administrators; use phishing-resistant authentication such as passkeys or hardware security keys where feasible.
- Support OAuth 2.0 / OIDC for modern user authentication and scoped application access.
- Use short-lived tokens, refresh-token rotation, device/session revocation, and least-privilege scopes.
- Hash passwords using a modern password-hashing scheme such as Argon2id, with unique salts and appropriate parameters.
- Rate-limit login attempts and password resets; detect credential stuffing and impossible or anomalous login patterns.
- Disable dormant accounts, revoke sessions when credentials change, and provide clear recovery procedures.
- Keep administrative identities separate from normal mail identities.

### 9.2 Tenant and service isolation

- Enforce tenant boundaries in every API, mailbox lookup, search, storage access, and background job.
- Use service identities and least-privilege network policies between components.
- Prevent tenant-controlled data from becoming executable configuration or unsafe filter code.
- Restrict cross-tenant access for support staff; require approval, reason codes, and audit trails for exceptional access.
- Apply per-tenant resource quotas and rate limits to prevent noisy-neighbour and denial-of-service effects.

### 9.3 Message and attachment handling

- Treat all message headers, MIME structures, HTML, URLs, filenames, archives, and attachments as untrusted input.
- Patch parsers and sanitise HTML before rendering. Do not allow arbitrary active content in webmail.
- Block or proxy remote images by default to reduce tracking and prevent automatic external requests.
- Scan attachments in isolated workers with size, recursion, decompression, CPU, and time limits.
- Do not execute attachments on mail servers. Use sandboxing or detonation environments only when justified and isolated.
- Prevent SSRF through URL previewing, link scanning, remote image loading, and attachment-processing services.
- Preserve original message bytes when required for forensic integrity, while maintaining a separate safe rendering path.

### 9.4 MTA and abuse controls

- Reject invalid recipients during the SMTP transaction where possible; disable unnecessary VRFY/EXPN behaviour.
- Never operate an open relay. Test relay restrictions from unauthenticated external networks.
- Rate-limit connections, messages, recipients, concurrent sessions, message size, and per-account sending volume.
- Detect outbound spam and compromised accounts; support immediate account suspension and token revocation.
- Separate public MX, authenticated submission, and outbound delivery policies.
- Keep MTA software, mail parsers, Rspamd, AV engines, operating systems, and container images patched.
- Use signed images, an SBOM, dependency scanning, vulnerability management, and controlled deployment rollouts.

### 9.5 Platform and operations security

- Keep databases, storage APIs, Redis, LMTP, LDAP, admin APIs, and observability back ends private.
- Use network egress controls and block access to cloud instance metadata from workloads that do not need it.
- Store secrets in a secrets manager; rotate them and audit access.
- Centralise security logs, protect them against tampering, restrict access, and set documented retention periods.
- Avoid logging message bodies, passwords, bearer tokens, authentication codes, or attachment content.
- Use time synchronisation, vulnerability scanning, secure configuration baselines, and regular penetration testing.
- Maintain a tested incident response process, including evidence preservation and customer notification.

## 10. Privacy, regulatory, and governance considerations

This section is an engineering checklist, not legal advice. Applicability depends on the service model, customer, processing purposes, countries involved, and legal role of the provider.

### 10.1 GDPR (EU/EEA)

An email service processes highly personal information: message contents, attachments, sender/recipient relationships, timestamps, IP addresses, account identifiers, and usage metadata.

Key obligations to address:

- **Roles:** determine when the provider is a controller and when it is a processor. The role may differ between hosted mailbox content, account administration, billing, security, and service analytics.
- **Lawfulness and transparency:** document the legal basis, purposes, privacy notices, and any separate optional processing.
- **Data minimisation and retention:** collect only what is needed and define retention per data category. GDPR does not create one universal retention period for every email and log.
- **Processor contracts:** where acting as a processor, have an Article 28 agreement covering instructions, confidentiality, security, subprocessors, assistance, deletion/return, and audits.
- **Security:** apply risk-based technical and organisational controls under Article 32, including encryption where appropriate, confidentiality, integrity, availability, resilience, restore capability, and regular testing.
- **Breach response:** the controller must notify the supervisory authority within 72 hours of awareness where the breach is likely to result in a risk to individuals. A processor must notify the controller without undue delay. High-risk breaches may also require communication to affected individuals.
- **DPIA / AIPD:** carry out an impact assessment when processing is likely to result in high risk to individuals. A large-scale email service, sensitive customer base, extensive monitoring, or novel analytics may warrant careful assessment.
- **International transfers:** assess data location, remote administrative access, subprocessors, transfer mechanisms, and any required transfer impact assessment.
- **Data subject rights:** implement workable processes for access, export, correction, erasure, restriction, and objection where applicable. Explain limits where retention or legal obligations apply.
- **Accountability:** maintain processing records, vendor reviews, access audits, retention schedules, and evidence that controls are tested.

### 10.2 France: confidentiality of correspondence

French Postal and Electronic Communications Code (**CPCE**) Article L32-3 requires operators and relevant online communication services that allow users to exchange correspondence, as well as their staff, to respect the secrecy of correspondence. The provision explicitly covers message content, correspondent identities, subject/title, and attachments.

The current text also distinguishes permitted automated analysis for display, sorting, routing, and detection of unsolicited content or malware from analysis for advertising, statistics, or service improvement. The latter is prohibited unless the user's express consent is obtained, specific to each processing purpose, and renewed at a frequency no greater than one year.

Design implications:

- Keep mail processing purposes explicit and documented.
- Separate necessary security/routing/spam analysis from optional analytics or product-improvement processing.
- Do not repurpose message content for advertising or general analytics by default.
- Limit staff access to message contents, log exceptional access, train personnel on correspondence secrecy, and make customer-facing disclosures accurate.

### 10.3 NIS2 and French cybersecurity regulation

NIS2 applicability is entity- and service-dependent. Assess whether the provider falls into a covered category (for example, certain cloud, data-centre, managed-service, DNS, or electronic-communications activities), applicable size thresholds, and any national designation. Do not assume that every hosted email product is automatically in scope, or automatically out of scope.

As of **8 December 2026**, the French bill on resilience of critical infrastructure and cybersecurity was at the Joint Committee (Commission mixte paritaire) stage in the National Assembly's published legislative tracker, following an Assembly vote on 17 November 2026. ANSSI has published the ReCyF framework as a working document to help future in-scope entities prepare. Recheck the final enacted law, decrees, ANSSI guidance, and the provider's classification before making a compliance determination.

Even where NIS2 is not legally applicable, its risk-management themes are useful: incident handling, business continuity, supply-chain security, vulnerability management, access control, cryptography, and management accountability.

### 10.4 Other governance items

- **Lawful requests:** establish a documented process to validate legal demands, disclose only what is legally required, preserve evidence, and notify customers where legally permitted.
- **Retention obligations:** assess national rules that may apply to the provider's legal classification. Do not invent a blanket content-retention period; distinguish mailbox data, traffic/security logs, billing records, backups, and legal holds.
- **Subprocessors:** maintain an inventory of cloud, DNS, anti-spam, AV, support, analytics, backup, and identity vendors. Assess their access and locations.
- **Data deletion:** define what deletion means for active storage, replicas, queues, indexes, logs, backups, and legal holds. Communicate backup expiry windows honestly.
- **Security certifications:** ISO 27001, SOC 2, or other assurance frameworks may help establish customer trust, but they do not replace legal compliance or sound engineering.
- **Accessibility and interoperability:** support common clients, standards-based migration/export, domain verification, and clear service status communication.

## 11. Observability, SLOs, and operational control

### 11.1 Metrics to monitor

| Area | Useful signals |
|---|---|
| SMTP ingress | Connection rate, accepted/rejected/deferred messages, reject reason, SMTP latency, concurrency, per-IP throttling. |
| Queue health | Queue depth, oldest message age, retry count, deferred recipients, disk capacity, queue write latency. |
| Filtering | Rspamd latency, score distribution, spam/ham rates, AV errors, false-positive reports, filter worker saturation. |
| Outbound delivery | Delivery latency, remote 4xx/5xx rates, bounce rate, complaint rate, IP/domain reputation, per-destination throttling. |
| Mailbox access | IMAP/JMAP request latency, error rates, concurrent sessions, reconnect rate, sync duration, search latency. |
| Storage | Capacity, inode use, IOPS, latency, object errors, corruption checks, database connections, replication lag. |
| Identity | Login success/failure, MFA completion, token issuance/revocation, suspicious login patterns, admin actions. |
| DNS / TLS | MX resolution, SPF/DKIM/DMARC record validity, TLS handshake failures, certificate expiry, MTA-STS/TLS-RPT/DANE errors. |
| Resilience | Backup completion, restore-test results, failover-test results, RPO/RTO, queue replay and replication recovery. |

### 11.2 SLOs and service status

Define service-level objectives for at least:

- Inbound acceptance availability.
- Outbound submission availability.
- Mailbox access availability.
- Message durability after an SMTP `250` acceptance.
- Delivery latency for messages to reachable recipient systems (excluding recipient-side delays).
- Recovery time for a mailbox shard and a full-region outage.

Publish a service status page. Distinguish service acceptance from end-to-end delivery: a provider can accept mail successfully while a remote recipient delays or rejects it later.

## 12. Additional product and architecture considerations

These are frequently missed when the focus is only on SMTP and mailbox storage.

- **Address lifecycle:** domain verification, mailbox creation/deletion, aliases, catch-all policy, forwarding, groups, shared mailboxes, quotas, and account suspension.
- **Forwarding and mailing lists:** forwarding can break SPF; mailing lists may modify messages and break DKIM. ARC and controlled message rewriting can help receivers interpret legitimate intermediaries, but behaviour must be tested.
- **Internationalisation:** support IDNs and SMTPUTF8 only across a tested end-to-end path. Ensure mailbox naming and address normalisation are consistent.
- **Migration:** support import/export, IMAP migration, large mailbox handling, UID/state preservation where possible, and customer verification after cutover.
- **Search and indexing:** decide which indexes are derived data, how they are secured, when they are deleted, and how they are rebuilt after a restore.
- **Quotas and abuse economics:** enforce mailbox, attachment, message-size, queue, API, and sending limits. Prevent one tenant from consuming shared capacity.
- **Outbound policy:** separate transactional mail from marketing/bulk mail; define consent and unsubscribe controls for bulk mail.
- **User notifications:** password reset, new-device login, quota warnings, delivery/bounce notices, security alerts, and account suspension notices must not leak mailbox content.
- **Support access:** provide audited, time-limited, least-privilege access; avoid routine support access to message contents.
- **Client compatibility:** test Apple Mail, Outlook, Thunderbird, major mobile clients, and standards-based JMAP clients as relevant.
- **Mail format integrity:** preserve original message headers and body where possible; record transformations performed by filters, gateways, or list processors.
- **Exit and portability:** give customers a viable way to export mailboxes and domain configuration when terminating the service.

## 13. Production readiness checklist

### Internet and domain readiness

- [ ] Redundant MX targets and correct A/AAAA records.
- [ ] Stable sending IPs with forward-confirmed reverse DNS.
- [ ] SPF, DKIM, and DMARC configured and monitored for every sending domain.
- [ ] MTA-STS and TLS-RPT deployed; DANE considered where DNSSEC operations are mature.
- [ ] Provider allows required inbound/outbound TCP 25 traffic.
- [ ] Open-relay tests and recipient validation tests pass.

### Architecture and data

- [ ] Public gateways separated from private data and management planes.
- [ ] SMTP queues are durable before acknowledgement.
- [ ] Mailbox metadata and message content have a consistent replication and backup model.
- [ ] Multi-zone failover is tested; regional DR is documented.
- [ ] RPO/RTO are approved and demonstrated through restore tests.
- [ ] Tenant isolation, quotas, and storage lifecycle policies are enforced.

### Security and privacy

- [ ] TLS required for user access and submission; obsolete protocols disabled.
- [ ] MFA enforced for administrators; least privilege used for services and staff.
- [ ] Rspamd, AV, parsers, and attachment processing are isolated and resource-limited.
- [ ] Secrets and DKIM private keys are managed outside source code and images.
- [ ] Logs avoid message content and credentials, and have controlled retention.
- [ ] GDPR roles, contracts, retention, rights handling, breach process, and DPIA need are assessed.
- [ ] French correspondence secrecy and any NIS2/national obligations are assessed where applicable.

### Operations

- [ ] Dashboards, alerts, on-call ownership, and a public status page exist.
- [ ] Runbooks cover queue incidents, spam outbreaks, account compromise, DNS/certificate errors, storage failures, and recovery.
- [ ] Abuse handling, bounce management, IP reputation monitoring, and customer support processes exist.
- [ ] Dependency updates, vulnerability management, security testing, and incident exercises are scheduled.

## 14. Glossary

| Term | Definition |
|---|---|
| **A / AAAA** | DNS records mapping a hostname to an IPv4 or IPv6 address. |
| **ACL** | Access Control List; rules defining which identities may access a resource. |
| **ACME** | Automatic Certificate Management Environment; protocol commonly used to automate TLS certificate issuance and renewal. |
| **ACME HTTP-01** | ACME certificate-validation method that proves domain control using an HTTP resource on port 80. |
| **AIPD / DPIA** | Analyse d'impact relative à la protection des données / Data Protection Impact Assessment; assessment required for processing likely to create high risk to individuals. |
| **API** | Application Programming Interface; a defined way for software components to communicate. |
| **ARC** | Authenticated Received Chain; carries authentication results across mail intermediaries. |
| **AV** | Antivirus or antimalware scanning engine. |
| **AZ** | Availability Zone; an isolated infrastructure failure domain within a cloud region. |
| **Backscatter** | Unwanted bounce messages sent to an innocent address because a system accepted forged mail and rejected it later. |
| **Bayesian filtering** | Statistical spam classification based on learned characteristics of spam and legitimate messages. |
| **Blob** | Binary Large Object; in this context, stored message bodies or attachments. |
| **Bounce / DSN** | A delivery failure notification; DSN means Delivery Status Notification. |
| **CNIL** | Commission nationale de l'informatique et des libertés; France's data protection authority. |
| **CPCE** | Code des postes et des communications électroniques; French Postal and Electronic Communications Code. |
| **DANE** | DNS-based Authentication of Named Entities; uses DNSSEC-backed TLSA records to authenticate service certificates or keys. |
| **DDoS** | Distributed Denial of Service; an attack that overwhelms a service using traffic from multiple sources. |
| **DKIM** | DomainKeys Identified Mail; cryptographic message signing tied to a DNS-published domain key. |
| **DMARC** | Domain-based Message Authentication, Reporting, and Conformance; policy and reporting framework using aligned SPF and/or DKIM results. |
| **DMARC alignment** | Requirement that the domain authenticated by SPF or DKIM matches, or belongs to the same organisational domain as, the visible author domain. |
| **DPA** | Data Processing Agreement; contract governing a processor's handling of personal data for a controller. |
| **DNS** | Domain Name System; maps names to service and address records. |
| **DNSKEY / DS** | DNSSEC records used in the chain of trust between DNS zones and their signing keys. |
| **DNSSEC** | DNS Security Extensions; cryptographically authenticates DNS records. |
| **DR** | Disaster Recovery; restoring service after a major failure. |
| **E2EE** | End-to-End Encryption; content is encrypted at the sender endpoint and decrypted at the recipient endpoint. |
| **EHLO** | SMTP command by which a client introduces itself and advertises SMTP extensions. |
| **FCrDNS** | Forward-confirmed reverse DNS; a consistency check between an IP address, its PTR hostname, and its forward address record. |
| **FQDN** | Fully Qualified Domain Name; complete DNS name for a host or service. |
| **GDPR** | General Data Protection Regulation; EU regulation governing personal-data processing. |
| **HA** | High Availability; architecture and operations intended to minimise service downtime. |
| **HSM** | Hardware Security Module; protected hardware for cryptographic key operations. |
| **HTTP / HTTPS** | Hypertext Transfer Protocol / HTTP protected by TLS. |
| **IETF** | Internet Engineering Task Force; standards organisation responsible for the RFC process. |
| **IAM** | Identity and Access Management; systems and policies for identities, authentication, and permissions. |
| **IdP** | Identity Provider; service responsible for authenticating identities and issuing identity assertions or tokens. |
| **IDN** | Internationalised Domain Name; a domain name that includes non-ASCII characters. |
| **IMAP** | Internet Message Access Protocol; synchronises and manipulates server-side mailboxes. |
| **IP** | Internet Protocol; network addressing and packet routing. |
| **IPv4 / IPv6** | Internet Protocol address versions 4 and 6. |
| **JMAP** | JSON Meta Application Protocol; JSON-based synchronisation and access protocol, with a specific data model for mail. |
| **KMS** | Key Management Service; manages cryptographic keys and key-encryption operations. |
| **L4** | Layer 4 of the network stack; transport-layer load balancing, commonly based on TCP or UDP. |
| **LDAP / LDAPS** | Lightweight Directory Access Protocol / LDAP protected by TLS; used to access directory services. |
| **LDA / MDA** | Local Mail Delivery Agent / Mail Delivery Agent; component that places a message into a recipient's mailbox. |
| **LMTP** | Local Mail Transfer Protocol; internal message handoff protocol used between an MTA and local delivery service. |
| **MFA** | Multi-Factor Authentication; login requiring more than one independent authentication factor. |
| **MIME** | Multipurpose Internet Mail Extensions; format for message content, attachments, and content types. |
| **MTA** | Mail Transfer Agent; transfers and queues mail between systems. |
| **MTA-STS** | SMTP MTA Strict Transport Security; publishes a policy requiring authenticated TLS for inbound SMTP delivery. |
| **MUA** | Mail User Agent; the user's mail client, such as a desktop or mobile app. |
| **MSA** | Message Submission Agent; accepts mail from authenticated users for onward delivery. |
| **MX** | Mail Exchanger DNS record; identifies servers responsible for receiving mail for a domain. |
| **NAT** | Network Address Translation; translates network addresses, often used for controlled outbound access. |
| **NIS2** | EU Network and Information Security Directive 2; cybersecurity risk-management and incident-reporting framework for covered entities. |
| **NTP** | Network Time Protocol; synchronises system clocks. |
| **OAuth 2.0** | Authorisation framework that enables scoped access using tokens. |
| **OIDC** | OpenID Connect; identity layer built on OAuth 2.0. |
| **OpenPGP** | Standard for encrypting and signing messages and files using public-key cryptography. |
| **POP3** | Post Office Protocol version 3; basic mail retrieval protocol. |
| **PTR** | DNS pointer record; used for reverse DNS lookup from an IP address to a hostname. |
| **Queue** | Durable holding area for accepted messages awaiting delivery or retry. |
| **Redis** | In-memory data store commonly used for caching, shared filter state, rate limits, and spam-filter data. |
| **RFC** | Request for Comments; a numbered technical publication, many of which define Internet standards. |
| **RPO** | Recovery Point Objective; maximum acceptable data loss measured in time. |
| **RTO** | Recovery Time Objective; target time to restore a service after an outage. |
| **Rspamd** | Modular email filtering and policy engine used for spam, reputation, and authentication checks. |
| **S/MIME** | Secure / Multipurpose Internet Mail Extensions; certificate-based email signing and encryption. |
| **SASL** | Simple Authentication and Security Layer; framework for adding authentication mechanisms to protocols. |
| **SBOM** | Software Bill of Materials; inventory of software components and dependencies. |
| **Sieve** | Language for server-side mail filtering and mailbox rules. |
| **SLO** | Service-Level Objective; a measurable target for service reliability or performance. |
| **SMTP** | Simple Mail Transfer Protocol; transfers email between mail servers. |
| **SMTP AUTH** | SMTP extension used by authenticated submission clients. |
| **SMTPUTF8** | SMTP extension supporting internationalised email addresses and UTF-8 message headers. |
| **SPF** | Sender Policy Framework; DNS-based authorisation of sending hosts for a domain. |
| **SPOF** | Single Point of Failure; a component whose failure can stop a service. |
| **SSH** | Secure Shell; encrypted protocol for remote administration. |
| **SSRF** | Server-Side Request Forgery; a vulnerability that causes a server to make unintended network requests. |
| **STARTTLS** | Protocol command that upgrades an existing plaintext connection to TLS. |
| **TCP / UDP** | Transmission Control Protocol / User Datagram Protocol; common transport protocols used by Internet services. |
| **TLS** | Transport Layer Security; cryptographic protocol securing network connections. |
| **TLS-RPT** | SMTP TLS Reporting; mechanism for reporting SMTP transport-security failures. |
| **TLSA** | DNS record type used by DANE to publish certificate or key association data. |
| **TXT record** | DNS record type carrying text data, used by SPF, DKIM, DMARC, MTA-STS, and TLS-RPT. |
| **UID** | Unique Identifier; stable message identifier used by IMAP mailbox synchronisation. |
| **VPN** | Virtual Private Network; encrypted network path used to reach private systems. |
| **WAF** | Web Application Firewall; filters and monitors HTTP requests. |
| **ZTNA** | Zero Trust Network Access; identity- and policy-controlled access to private services. |
| **Zero trust** | Security model that does not treat network location alone as proof of trust; access is continuously authenticated and authorised. |
| **Sharding** | Partitioning data across multiple storage or service nodes. |
| **Split brain** | Failure condition where two nodes both believe they are the authoritative writer for the same data. |
| **Sender reputation** | Reputation assigned to sending IPs and domains based on volume, complaints, spam, and delivery behaviour. |

## 15. Primary references

Standards and regulatory references below are the primary sources for the protocol and compliance statements in this document. RFCs are maintained by the IETF and published by the RFC Editor.

### IETF / RFC Editor

- [RFC 5321 — Simple Mail Transfer Protocol](https://www.rfc-editor.org/rfc/rfc5321.html)
- [RFC 6409 — Message Submission for Mail](https://www.rfc-editor.org/rfc/rfc6409.html)
- [RFC 4954 — SMTP Service Extension for Authentication](https://www.rfc-editor.org/rfc/rfc4954.html)
- [RFC 8314 — Cleartext Considered Obsolete: TLS for Email Submission and Access](https://www.rfc-editor.org/rfc/rfc8314.html)
- [RFC 9051 — IMAP4rev2](https://www.rfc-editor.org/rfc/rfc9051.html)
- [RFC 8620 — JMAP](https://www.rfc-editor.org/rfc/rfc8620.html)
- [RFC 8621 — JMAP for Mail](https://www.rfc-editor.org/rfc/rfc8621.html)
- [RFC 1939 — Post Office Protocol v3 (POP3)](https://www.rfc-editor.org/rfc/rfc1939.html)
- [RFC 2033 — Local Mail Transfer Protocol (LMTP)](https://www.rfc-editor.org/rfc/rfc2033.html)
- [RFC 4511 — Lightweight Directory Access Protocol (LDAP)](https://www.rfc-editor.org/rfc/rfc4511.html)
- [RFC 2045 — MIME Part One: Format of Internet Message Bodies](https://www.rfc-editor.org/rfc/rfc2045.html)
- [RFC 5228 — Sieve: An Email Filtering Language](https://www.rfc-editor.org/rfc/rfc5228.html)
- [RFC 5804 — ManageSieve Protocol](https://www.rfc-editor.org/rfc/rfc5804.html)
- [RFC 7208 — Sender Policy Framework (SPF)](https://www.rfc-editor.org/rfc/rfc7208.html)
- [RFC 6376 — DomainKeys Identified Mail (DKIM) Signatures](https://www.rfc-editor.org/rfc/rfc6376.html)
- [RFC 9989 — Domain-Based Message Authentication, Reporting, and Conformance (DMARC), May 2026](https://www.rfc-editor.org/rfc/rfc9989.html)
- [RFC 9990 — DMARC Aggregate Reporting](https://www.rfc-editor.org/rfc/rfc9990.html)
- [RFC 9991 — DMARC Failure Reporting](https://www.rfc-editor.org/rfc/rfc9991.html)
- [RFC 8617 — Authenticated Received Chain (ARC)](https://www.rfc-editor.org/rfc/rfc8617.html)
- [RFC 8461 — SMTP MTA Strict Transport Security (MTA-STS)](https://www.rfc-editor.org/rfc/rfc8461.html)
- [RFC 8460 — SMTP TLS Reporting (TLS-RPT)](https://www.rfc-editor.org/rfc/rfc8460.html)
- [RFC 7672 — DANE for SMTP](https://www.rfc-editor.org/rfc/rfc7672.html)
- [RFC 4033 — DNS Security Introduction and Requirements](https://www.rfc-editor.org/rfc/rfc4033.html)
- [RFC 6531 — SMTP Extension for Internationalized Email Addresses](https://www.rfc-editor.org/rfc/rfc6531.html)
- [IANA — Service Name and Transport Protocol Port Number Registry](https://www.iana.org/assignments/service-names-port-numbers)

### EU and France

- [Regulation (EU) 2016/679 — General Data Protection Regulation (GDPR)](https://eur-lex.europa.eu/eli/reg/2016/679/oj)
- [CNIL — GDPR controller and processor obligations, including Articles 28–35](https://www.cnil.fr/fr/reglement-europeen-protection-donnees/chapitre4)
- [CNIL — Personal data breach notification rules](https://www.cnil.fr/fr/violations-de-donnees-personnelles-les-regles-suivre)
- [CNIL — Data Protection Impact Assessment (AIPD)](https://www.cnil.fr/fr/definition/analyse-dimpact-aipd)
- [Legifrance — CPCE Article L32-3 (current text)](https://www.legifrance.gouv.fr/codes/article_lc/LEGIARTI000006465728)
- [ANSSI — NIS2 directive and French preparation guidance](https://cyber.gouv.fr/reglementation/cybersecurite-systemes-dinformation/directives-nis-nis2-et-dispositif-saiv/directive-nis-2/)
- [Assemblée nationale — French resilience and cybersecurity bill legislative tracker](https://questions.assemblee-nationale.fr/dyn/17/dossiers/DLR5L17N50731)
- [CNIL — Security of personal data guide](https://www.cnil.fr/fr/la-securite-des-donnees-personnelles)
