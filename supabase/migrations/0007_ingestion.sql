-- Ingestion of stewards' decisions (spec 02).

-- A document that fails to parse is stored with its text and the error, never dropped, so that
-- `reparse` can rebuild it from the database once the parser is fixed. Empty when the parse succeeded.
alter table public.source_documents add column parse_error text;
comment on column public.source_documents.parse_error is
    'Why the parser failed; empty when the parse succeeded. Fixed with the reparse mode';

-- `reparse` rebuilds decisions from raw_text without calling fia.com, and records its own run.
alter table public.ingestion_runs drop constraint ingestion_runs_mode_check;
alter table public.ingestion_runs add constraint ingestion_runs_mode_check
    check (mode in ('backfill', 'incremental', 'reparse'));
