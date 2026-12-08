# Shared Postfix image for the ingress and egress roles.
FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# hadolint ignore=DL3008,DL4006
RUN echo "postfix postfix/main_mailer_type select No configuration" \
        | debconf-set-selections \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        gettext-base \
        libsasl2-modules \
        postfix \
        postfix-pgsql \
    && rm -rf /var/lib/apt/lists/*

COPY templates /etc/postfix/rosalind/templates
COPY maps /etc/postfix/rosalind/maps
COPY static /etc/postfix/rosalind/static
COPY entrypoint.sh /usr/local/bin/postfix-entrypoint
RUN chmod 0755 /usr/local/bin/postfix-entrypoint

EXPOSE 25 2525 587

ENTRYPOINT ["/usr/local/bin/postfix-entrypoint"]
