# Email Server Architecture — Version 2

**Environment:** MacBook Pro M2 · macOS · Docker Compose  
**Status:** Agreed baseline architecture  
**Deployment decision:** One Stalwart instance per user, with a dedicated PostgreSQL database and dedicated S3 bucket for each user.

## 1. Architectural decision

Each user receives an independent email environment. The environment contains:

- One Stalwart server process/container.
- One dedicated PostgreSQL database used by that Stalwart instance.
- One dedicated S3 bucket for that user's raw email messages and attachments.
- An independent Stalwart configuration and credentials.

The Stalwart process is the storage-isolation boundary because Stalwart's data-store and blob-store backends are configured for the server process, not selected dynamically for each mailbox. A single Stalwart instance will therefore not route different users to different PostgreSQL databases or S3 buckets.

This does **not** require one physical machine or virtual machine per user. In a multi-user deployment, multiple Stalwart containers may run on shared compute infrastructure. A PostgreSQL server may host multiple independent per-user databases, and a shared SeaweedFS cluster may provide separate per-user buckets. Each Stalwart instance is configured to access only its assigned database and bucket.

The initial local implementation remains a single-user Docker Compose deployment. It is one instance of the per-user environment model, not a different architecture.

## 2. Local single-user architecture

The first implementation runs one complete email environment locally.

```mermaid
flowchart TB
    subgraph MAC["MacBook Pro M2 · macOS"]
        subgraph DOCKER["Docker Compose network"]
            subgraph PRESENTATION["Presentation layer"]
                USER["Web browser"]
                RC["Roundcube<br/>Webmail · PHP"]
                USER -->|"HTTP · localhost"| RC
            end

            subgraph EMAIL["Per-user email environment"]
                ST["Stalwart instance<br/>SMTP · IMAP"]
                RC -->|"IMAP"| ST
                RC -->|"SMTP submission"| ST
            end

            subgraph DATABASE["Database layer"]
                PG[("PostgreSQL server")]
                STDB[("Dedicated Stalwart database<br/>User's mailbox metadata and state")]
                RCDB[("Roundcube database<br/>Preferences · Contacts · Sessions")]
                PG --- STDB
                PG --- RCDB
                ST -->|"Structured data"| STDB
                RC -->|"Application data"| RCDB
            end

            subgraph STORAGE["Object storage layer"]
                S3["SeaweedFS S3 Gateway"]
                FILER["SeaweedFS Filer"]
                MASTER["SeaweedFS Master"]
                VOLUME["SeaweedFS Volume Server"]
                ST -->|"S3 API · User's bucket"| S3
                S3 --> FILER
                FILER --> VOLUME
                FILER <-->|"Volume allocation"| MASTER
                MASTER -.->|"Manages"| VOLUME
            end
        end

        subgraph PERSISTENCE["Persistent Docker volumes"]
            P1[("PostgreSQL data")]
            P2[("SeaweedFS data")]
            P3[("Stalwart configuration and secrets")]
            P4[("Roundcube configuration")]
        end

        PG --- P1
        VOLUME --- P2
        ST --- P3
        RC --- P4
    end

    EXTERNAL["External mail servers"]
    ST -.->|"SMTP · Future external delivery"| EXTERNAL
    EXTERNAL -.->|"SMTP · Future inbound delivery"| ST
```

## 3. Component responsibilities

| Component | Responsibility |
|---|---|
| Roundcube | Browser-based email interface. It accesses mail through IMAP/SMTP and is not the authoritative mailbox store. |
| Stalwart | Email server, IMAP, SMTP and mailbox management. Each user has a separate Stalwart process/container. |
| PostgreSQL | Structured persistence. Each Stalwart instance has its own PostgreSQL database. Roundcube application data is stored separately from Stalwart data. |
| SeaweedFS | S3-compatible object storage for raw MIME messages and attachments. Each user has a dedicated bucket. |
| Docker Compose | Runs the local single-user environment and its internal network. |

## 4. Per-user storage organisation

The logical storage allocation for each user is:

| Storage resource | Contents | Isolation boundary |
|---|---|---|
| PostgreSQL database, e.g. `stalwart_<user>` | Stalwart accounts, mailbox metadata, message state and other structured data | Dedicated database and credentials per user |
| S3 bucket, e.g. `stalwart-mail-<user>` | Original email messages and attachments | Dedicated bucket and credentials per user |
| Stalwart configuration | Data-store and blob-store configuration, server settings and secrets | Dedicated configuration per Stalwart instance |
| Roundcube database, e.g. `roundcube_<user>` | Preferences, contacts and sessions | Separate from the Stalwart database; per-user in the isolated deployment model |

A shared PostgreSQL server may host multiple per-user databases. A shared SeaweedFS cluster may host multiple per-user buckets. Sharing the underlying infrastructure does not mean sharing a database or bucket.

Each Stalwart instance must be configured with credentials scoped to its own database and bucket. It must not be given credentials that allow it to access another user's storage. Where stronger infrastructure isolation is required, the database server or object-storage deployment can also be dedicated to that user.

The database and bucket are separate persistence systems. Backups and restores must account for both, as well as the Stalwart configuration required to reconnect them.

## 5. Multi-user deployment model

The production deployment model repeats the per-user environment. Multiple environments can run on shared compute hosts; a separate VM or physical server per user is not required.

