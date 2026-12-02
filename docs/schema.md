# Schema

This is the reference for Rosalind's Postgres schema. The models are the
source of truth for this document — they live under
`backend/src/rosalind/adapters/outbound/persistence/models/` and the
migrations under
`backend/src/rosalind/adapters/outbound/migrations/versions/`. If the two ever
disagree, the models (and the migration they produce) win; fix this document.

> **New-vision services.** The compute-plane services under
> `source-integration/`, `content-processing/`, and `indexing/` own separate
> per-user schemas (`source`, `content`, `indexing`) with their own Alembic
> histories. This document describes the legacy backend schemas; see
> `docs/features/source_ingestion/` for the new service contracts.

Data is split into four schemas by role:

| Schema | Role | Delete semantics |
|---|---|---|
| `raw` | Immutable provider evidence | Never deleted by canonical operations |
| `core` | Canonical model + provenance | Cascades to dependent facts, never to `raw` |
| `derived` | Enrich-stage read models (rebuildable) | Replaced in place; cascades from `core` |
| `search` | Retrieval read models (chunks, rebuildable) | Replaced in place; cascades from `core` |
| `agent` | Derived read models (views) | None — read-only projection |
| `public` (default) | Operational: imports, source accounts, OAuth, accounts | Domain-specific (below) |

See [`DESIGN.md`](../DESIGN.md) §6 for the layering rationale and §7 for the
canonical-model concepts.

## Conventions

- **Primary keys** are `uuid` (`sa.Uuid`), generated in Python
  (`uuid.uuid4`), never by the database.
- **Timestamps** are `timestamptz`, written in UTC. `created_at` /
  `updated_at` are set by `utcnow` and `onupdate`, not by a trigger.
- **`metadata` / `metadata_`** columns are `JSONB` with a `dict` default;
  `metadata_` is the Python attribute name for the column actually named
  `metadata` (avoiding SQLAlchemy's reserved `metadata`).
- **Text** fields use `text` (unbounded) unless an explicit `varchar(n)` is
  shown (used for short provider/state strings).
- **`is_primary`** is Rosalind's resolved choice (exactly one per fact
  category per person), enforced by a *partial* unique index `… WHERE
  is_primary`. `source_primary`/`source_verified` are provider claims and live
  on the assertion instead — they are allowed to disagree with `is_primary`.
- **NULLS NOT DISTINCT** is used on value-uniqueness constraints so two
  partial dates (e.g. no `day`) deduplicate correctly.

---

## `raw` — immutable evidence

```text
raw.source_record
```

One immutable row per *distinct observed payload*, keyed by
`(source_account, resource_type, external_id, payload_sha256)`. Payloads are
persisted **before** validation or canonicalization; a parse failure never
discards the original.

### `raw.source_record`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `source_account_id` | uuid | no | FK → `source_account.id` `ON DELETE RESTRICT`; indexed |
| `import_id` | uuid | yes | FK → `imports.id` `ON DELETE SET NULL`; indexed |
| `resource_type` | text | no | provider object kind (e.g. `person`) |
| `external_id` | text | no | provider's id for this object (never canonical) |
| `source_etag` | text | yes | provider etag, if any |
| `source_updated_at` | timestamptz | yes | provider's own modification time |
| `observed_at` | timestamptz | no | when Rosalind recorded it |
| `payload` | jsonb | yes | canonical JSON of the full provider payload (JSON providers) |
| `payload_sha256` | text | no | SHA-256 of the payload |
| `payload_uri` | text | yes | object-storage key holding the payload bytes (byte providers, e.g. email messages) |

Constraints / indexes:

- `uq_source_record_snapshot` unique on
  `(source_account_id, resource_type, external_id, payload_sha256)` — this is
  what makes re-importing an identical payload a no-op.
- `ix_source_record_source_account_id`, `ix_source_record_import_id`.

`import_id` is the hook `process <import-id>` uses to select the records to
canonicalize. Deletion of an import nulls it (records survive).

---

## `core` — canonical model and provenance

Four kinds of table:

1. **Entity** — `person` (bare, no attribute columns).
2. **Identity** — `source_identity` (person ↔ external identity).
3. **Assertion** — `source_assertion` (a statement observed in one raw
   record).
