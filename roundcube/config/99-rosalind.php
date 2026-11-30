<?php

// Route each login to the Stalwart instance that owns the account.
// The mail_accounts table is created by db/init/01-mail-accounts.sh.
$config['virtuser_query'] = [
    'host' => "SELECT imap_host FROM mail_accounts WHERE login = '%u'",
];

// Fallback used only if the lookup returns no row.
$config['imap_host'] = 'mail-alice';
$config['imap_port'] = 143;

// %h resolves to the IMAP host chosen above, so SMTP follows the same profile.
$config['smtp_server'] = '%h';
$config['smtp_port'] = 587;
$config['smtp_user'] = '%u';
