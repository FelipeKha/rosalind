<?php

// Keycloak OAuth2 authentication for the beta mail stack.
// IMAP/SMTP hosts are fixed per Roundcube instance; OAuth tokens are sent
// through XOAUTH2, which Stalwart only accepts over TLS.
if (getenv('ROUNDCUBE_OAUTH_ENABLED') !== 'true') {
    return;
}

$config['oauth_provider'] = 'generic';
$config['oauth_provider_name'] = 'Rosalind';
$config['oauth_client_id'] = getenv('ROUNDCUBE_OAUTH_CLIENT_ID') ?: 'roundcube-webmail';
$config['oauth_client_secret'] = getenv('ROUNDCUBE_OAUTH_CLIENT_SECRET') ?: '';

$config['oauth_auth_uri'] = getenv('ROUNDCUBE_OAUTH_AUTH_URI')
    ?: 'http://host.docker.internal:8080/realms/rosalind/protocol/openid-connect/auth';
$config['oauth_token_uri'] = getenv('ROUNDCUBE_OAUTH_TOKEN_URI')
    ?: 'http://host.docker.internal:8080/realms/rosalind/protocol/openid-connect/token';
$config['oauth_identity_uri'] = getenv('ROUNDCUBE_OAUTH_IDENTITY_URI')
    ?: 'http://host.docker.internal:8080/realms/rosalind/protocol/openid-connect/userinfo';
$config['oauth_identity_fields'] = ['email'];

$config['oauth_scope'] = 'openid email profile urn:ietf:params:oauth:scope:mail';
$config['oauth_login_redirect'] = true;
$config['use_https'] = false;

// Fixed per profile by the compose service environment.
$config['default_host'] = getenv('ROUNDCUBE_OAUTH_IMAP_HOST') ?: 'tls://mail-alice';
$config['default_port'] = 143;
$config['smtp_host'] = getenv('ROUNDCUBE_OAUTH_SMTP_HOST') ?: 'tls://mail-alice';
$config['smtp_server'] = $config['smtp_host'];
$config['smtp_port'] = 587;
$config['smtp_user'] = '%u';

// Local dev uses a self-signed Stalwart certificate.
$config['imap_conn_options'] = [
    'ssl' => [
        'verify_peer' => false,
        'verify_peer_name' => false,
        'allow_self_signed' => true,
    ],
];
$config['smtp_conn_options'] = $config['imap_conn_options'];
