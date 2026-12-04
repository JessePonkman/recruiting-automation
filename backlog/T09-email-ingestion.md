# T09: Email ingestion
Depends on: T05

A script/worker `ingest_email` that polls an IMAP inbox (`IMAP_HOST/USER/PASSWORD`, folder), takes unread messages with PDF/DOCX attachments,
creates candidates through the T05 function (full_name/email from the From header), and marks messages read.
Optional: if the subject contains a position id token like `[POS-12]`, also create an application with source=email.
Duplicates and unsupported attachments are logged and skipped, never crash the loop.

Acceptance criteria
1. Tested against a fake IMAP (mock) with: valid CV, duplicate, no attachment, unsupported type.
2. Messages are marked read only after the candidate was stored or recognised as duplicate.
3. Credentials only from env.
Out of scope: OAuth for Gmail/O365 (app passwords only for MVP), reply emails.