```mermaid
flowchart TB
    CP["Rosalind control plane / environment registry"]
    CP --> REG["User-to-environment mapping"]

    subgraph COMPUTE["Shared compute infrastructure"]
        ST_A["Stalwart container A"]
        ST_B["Stalwart container B"]
        ST_C["Stalwart container C"]
    end

    subgraph PG["PostgreSQL infrastructure"]
        DB_A[("Database A")]
        DB_B[("Database B")]
        DB_C[("Database C")]
    end

    subgraph OBJECTS["S3-compatible object storage"]
        S3_A[("Bucket A")]
        S3_B[("Bucket B")]
        S3_C[("Bucket C")]
    end

    REG -.-> ST_A
    REG -.-> ST_B
    REG -.-> ST_C
    ST_A --> DB_A
    ST_B --> DB_B
    ST_C --> DB_C
    ST_A --> S3_A
    ST_B --> S3_B
    ST_C --> S3_C
```

The environment registry and provisioning/orchestration layer are future multi-user capabilities. They are not required for the initial local single-user implementation. The registry will eventually map a user or email identity to the endpoint and configuration of that user's Stalwart environment.

The routing design must account for each mail protocol:

- IMAP and JMAP client connections must reach the user's Stalwart instance.
- SMTP submission must authenticate against and reach the correct instance.
- Inbound SMTP must route recipient addresses to the correct environment.
- DNS, MX records, TLS certificates and public network endpoints must be designed for the selected domain and routing model.

External email reception and delivery remain out of scope for the initial local implementation. Multi-user protocol routing must be designed before operating the service for multiple users on the public internet.

## 6. Deployment boundaries — initial implementation

For the first implementation:

- Everything runs locally in Docker Compose.
- The deployment represents one user and runs one Stalwart instance.
- Roundcube is accessible through `http://localhost`.
- Stalwart exposes IMAP and SMTP internally to Roundcube.
- Stalwart uses its dedicated PostgreSQL database.
- Stalwart stores raw messages and attachments in the user's dedicated SeaweedFS bucket.
- PostgreSQL and SeaweedFS are not exposed publicly.
- External email delivery and reception are postponed until the local environment has been tested.
- The configuration should make the per-user database and bucket explicit, rather than relying on a shared default storage allocation.

## 7. Provisioning and lifecycle requirements

When multi-user provisioning is introduced, creating a user email environment must provision and configure, at minimum:

1. A unique Stalwart deployment and configuration.
2. A dedicated PostgreSQL database and database credentials.
3. A dedicated S3 bucket and bucket-scoped credentials.
4. The Stalwart data-store and blob-store configuration pointing to those resources.
5. A Roundcube data-isolation strategy and the required application configuration.
6. An environment-registry entry connecting the user to the deployment.

The lifecycle must also cover upgrades, health checks, credential rotation, backup and restore, suspension, migration and deletion. Deleting a user's email environment must address the Stalwart deployment, database, bucket, configuration, backups and any Roundcube application data according to the product's retention policy.

The deployment manager may place multiple Stalwart containers on the same compute host. Resource limits and capacity must be established through benchmarks rather than assuming a fixed number of instances per host.

## 8. Architectural principles

- **One Stalwart instance per user:** each user's mail service runs as an independently configured Stalwart process/container. A single Stalwart instance does not multiplex users across independent databases.
- **Dedicated PostgreSQL database per user:** every Stalwart instance has its own database. Databases may reside on the same PostgreSQL server, but they are separate databases with separate credentials.
- **Dedicated object-storage bucket per user:** each Stalwart instance stores raw email blobs in its assigned bucket, using credentials scoped to that bucket.
- **Shared infrastructure is permitted:** compute hosts, PostgreSQL server infrastructure and SeaweedFS clusters may be shared. Sharing infrastructure must not collapse per-user database and bucket boundaries.
- **Stalwart owns email management:** it handles mailboxes, protocols and message operations.
- **PostgreSQL owns Stalwart's structured persistence:** it stores Stalwart's structured data in the user's dedicated database. Roundcube application data is kept separately.
- **SeaweedFS owns binary object storage:** Stalwart stores raw email blobs, including MIME content and attachments, through the S3-compatible interface.
- **Roundcube is replaceable presentation software:** it accesses mail through IMAP/SMTP and does not own authoritative mailbox contents.
- **Deployment isolation is explicit:** configuration, secrets, database credentials and bucket credentials are specific to each Stalwart instance.

This architecture is the baseline for the local email-server implementation and the intended per-user storage model. The local deployment is a single-machine development setup, not a highly available production deployment. PostgreSQL and SeaweedFS must both be included in backup and restore testing because message metadata and message blobs are stored separately.

## 9. Open decisions for multi-user production

The following decisions are intentionally deferred; they do not change the agreed per-user Stalwart and database model:

- How IMAP, JMAP and SMTP submission connections are routed to the correct Stalwart instance.
- How inbound SMTP recipient routing and MX/DNS are implemented.
- Whether Roundcube is deployed per user or shared behind a component that can safely select the correct user's Stalwart endpoint.
- Whether users can bring their own PostgreSQL and S3-compatible endpoints, in addition to using Rosalind-managed infrastructure.
- Which users require dedicated database servers or object-storage infrastructure rather than separate databases and buckets on shared infrastructure.
- Resource sizing, instance density per compute host, high availability and disaster recovery objectives.

These are deployment and operations decisions. They must preserve the core requirement: each user's Stalwart instance connects to that user's own PostgreSQL database and object-storage bucket.