4. **Fact** — `person_name`, `person_email`, `person_phone`, `person_address`,
   `person_organization`, `person_date`, `person_gender`, `person_locale`,
   `person_url`, `person_im`, `person_note`, `person_relation`,
   `person_nickname` (Rosalind's resolved value) plus `person_*_assertion`
   link tables (one fact ↔ many supporting assertions).

```text
Person             = canonical real-world entity
Source identity    = that entity's identity within one external source
Source assertion   = a statement observed in one raw source record
Canonical fact     = Rosalind's current resolved representation of an attribute
```

### `core.person`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `created_at` | timestamptz | no | |
| `updated_at` | timestamptz | no | |

Deliberately bare: attribute values live only in the fact tables, selected by
`is_primary`, so a value is never duplicated between the entity and its facts.

### `core.source_identity`

Maps a person to an external identity, scoped to a source account. Provider
IDs are never canonical: Google's `resourceName` can change, so the numeric
source id is held in `external_id` and the full name in `resource_name`.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `source_account_id` | uuid | no | FK → `source_account.id` `ON DELETE RESTRICT` |
| `source_type` | text | no | e.g. `GOOGLE_PEOPLE` |
| `external_id` | text | no | provider-scoped id |
| `resource_name` | text | yes | provider's full opaque name |

`uq_source_identity_account_type_external` unique on
`(source_account_id, source_type, external_id)`. The same `(source_type,
external_id)` may mean different people under different source accounts.

### `core.source_assertion`

Field-level provenance for a single value within one raw record. It survives
person/fact deletion (only removed together with its `source_record`), so the
audit trail is preserved even after a canonical entity is deleted or merged.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `source_record_id` | uuid | no | FK → `raw.source_record.id` `ON DELETE CASCADE`; indexed |
| `source_identity_id` | uuid | yes | FK → `core.source_identity.id` `ON DELETE RESTRICT`; indexed |
| `field_path` | text | no | dotted path into the payload (e.g. `names[0].displayName`) |
| `source_primary` | boolean | yes | provider's "is primary" claim |
| `source_verified` | boolean | yes | provider's "is verified" claim |
| `metadata` | jsonb | no | provider-specific extras |

`uq_source_assertion_record_field` unique on `(source_record_id, field_path)`.

### `core.person_name`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `display_name` | text | yes | |
| `given_name` | text | yes | |
| `family_name` | text | yes | |
| `middle_name` | text | yes | |
| `name_prefix` | text | yes | honorific prefix (e.g. `Dr.`) |
| `name_suffix` | text | yes | honorific suffix (e.g. `Jr.`) |
| `previous_family_name` | text | yes | |
| `phonetic_given_name` | text | yes | |
| `phonetic_middle_name` | text | yes | |
| `phonetic_family_name` | text | yes | |
| `phonetic_full_name` | text | yes | |
| `is_primary` | boolean | no | default `false` |

- `uq_person_name_one_primary` partial unique on `(person_id) WHERE is_primary`.
- `uq_person_name_value` unique on `(person_id, display_name, given_name,
  family_name, middle_name, name_prefix, name_suffix)` `NULLS NOT DISTINCT`.
  `previous_family_name` and the `phonetic_*` columns are auxiliary and not part
  of value-uniqueness.

### `core.person_email`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `email` | text | no | as observed |
| `email_normalized` | text | no | lowercased canonical form |
| `type` | text | yes | e.g. `home`, `work` |
| `is_primary` | boolean | no | default `false` |
| `is_verified` | boolean | no | default `false` |

- `uq_person_email_person_normalized` unique on `(person_id, email_normalized)`.
- `ix_person_email_normalized` on `(email_normalized)` — the lookup key for
  identity resolution.
- `uq_person_email_one_primary` partial unique on `(person_id) WHERE is_primary`.

### `core.person_date`

A whole or partial date (year/month/day independently nullable — no
duplication of year/month/day, and precision is preserved).

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `date_type` | text | no | default `'birthday'` |
| `year` | integer | yes | |
| `month` | integer | yes | |
| `day` | integer | yes | |
| `is_primary` | boolean | no | default `false` |

- Check constraints: `ck_person_date_month` (`month` in 1–12 or null),
  `ck_person_date_day` (`day` in 1–31 or null), `ck_person_date_precision`
  (`day` null unless `month` present).
- `uq_person_date_one_primary` partial unique on `(person_id, date_type)
  WHERE is_primary`.
- `uq_person_date_value` unique on `(person_id, date_type, year, month, day)`
  `NULLS NOT DISTINCT`.

### `core.person_gender`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `value` | text | no | |
| `is_primary` | boolean | no | default `false` |

- `uq_person_gender_one_primary` partial unique on `(person_id) WHERE is_primary`.
- `uq_person_gender_value` unique on `(person_id, value)`.

### `core.person_locale`

Identical shape to `core.person_gender`:

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `value` | text | no | |
| `is_primary` | boolean | no | default `false` |

- `uq_person_locale_one_primary` partial unique on `(person_id) WHERE is_primary`.
- `uq_person_locale_value` unique on `(person_id, value)`.

### `core.person_phone`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `value` | text | no | as observed |
| `value_normalized` | text | no | digits (+ leading `+`) comparison key |
| `type` | text | yes | e.g. `home`, `work`, `mobile`, `fax` |
| `is_primary` | boolean | no | default `false` |
| `is_verified` | boolean | no | default `false` |

- `uq_person_phone_person_normalized` unique on `(person_id, value_normalized)`.
- `uq_person_phone_one_primary` partial unique on `(person_id) WHERE is_primary`.

### `core.person_address`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `type` | text | yes | e.g. `home`, `work`, `other` |
| `formatted` | text | yes | provider's unstructured rendering |
| `street` | text | yes | |
| `city` | text | yes | |
| `region` | text | yes | state/province |
| `postal_code` | text | yes | |
| `country` | text | yes | |
| `country_code` | text | yes | ISO 3166-1 alpha-2 |
| `is_primary` | boolean | no | default `false` |

- `uq_person_address_value` unique on `(person_id, type, formatted, street, city,
  region, postal_code, country, country_code)` `NULLS NOT DISTINCT`.
- `uq_person_address_one_primary` partial unique on `(person_id) WHERE is_primary`.

### `core.person_organization`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `name` | text | yes | |
| `department` | text | yes | |
| `title` | text | yes | |
| `type` | text | yes | e.g. `work`, `school` |
| `current` | boolean | yes | whether this is the current organization |
| `start_year` / `start_month` / `start_day` | integer | yes | partial date |
| `end_year` / `end_month` / `end_day` | integer | yes | partial date |
| `phonetic_name` | text | yes | |
| `is_primary` | boolean | no | default `false` |

- Check constraints mirror `person_date` (`month` 1–12, `day` requires `month`).
- `uq_person_organization_value` unique on `(person_id, name, department, title,
  type, start_year, start_month, start_day)` `NULLS NOT DISTINCT`.
- `uq_person_organization_one_primary` partial unique on `(person_id) WHERE is_primary`.

### `core.person_url`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `value` | text | no | |
| `type` | text | yes | e.g. `home`, `work` |
| `is_primary` | boolean | no | default `false` |

- `uq_person_url_value` unique on `(person_id, value)`.
- `uq_person_url_one_primary` partial unique on `(person_id) WHERE is_primary`.

### `core.person_im`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `service` | text | yes | protocol/service (e.g. `googleTalk`, `skype`) |
| `username` | text | no | |
| `type` | text | yes | |
| `is_primary` | boolean | no | default `false` |

- `uq_person_im_value` unique on `(person_id, service, username, type)`
  `NULLS NOT DISTINCT`.
- `uq_person_im_one_primary` partial unique on `(person_id) WHERE is_primary`.

### `core.person_note`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `value` | text | no | |
| `content_type` | text | yes | e.g. `text/plain`, `text/html` |
| `is_primary` | boolean | no | default `false` |

- `uq_person_note_value` unique on `(person_id, value)`.
- `uq_person_note_one_primary` partial unique on `(person_id) WHERE is_primary`.

### `core.person_relation`

A directed edge from a person to another person. `type` describes what
`related_person` is to `person_id` (e.g. a `spouse` relation on A pointing at B
means "B is A's spouse"). The target resolves over time: initially only
`related_person_name` is set, and `related_person_id` is filled by a later
resolution pass once an unambiguous person matches. It has **no** `is_primary` —
relations are a set of edges, not an attribute with a single primary value.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `related_person_id` | uuid | yes | FK → `core.person.id` `ON DELETE SET NULL`; indexed |
| `related_person_name` | text | yes | asserted string, kept after resolution |
| `type` | text | no | e.g. `spouse`, `child`, `mother`, `manager` |

- `ck_person_relation_target` check: `related_person_id` or
  `related_person_name` present.
- `uq_person_relation_value` unique on `(person_id, type, related_person_name)`
  `NULLS NOT DISTINCT`. `related_person_id` is resolution state, not identity:
  resolving an edge mutates it without changing the fact's uniqueness key, so a
  re-import of the source record remains idempotent.

### `core.person_nickname`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `person_id` | uuid | no | FK → `core.person.id` `ON DELETE CASCADE`; indexed |
| `value` | text | no | |
| `type` | text | yes | |
| `is_primary` | boolean | no | default `false` |

- `uq_person_nickname_value` unique on `(person_id, value)`.
- `uq_person_nickname_one_primary` partial unique on `(person_id) WHERE is_primary`.

### Link tables — `person_*_assertion`

Thirteen link tables (`person_name_assertion`, `person_email_assertion`,
`person_phone_assertion`, `person_address_assertion`,
`person_organization_assertion`, `person_date_assertion`,
`person_gender_assertion`, `person_locale_assertion`, `person_url_assertion`,
`person_im_assertion`, `person_note_assertion`, `person_relation_assertion`,
`person_nickname_assertion`), each with the same shape:

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `assertion_id` | uuid | no | PK; FK → `core.source_assertion.id` `ON DELETE CASCADE` |
| `person_<x>_id` | uuid | no | FK → the fact table `ON DELETE CASCADE`; indexed |

`assertion_id` is the PK (one assertion supports one fact of a given kind);
the fact column is indexed so a fact can list all supporting assertions.

### Worked example — Google People `Person`

For one imported Google contact:

1. The full payload is stored once in `raw.source_record` (`resource_type =
   'person'`, `external_id` = the numeric Google id).
2. A `core.source_identity` row links a `core.person` to
   `(source_account_id, 'GOOGLE_PEOPLE', external_id)`.
3. Each field the payload asserts becomes a `core.source_assertion` row
   (`field_path` like `names[0].displayName`, `source_primary`/`source_verified`
   copied from Google's `primary`/`metadata.verified`).
4. Canonicalization upserts the resolved facts (`person_name`, `person_email`,
   …), setting `is_primary` where appropriate, and links each fact back to its
   supporting assertions via the `person_*_assertion` tables.

Re-importing the same payload is a no-op because
`uq_source_record_snapshot` and the fact value-uniqueness constraints absorb
duplicates.

### Email (Gmail) — messages, participants, attachments, threads

Email is a different domain from Contacts: events and relationships, not
attributes. It lives in the `core` schema but is record-level, not
field-level — provenance is a direct link to the raw record (`email_message_observation`), not `source_assertion`.

| Table | Role |
|---|---|
| `core.email_message` | one canonical message; identity `uuid5(source_account_id, message_id)` |
| `core.email_message_observation` | provenance — one row per raw record that produced/re-produced a message |
| `core.email_participant` | from/to/cc/bcc, email + optional name (no entity link yet) |
| `core.email_attachment` | attachment metadata + content-addressed blob key |
| `core.email_tag` | provider-namespaced labels (`gmail:Projects`) |
| `core.email_thread` | simple store keyed on `(source_account_id, root_message_id)` |

#### `core.email_message`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK, `uuid5` over `(source_account_id, message_id)` |
| `source_account_id` | uuid | no | FK → `source_account.id` `RESTRICT`; indexed |
| `message_id` | text | no | normalized (brackets+whitespace only, no case folding) |
| `message_id_synthetic` | boolean | no | true when the message had no `Message-ID` |
| `in_reply_to` | text | yes | |
| `references` | text[] | yes | |
| `occurred_at` | timestamptz | no | parsed `Date` header, else observation time |
| `utc_offset_minutes` | int | yes | |
| `direction` | text | no | `received` / `sent` / `self` / `unknown` |
| `subject` / `text_plain` / `text_html` | text | yes | body as parsed |
| `has_attachments` | boolean | no | at least one non-inline attachment |
| `is_trash_or_spam` | boolean | no | derived from `Spam`/`Trash` labels |
| `thread_id` | uuid | yes | FK → `core.email_thread.id` `SET NULL`; indexed |
| `thread_changed_at` | timestamptz | yes | set when reconcile reassigns the message's thread (chunk-refresh signal) |
| `parser_version` / `canonicalizer_version` | text | no | stage versions for idempotency |
| `metadata` | jsonb | no | holds `parse_warnings` |

- `uq_email_message_source_message` unique on `(source_account_id, message_id)`.
- `ck_email_message_direction` on `direction`.

#### `core.email_message_observation`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `message_id` | uuid | no | FK → `core.email_message.id` `CASCADE`; indexed |
| `source_record_id` | uuid | no | FK → `raw.source_record.id` `RESTRICT`; **unique** |
| `observed_at` | timestamptz | no | |

`uq_email_message_observation_record` unique on `source_record_id`. The
observation with the greatest `observed_at` drives tags: a later archive that
re-imports the same `Message-ID` with changed labels creates a new observation
and replaces the tag set.

#### `core.email_participant`

`id`, `message_id` (FK CASCADE, indexed), `role` (`from|to|cc|bcc`), `name`,
`addr` (as observed), `addr_normalized` (lowercased), `seq`. Unique on
`(message_id, role, addr_normalized)`. No `entity_id` link to `core.person` yet —
entity resolution is deferred.

#### `core.email_attachment`

`id`, `message_id` (FK CASCADE, indexed), `filename`, `declared_mime`,
`detected_mime`, `size`, `sha256`, `disposition`, `storage_key` (blob key),
`part_index`, `status` (default `'present'`). Unique on `(message_id,
part_index)`.

#### `core.email_tag`

`id`, `message_id` (FK CASCADE, indexed), `tag` (namespaced). Unique on
`(message_id, tag)`.

#### `core.email_thread`

`id`, `source_account_id` (FK RESTRICT, indexed), `root_message_id` (not null),
`provider_hint` (plain attribute, not part of the key), `created_at`. Unique on
`(source_account_id, root_message_id)`.

Threads are **reconciled** (JWZ-style threading, run idempotently after every
canonicalize): the root is the transitive reply-chain root
(`In-Reply-To ?? References[-1]`, walked to the top), with placeholder nodes for
referenced-but-absent messages so a reply whose ancestors are missing still
joins the same thread as its siblings. `root_message_id` may therefore be a
missing ancestor. On a merge the surviving thread is the existing one with the
most messages (ties: oldest); reassigned messages get `thread_changed_at`
bumped. Thread IDs are unstable (`uuid4`) — citations/eval use message IDs.
`provider_hint` is informational only and not used for merging. Quoted-segment
coverage is deferred.

---

## `derived` — enrich-stage read models

Derived rows are **rebuildable by definition**: they are keyed by an input hash
and a stage version, replaced in place, and carry no provenance of their own —
the evidence lives in `core` and `raw`. A stage re-runs its work finder to select
rows that are missing, have a different `stage_version`, or whose `input_sha256`
differs from the source (`IS DISTINCT FROM`, so a NULL hash counts as stale).

`stage_version` composes the pipeline's own version plus the major.minor of each
pinned library (e.g. `enrich/1+selectolax/1+lingua/2`), so a patch release of a
library does not invalidate the whole mailbox.

### `derived.email_text`

One row per canonical message (keyed by `email_id`), holding the clean text the
chunker and extractors consume.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `email_id` | uuid | no | PK; FK → `core.email_message.id` `ON DELETE CASCADE` |
| `clean_text` | text | no | normalized (NFC, control chars stripped, whitespace collapsed within lines) |
| `clean_method` | text | no | `plain` or `html` — which body representation it was derived from |
| `status` | text | no | `done` / `empty` / `failed` |
| `error` | text | yes | set when `status = 'failed'` |
| `stage_version` | text | no | |
| `input_sha256` | text | yes | equals `core.email_message.content_sha256`; the comparison key |
| `segments_digest` | text | yes | hash over stage version, `input_sha256`, and each segment's kind/offsets/coverage; the chunk source digest for body and quote chunks (4C updates it on coverage change) |
| `created_at` / `updated_at` | timestamptz | no | |

### `derived.email_segment`

The lossless tiling of `clean_text` into `new` / `quoted` / `forwarded` /
`signature` / `disclaimer` spans. Segments tile `clean_text` exactly (no gaps or
overlaps) via code-point offsets; the segment text is always
`clean_text[start_offset:end_offset]` and is deliberately not stored (it
duplicates `clean_text`).

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `email_id` | uuid | no | FK → `core.email_message.id` `ON DELETE CASCADE`; indexed |
| `seq` | int | no | position within the message; unique with `email_id` |
| `kind` | text | no | `new` / `quoted` / `forwarded` / `signature` / `disclaimer` |
| `start_offset` / `end_offset` | int | no | code-point offsets into `clean_text` |
| `language` | text | yes | ISO 639-1; null below a length/confidence threshold, and for signatures |
| `language_confidence` | float | yes | |
| `quote_depth` | int | no | nesting depth of a quoted/forwarded segment |
| `attribution_raw` | text | yes | raw attribution line, kept unparsed |
| `quoted_author` / `quoted_at` | text | yes | parsed only when confident (4C) |
| `covered_by_email_id` | uuid | yes | FK → `core.email_message.id` `SET NULL`; set by 4C coverage |
| `coverage_checked_at` | timestamptz | yes | set by 4C; nulled when segments are replaced |

### `derived.attachment_text`

One row per content-addressed blob (keyed by `blob_sha256`), so a PDF attached to
ten emails is extracted once. There is **no foreign key** to
`core.email_attachment` — `sha256` is not unique there. Orphan cleanup is a later
concern.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `blob_sha256` | text | no | PK |
| `status` | text | no | `done` / `empty` / `needs_ocr` / `unsupported` / `too_large` / `encrypted` / `failed` |
| `text` | text | yes | extracted text |
| `method` | text | yes | extractor key (`pdf`, `docx`, `xlsx`, `pptx`, `text`) |
| `page_count` | int | yes | |
| `language` | text | yes | |
| `error` | text | yes | |
| `truncated` | boolean | no | true when the output was cut at the character cap |
| `text_sha256` | text | yes | SHA-256 of the extracted text; lets a chunk rebuild reuse an unchanged embedding |
| `stage_version` | text | no | |
| `created_at` / `updated_at` | timestamptz | no | |

Terminal statuses (`failed`, `unsupported`, `too_large`) are only retried when
`stage_version` changes or on an explicit `--retry-failed`; otherwise every run
would re-attempt each corrupt PDF.

---

## `search` — retrieval read models (chunks)

Chunks are the unit of retrieval: a passage of email body, quoted history, or
attachment text with a contextual prefix and denormalized filter columns. They
are rebuildable by definition — keyed deterministically (`id` is a `uuid5` over
`(email_id, chunk_kind, attachment_id, seq)`) and replaced in place when their
source digest or `index_version` changes. `chunk_build` records the build
bookkeeping that drives the work finder. Embeddings are stored as columns on
the chunk row (one per model version) plus `embedding_failure` / `embedding_run`
bookkeeping; the BM25 index (ParadeDB `pg_search`) is created by migration 0018,
while the HNSW index remains deferred.

### `search.chunk`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK, deterministic `uuid5` over the uniqueness key |
| `email_id` | uuid | no | FK → `core.email_message.id` `CASCADE` |
| `attachment_id` | uuid | yes | FK → `core.email_attachment.id` `CASCADE` |
| `thread_id` | uuid | yes | FK → `core.email_thread.id` `SET NULL` |
| `chunk_kind` | text | no | `email_body` / `email_quote` / `attachment` |
| `seq` | int | no | position within the source (0 = message representative) |
| `text_for_display` | text | no | the chunk text without the prefix |
| `text_for_index` | text | no | contextual prefix + text |
| `text_sha256` | text | no | lets a rebuild reuse an unchanged embedding |
| `language` | text | yes | dominant language by segment length, else null |
| `index_version` | text | no | chunker + prefix + tokenizer + params digest |
| `source_account_id` / `source_account_num` | uuid / int | no | scope predicate |
| `sent_at` | timestamptz | no | message `occurred_at` |
| `sender_handle` | text | no | first `from` address (empty when missing) |
| `recipient_handles` | text[] | no | to/cc/bcc |
| `participant_handles` | text[] | no | sorted union of all roles |
| `from_handles` / `to_handles` / `cc_handles` / `bcc_handles` | text[] | no | role-specific addresses for access predicates; backfilled from `core.email_participant` |
| `direction` | text | no | `received` / `sent` / `self` / `unknown` |
| `has_attachment` | boolean | no | |
| `is_trash_or_spam` | boolean | no | |
| `tags` | text[] | no | namespaced labels |
| `meta` | jsonb | no | `header_only`, `truncated`, `partial` flags |
| `replaced_in_sets` | text[] | no | semantic set ids whose overlay replaces this base chunk (GIN-indexed); maintained by the overlay builder |
| `created_at` | timestamptz | no | |
| `emb_bge_m3_v1` | halfvec(1024) | yes | null until the embed job runs |
| `emb_bge_m3_v1_text_sha256` | text | yes | hash of the text that was embedded |

- GIN indexes on every role array (`chunk_from_handles_idx`,
  `chunk_to_handles_idx`, `chunk_cc_handles_idx`, `chunk_bcc_handles_idx`), in
  addition to the existing recipient/participant indexes.
- `uq_chunk_key` unique on `(email_id, chunk_kind, attachment_id, seq)`
  `NULLS NOT DISTINCT`.
- The chunk upsert never writes the embedding columns. Staleness is detected
  by comparing `emb_*_text_sha256` against `text_sha256`, so a chunker rebuild
  that leaves a chunk's text unchanged keeps its embedding.

### `search.chunk` BM25 index (`chunk_bm25_idx`, migration 0018)

ParadeDB `pg_search` BM25 index over `text_for_index`, with the scope/time/bool
fast fields and the literal-tokenized text fields included so their filters push
into the index scan:

```sql
CREATE INDEX chunk_bm25_idx ON search.chunk USING bm25 (
    id, text_for_index, source_account_num, sent_at, has_attachment,
    is_trash_or_spam, (sender_handle::pdb.literal),
    (direction::pdb.literal), (language::pdb.literal)
)
```

Lexical retrieval (online search step 2.1) classifies filters into two paths:

- **pushdown** — `source_account_num` (scope), `sent_at`, `has_attachment`,
  `is_trash_or_spam`, `sender_handle`, `direction`, `language`. These are
  evaluated inside the index scan.
- **overfetch (heap filters)** — `recipient_handles`, `participant_handles`,
  `tags`, `thread_id`. These are not in the BM25 index; ParadeDB still applies
  them correctly while scanning the candidate stream in score order, so a single
  `LIMIT lexical_k + 1` query is exact for every filter. `filter_path` in the
  retrieval result reports which situation applied.

The `@@@` query is rendered from the structured `LexicalQuery` by the outbound
adapter (`adapters.outbound.search.lexical`), which owns engine syntax and
escaping; `application` never sees `@@@` or `paradedb.score`.

### `search.chunk` HNSW index (`chunk_emb_bge_m3_v1_hnsw`, migration 0019)

HNSW index over the `halfvec` embedding column, for filtered approximate
nearest-neighbor retrieval (online search step 2.2):

```sql
CREATE INDEX chunk_emb_bge_m3_v1_hnsw ON search.chunk
    USING hnsw (emb_bge_m3_v1 halfvec_cosine_ops)
    WITH (m = 16, ef_construction = 64);
```

Created with `CREATE INDEX CONCURRENTLY` (in an Alembic autocommit block), and
only after the embedding backfill: HNSW maintenance during bulk loads is slow.
The semantic retriever does not require the index — without it, the ANN query
falls back to an exact scan — and the exact path never uses it. Apply migration
0019 to real data only after `scripts/bench_semantic_retrieval.py` shows the ANN
path beats the exact path at the corpus size.

Semantic retrieval has two paths (`filter_path`):

- **exact** — a `MATERIALIZED` CTE materializes the filtered rows, then exact
  cosine distances are computed, sorted, and truncated. Always `complete`.
- **ann_iterative** (default) — an HNSW scan with `SET LOCAL
  hnsw.iterative_scan = 'strict_order'`, so filtered ANN keeps scanning until it
  finds `semantic_k` qualifying rows or hits `hnsw.max_scan_tuples`. `complete`
  is only asserted when a bounded exact count proves fewer than `semantic_k`
  match; `scan_limit_hit` marks a scan that stopped before exhausting the
  matching set.

The semantic universe is a strict subset of the lexical one: the shared scope +
filters, plus a fresh, non-null embedding (`emb_bge_m3_v1 IS NOT NULL` and
`emb_bge_m3_v1_text_sha256 = text_sha256`, so a changed chunk's stale vector is
never returned). Both retrievers share the same filter predicates
(`adapters.outbound.search.filters`), but quote chunks are not embedded by
default, so the two universes differ by design.

### `search.chunk_build`

One row per `(email_id, chunk_kind, attachment_id)` recording when a kind's
chunks were last built and from what source digest. The work finder selects an
email when a build row is missing, `index_version` differs, `source_digest`
differs from the current digest, or `built_at < GREATEST(updated_at,
thread_changed_at)`.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `email_id` | uuid | no | FK → `core.email_message.id` `CASCADE` |
| `chunk_kind` | text | no | |
| `attachment_id` | uuid | yes | FK → `core.email_attachment.id` `CASCADE` |
| `index_version` | text | no | |
| `source_digest` | text | yes | `email_text.segments_digest` (body/quote) or `stage_version:text_sha256` (attachment) |
| `built_at` | timestamptz | no | the time the inputs were read |
| `chunk_count` | int | no | |
| `status` | text | no | `done` / `empty` / `failed` |
| `error` | text | yes | |

- `uq_chunk_build_key` unique on `(email_id, chunk_kind, attachment_id)`
  `NULLS NOT DISTINCT`.

### `search.embedding_failure`

One row per `(chunk_id, space)` recording a text that could not be embedded
(overlong, rejected by the model). The work finder skips a chunk while a
failure row holds the same `text_sha256` as the chunk; a text change or an
explicit retry re-queues it. `attempts` increments on each re-failure.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `chunk_id` | uuid | no | PK, FK → `search.chunk.id` `CASCADE` |
| `space` | text | no | PK, e.g. `bge_m3_v1` |
| `text_sha256` | text | no | the text that failed |
| `error` | text | no | |
| `attempts` | int | no | |
| `last_attempt_at` | timestamptz | no | |

### `search.embedding_run`

One row per embed run, recording the serving path (host, locality, model
revision) that produced the vectors — the disclosure ledger for remote
embedders.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `space` | text | no | |
| `started_at` / `finished_at` | timestamptz | no | |
| `host` | text | no | embedder URL |
| `device_class` | text | no | |
| `dtype` | text | no | `float16` / `float32` |
| `revision` | text | no | model revision |
| `locality` | text | no | `local` / `remote` |
| `chunks_embedded` | int | no | |
| `chunks_failed` | int | no | |

Embeddings are **derived data**: they are rebuildable from `text_for_index` and
never edited by hand. Switching the embedding model is additive:

1. add the new `emb_<space>` column pair to `search.chunk` and a registry entry;
2. backfill with `--stage embed` (the work finder sees the null column);
3. create the HNSW index (if adopted) and switch the `embedding_space` config;
4. drop the old column once no query references it.

### `search.request_log`

Content-free summary of one completed online search run: the plan fingerprint,
versions, per-stage counts/flags, timings, and returned IDs. It never holds
query text, filter values (only names/sizes), or chunk text. Rows cascade-delete
with the account and are pruned by `search_request_log_retention_days`.

The access-enforcement fields are `agent_id`, `policy_version`,
`scope_fingerprint`, `policy_decision` (`permit_all` / `scoped` / `deny_all` /
`error`), and `access_levels` (the enabled stage names). The semantic fields are
`semantic_set_id`, `semantic_policy_version` and `semantic_levels`. They make
degraded-mode investigations possible without storing content.

### Semantic enforcement tables (Phase 3)

These tables are owned by the data backend because they are derived from email
and chunk text. They are sensitive metadata: the agent-facing DB role has no
access to them, and statement text stays encrypted in the policy service.

| Table | Purpose |
|---|---|
| `search.segment` | Sentence/clause segment: `email_id`, `field`, `chunk_id`, `ordinal`, offsets, `text_hash`, `language`, `is_quoted`, `segmentation_version`, embedding + hash. Distinct from the coarse structural `derived.email_segment`. |
| `derived.finding` | `(text_hash, statement_id)` → verdict, `subject_matches`, spans, score, `classifier_version`. Positives propagate by hash; negatives do not. |
| `derived.finding_override` | Owner spot-check correction for one `(text_hash, statement_id)`. |
| `search.semantic_coverage` | `(segment_id, statement_id, stage)` marks processed segments and negative results. |
| `search.semantic_candidate` | Funnel provenance: segment/statement/source/score. |
| `search.semantic_model_run` | Model, quantization, runtime, prompt/schema/window config; hash is `classifier_version`. |
| `search.chunk_overlay` | Sanitized chunk copy per `set_id`: `display_text`, `index_text`, redactions, embedding, BM25 entry, copied access attributes, `status` (`provisional`/`complete`). |
| `search.field_overlay` | Sanitized subject / attachment-name copy per `set_id`. |
| `search.semantic_job` | Postgres-backed worker queue (priority, checkpoint, state). |
| `search.semantic_review_item` | Spot-check queue for low-confidence and borderline cases. |
| `search.redaction_event` | Per-request redacted segment ids/hashes and treatment; never content. |

Overlay rows carry the base row's access attributes so the access-scope
predicates apply to them unchanged. A provisional overlay row has no embedding
yet, so it is reachable by lexical search only.

---

## `agent` — derived read models

The `agent` schema currently holds one database view. Views are optimized for
compact, predictable, low-context responses; they are **not** sources of
truth and carry no integrity guarantees.

### `agent.person_profile`

Flattens each `core.person` with its primary name, email, gender, locale, and
birthday (all `is_primary`; date restricted to `date_type = 'birthday'`):

```text
person_id, display_name, given_name, family_name,
primary_email, email_verified, gender, locale,
birth_year, birth_month, birth_day
```

It is the backing read model for the `PersonProfile` value object
(`application/read_models.py`) used by REST and MCP. It is not (yet) used to
answer arbitrary SQL — application services project it through typed value
objects.

---

## `authz` / `semantic` / `audit` — policy service

Owned by the policy service, not the data backend. The service has its own
Alembic version table (`alembic_version_policy`) so it can migrate
independently while sharing the database. It reads directory/account metadata
only; it never reads email bodies or search chunks.

### `authz.policy`

Stable identity and status of a policy.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `account_id` | uuid | no | FK → `account.id` `CASCADE`; indexed |
| `title` | text | no | Template-rendered summary |
| `principal_kind` | text | no | `all_agents` in Phase 1 |
| `policy_type` | text | no | `access` / `confidentiality` |
| `status` | text | no | `active`, `pending_enforcement`, `paused`, … |
| `current_revision` | int | no | |
| `created_at` / `updated_at` | timestamptz | no | |

### `authz.policy_revision`

Immutable revisions. The evaluated spec is JSONB; the owner's verbatim prompt
and the confirmed description are stored Fernet-encrypted in `source_encrypted`
and are never exposed through MCP or logs.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `policy_id` | uuid | no | FK → `authz.policy.id` `CASCADE` |
| `revision` | int | no | Unique on `(policy_id, revision)` |
| `spec` | jsonb | no | `PolicySpec` without the `source` block |
| `source_encrypted` | text | no | Encrypted `PolicySource` |
| `interpreter_version` | text | no | Model + quant + prompt + schema + resolvers |
| `model_id` | text | no | Concrete parser model |
| `confirmed_at` | timestamptz | no | |

### `authz.policy_build`

Build record for confidentiality rules. The worker consumes it and moves the
rule through `building` → `active` (or `failed`/`paused`).

`id`, `policy_id`, `revision`, `status`, `coverage_processed`,
`coverage_total`, `classifier_version`, `created_at`, `updated_at`, plus the
Phase-3 counters `segments_total`, `candidates`, `verified`, `flagged`,
`pending`, `eta_seconds`, `state`, `error`.

### `authz.policy_version`

Monotonic per-account policy counter. Bumped when a policy is created or its
status changes; the RAG records it on every scoped search and includes the
scope fingerprint derived from the active clauses.

`account_id` (PK), `version` (bigint), `updated_at`.

### `authz.policy_draft`

Encrypted, short-lived drafts. Nothing is written to `authz.policy` before
confirmation. `payload_encrypted` contains the prompt, model choice, and
per-constraint state; `expires_at` drives cleanup.

### `semantic.protected_statement`

Encrypted canonical statement for confidentiality rules.

`id`, `account_id`, `canonical_encrypted`, `subject`, `kind`
(`fact` / `topic`), `version`, `created_at`.

### `semantic.statement_expansion`

Local expansion terms and concepts generated after confirmation. Feed
candidate generation only; they block nothing.

`id`, `statement_id` (FK → `semantic.protected_statement` `CASCADE`),
`language`, `terms` text[], `concepts` jsonb, `expansion_version`, `created_at`;
unique on `(statement_id, language, expansion_version)`.

### `semantic.statement_set` / `semantic.statement_set_member`

A reusable set of protected statements, keyed by `set_id`, so agents with the
same rules share findings and overlays. `statement_set` holds `id` (the
`set_id`), `account_id`, `created_at`. `statement_set_member` holds `set_id`,
`policy_id`, `statement_id`, `match_levels` text[], `treatment_mode`,
`treatment_fallback`; PK `(set_id, policy_id, statement_id)`.

### `audit.policy_event`

Policy lifecycle events. No prompt and no statement text.

`id`, `policy_id`, `revision`, `event` (`created`, …), `principal_kind`,
`interpreter_version`, `model_id`, `created_at`.

### `audit.security_event`

Content-free security events written by the data backend: fail-closed policy
loads, deny-all decisions, and L2 verification failures/drops.

`id`, `account_id` (nullable), `request_id` (nullable), `event`, `detail`
(jsonb, counts and fingerprints only), `created_at`; indexed on `created_at`.

---

## `public` (default) — operational tables

These support ingestion and identity, not the canonical model itself.

### `source_account`

A connection to an external data holder (e.g. a Google account). **Not** a
Rosalind `account` (a user) — see [`auth.md`](auth.md).

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `num` | int | no | identity surrogate for scope filtering (pushdown-friendly) |
| `provider` | varchar(50) | no | e.g. `google` |
| `name` | text | yes | human-facing CLI slug; unique |
| `account_identifier` | text | yes | provider-scoped account id |
| `display_name` | text | yes | |
| `created_at` | timestamptz | no | |
| `metadata` | jsonb | no | default `{}` |

- `uq_source_account_provider_identifier` unique on `(provider,
  account_identifier)` — the immutable provider identity.
- `uq_source_account_name` unique on `(name)`.

### `oauth_credentials`

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `source_account_id` | uuid | no | FK → `source_account.id` `ON DELETE CASCADE`; indexed |
| `provider` | varchar(50) | no | |
| `token_type` | text | no | default `'Bearer'` |
| `access_token_encrypted` | text | no | encrypted at rest |
| `refresh_token_encrypted` | text | yes | encrypted at rest |
| `scope` | text | yes | |
| `expires_at` | timestamptz | yes | |
| `created_at` / `updated_at` | timestamptz | no | |

`uq_oauth_credentials_account_provider` unique on `(source_account_id,
provider)`. Tokens are stored encrypted; never log them.

### `oauth_auth_request`

Tracks an in-flight OAuth authorization (state machine across the provider
callback round-trip).

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `state` | varchar(128) | no | PK |
| `source_account_id` | uuid | no | FK → `source_account.id` `ON DELETE CASCADE`; indexed |
| `source_name` | text | yes | requested source name, preserved across callback |
| `status` | text | no | default `'pending'` |
| `code_verifier` | text | yes | PKCE code verifier |
| `created_at` | timestamptz | no | |
| `expires_at` | timestamptz | no | |
| `consumed_at` | timestamptz | yes | |

### `imports`

A discrete ingestion job/dataset bound to a source account. Tracks two
independent dimensions: `ingestion_status` (was the data brought in?) and
`processing_status` (has it been canonicalized?). `via` records how the data
entered Rosalind; the format of uploaded files lives on `import_files`.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `source_account_id` | uuid | yes | FK → `source_account.id` `ON DELETE SET NULL`; indexed |
| `via` | text | no | how data entered: `file` or `api` |
| `ingestion_status` | text | no | |
| `processing_status` | text | no | default `'pending'` |
| `created_at` | timestamptz | no | |
| `completed_at` | timestamptz | yes | |
| `file_count` | bigint | no | default `0` |
| `total_size` | bigint | no | default `0` |
| `import_hash` | text | yes | |

### `import_files`

One row per uploaded file in an import.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `import_id` | uuid | no | FK → `imports.id` `ON DELETE CASCADE`; indexed |
| `path` | text | no | |
| `format` | text | yes | |
| `size` | bigint | no | default `0` |
| `modified_at` | timestamptz | yes | |
| `sha256` | text | no | |
| `storage_key` | text | no | object-storage key for the bytes |

`uq_import_files_import_id_path` unique on `(import_id, path)`.

### `account`

Rosalind's own notion of a user. See [`auth.md`](auth.md) for the full
account/identity model.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `self_person_id` | uuid | yes | FK → `core.person.id` `ON DELETE SET NULL`; set explicitly, never inferred |
| `created_at` | timestamptz | no | |
| `updated_at` | timestamptz | no | |

### `account_identity`

A login from an identity provider, keyed by `(issuer, subject)`.

| Column | Type | Nullable | Notes |
|---|---|---|---|
| `id` | uuid | no | PK |
| `account_id` | uuid | no | FK → `account.id` `ON DELETE CASCADE`; indexed |
| `issuer` | text | no | IdP issuer |
| `subject` | text | no | IdP-scoped subject claim |
| `created_at` | timestamptz | no | |
| `last_seen_at` | timestamptz | no | |

`uq_account_identity_issuer_subject` unique on `(issuer, subject)` — accounts
are identified only by this pair, never by email or profile claims.

---

## Deletion semantics

Deletion differs by layer and is enforced by the FK `ON DELETE` actions above:

- **Deleting a `core.person`** cascades to `source_identity`, all fact rows,
  and their link rows — but `source_assertion` rows survive (their
  `source_record` is `RESTRICT`-held) and `raw.source_record` is untouched.
- **Deleting a `raw.source_record`** cascades to its `source_assertion`s but
  not to canonical facts that happen to lose their only supporting evidence;
  that reconciliation is a deliberate later decision, not a cascade.
- **Deleting a `source_account`** is `RESTRICT`-blocked while any
  `source_identity` or `raw.source_record` references it.
- **Deleting an `import`** nulls `imports`' own `source_account_id`
  (SET NULL) and `raw.source_record.import_id`, and cascades to
  `import_files`; raw records survive.

See `DESIGN.md` §7 for the rationale.
