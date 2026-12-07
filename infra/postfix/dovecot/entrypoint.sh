#!/bin/sh
set -eu

: "${POSTFIX_DB_HOST:?POSTFIX_DB_HOST is required}"
: "${POSTFIX_DB_PORT:?POSTFIX_DB_PORT is required}"
: "${POSTFIX_DB_NAME:?POSTFIX_DB_NAME is required}"
: "${POSTFIX_DB_USER:?POSTFIX_DB_USER is required}"
: "${POSTFIX_DB_PASSWORD:?POSTFIX_DB_PASSWORD is required}"

# shellcheck disable=SC2016 # envsubst expands these, not the shell.
VARS='$POSTFIX_DB_HOST $POSTFIX_DB_PORT $POSTFIX_DB_NAME $POSTFIX_DB_USER $POSTFIX_DB_PASSWORD'
envsubst "$VARS" < /etc/dovecot/dovecot-sql.conf.ext.tmpl > /etc/dovecot/dovecot-sql.conf.ext
chmod 0600 /etc/dovecot/dovecot-sql.conf.ext

exec dovecot -F
