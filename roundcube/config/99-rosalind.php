<?php

// Password fallback only. When OAuth is enabled, hosts are fixed per
// Roundcube instance and virtuser_query would conflict with that model.
if (getenv('ROUNDCUBE_OAUTH_ENABLED') !== 'true') {
    // Route each login to the Stalwart instance that owns the account.
    // The mail_accounts table is created by db/init/01-mail-accounts.sh.
    $config['virtuser_query'] = [
        'host' => "SELECT imap_host FROM mail_accounts WHERE login = '%u'",
    ];

    // Fallback used only if the lookup returns no row.
    $config['imap_host'] = 'mail-alice';

    // Roundcube 1.7 uses smtp_host (not smtp_server). %h resolves to the IMAP
    // host selected by virtuser_query, so SMTP follows the same profile. The
    // default SMTP port is 587.
    $config['smtp_host'] = '%h';
    $config['smtp_user'] = '%u';
}
