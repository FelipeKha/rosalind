#!/bin/sh
# Render the role-specific Postfix configuration from the environment and run
# Postfix in the foreground. Database credentials only ever land in the pgsql
# map files (mode 0600) and are never logged.
set -eu

: "${POSTFIX_ROLE:?POSTFIX_ROLE must be ingress or egress}"
: "${POSTFIX_HOSTNAME:?POSTFIX_HOSTNAME is required}"
: "${MAIL_DOMAIN:?MAIL_DOMAIN is required}"
: "${POSTFIX_DB_HOST:?POSTFIX_DB_HOST is required}"
: "${POSTFIX_DB_PORT:?POSTFIX_DB_PORT is required}"
: "${POSTFIX_DB_NAME:?POSTFIX_DB_NAME is required}"
: "${POSTFIX_DB_USER:?POSTFIX_DB_USER is required}"
: "${POSTFIX_DB_PASSWORD:?POSTFIX_DB_PASSWORD is required}"

case "$POSTFIX_ROLE" in
    ingress|egress) ;;
    *) echo "invalid POSTFIX_ROLE: $POSTFIX_ROLE" >&2; exit 1 ;;
esac

export POSTFIX_INTERNAL_HOST="${POSTFIX_INTERNAL_HOST:-postfix-ingress-internal}"
export POSTFIX_INTERNAL_PORT="${POSTFIX_INTERNAL_PORT:-2525}"
export POSTFIX_DOVECOT_HOST="${POSTFIX_DOVECOT_HOST:-postfix-dovecot}"
export POSTFIX_DOVECOT_PORT="${POSTFIX_DOVECOT_PORT:-12345}"
export POSTFIX_LMTP_CA="${POSTFIX_LMTP_CA:-/etc/postfix/pki/ca.pem}"
export POSTFIX_LMTP_CERT="${POSTFIX_LMTP_CERT:-/etc/postfix/pki/clients/postfix-ingress.pem}"
export POSTFIX_LMTP_KEY="${POSTFIX_LMTP_KEY:-/etc/postfix/pki/clients/postfix-ingress-key.pem}"

# shellcheck disable=SC2016 # envsubst expands these, not the shell.
VARS='$POSTFIX_HOSTNAME $MAIL_DOMAIN $POSTFIX_DB_HOST $POSTFIX_DB_PORT $POSTFIX_DB_NAME $POSTFIX_DB_USER $POSTFIX_DB_PASSWORD $POSTFIX_INTERNAL_HOST $POSTFIX_INTERNAL_PORT $POSTFIX_DOVECOT_HOST $POSTFIX_DOVECOT_PORT $POSTFIX_LMTP_CA $POSTFIX_LMTP_CERT $POSTFIX_LMTP_KEY'

mkdir -p /etc/postfix/maps
for template in /etc/postfix/rosalind/maps/*.cf.tmpl; do
    [ -e "$template" ] || continue
    target="/etc/postfix/maps/$(basename "$template" .tmpl)"
    envsubst "$VARS" < "$template" > "$target"
    chmod 0600 "$target"
done

envsubst "$VARS" < "/etc/postfix/rosalind/templates/${POSTFIX_ROLE}.main.cf" > /etc/postfix/main.cf
envsubst "$VARS" < "/etc/postfix/rosalind/templates/${POSTFIX_ROLE}.master.cf" > /etc/postfix/master.cf
chmod 0644 /etc/postfix/main.cf /etc/postfix/master.cf

postfix check
if [ "${POSTFIX_DRY_RUN:-0}" = "1" ]; then
    exit 0
fi
exec postfix start-fg
