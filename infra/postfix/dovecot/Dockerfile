# Minimal Dovecot instance that only provides SASL auth for Postfix egress.
FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        dovecot-core \
        dovecot-pgsql \
        gettext-base \
    && rm -rf /var/lib/apt/lists/*

COPY dovecot.conf /etc/dovecot/dovecot.conf
COPY dovecot-sql.conf.ext.tmpl /etc/dovecot/dovecot-sql.conf.ext.tmpl
COPY entrypoint.sh /usr/local/bin/dovecot-entrypoint
RUN chmod 0755 /usr/local/bin/dovecot-entrypoint

EXPOSE 12345

ENTRYPOINT ["/usr/local/bin/dovecot-entrypoint"]
