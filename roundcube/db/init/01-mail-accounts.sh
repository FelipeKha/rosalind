#!/usr/bin/env bash
set -euo pipefail

psql -v ON_ERROR_STOP=1 \
	--username "$POSTGRES_USER" \
	--dbname "$POSTGRES_DB" \
	-v alice_email="${ALICE_EMAIL:-alice@alice.rosalind.test}" \
	-v bob_email="${BOB_EMAIL:-bob@bob.rosalind.test}" <<'SQL'
CREATE TABLE IF NOT EXISTS mail_accounts (
    login text PRIMARY KEY,
    imap_host text NOT NULL
);

INSERT INTO mail_accounts (login, imap_host)
VALUES (:'alice_email', 'mail-alice'), (:'bob_email', 'mail-bob')
ON CONFLICT (login) DO UPDATE SET imap_host = EXCLUDED.imap_host;
SQL
