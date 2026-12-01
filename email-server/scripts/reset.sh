#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo "WARNING: this deletes all local email data: PostgreSQL, SeaweedFS and"
echo "Stalwart volumes owned by the email-server sub-project."
echo "Press Ctrl-C to cancel; continuing in 5 seconds..."
sleep 5

docker compose --profile recovery down -v
rm -rf .state provisioning/rendered
echo "Email server reset."
