#!/usr/bin/env python3
"""Read-only JMAP probe for local development.

Discovers the Stalwart JMAP session, lists mailboxes, queries a page of email
envelopes, and (with ``--download``) streams and hashes the first raw message.
It never prints subjects, addresses, or message bodies.
"""

from __future__ import annotations

import asyncio
import hashlib
import sys

from rosalind_source_integration.adapters.outbound.jmap import JmapClient
from rosalind_source_integration.config import settings


async def main() -> int:
    if not settings.jmap_base_url:
        print(
            "ROSALIND_SI_JMAP_BASE_URL is not set; point the probe at a "
            "provisioned mail environment or a dev fixture.",
            file=sys.stderr,
        )
        return 2
    async with JmapClient(
        base_url=settings.jmap_base_url,
        username=settings.jmap_username,
        password=settings.jmap_password,
        timeout_seconds=settings.jmap_timeout_seconds,
        verify_tls=settings.jmap_verify_tls,
        query_page_size=settings.jmap_query_page_size,
        max_get_batch=settings.jmap_max_get_batch,
        max_message_bytes=settings.jmap_max_message_bytes,
        rewrite_session_urls=settings.jmap_rewrite_session_urls,
    ) as client:
        capabilities = await client.discover()
        print(f"account_id={capabilities.account_id}")
        print(f"capabilities={len(capabilities.capabilities)}")

        mailboxes = await client.get_mailboxes()
        print(f"mailboxes={len(mailboxes)}")
        for mailbox in mailboxes[:10]:
            print(
                "  mailbox"
                f" id={mailbox.source_object_id}"
                f" role={mailbox.role}"
                f" total={mailbox.total_emails}"
                f" unread={mailbox.unread_emails}"
            )

        state = await client.get_email_state()
        print(f"email_state_present={bool(state)}")

        page = await client.list_emails(position=0, limit=5)
        print(f"email_query ids={len(page.source_ids)} total={page.total}")
        emails = await client.get_emails(page.source_ids)
        print(f"email_get found={len(emails)}")
        for email in emails[:5]:
            print(
                "  email"
                f" id={email.source_object_id}"
                f" size={email.size}"
                f" attachments={email.has_attachment}"
            )

        if "--download" in sys.argv and emails and emails[0].blob_id:
            digest = hashlib.sha256()
            total = 0
            async for chunk in client.download_raw_message(
                source_email_id=emails[0].source_object_id,
                blob_id=emails[0].blob_id,
            ):
                digest.update(chunk)
                total += len(chunk)
            print(f"raw bytes={total} sha256={digest.hexdigest()}")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
