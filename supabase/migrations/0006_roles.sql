-- The two roles of the API. They are created without login: `scripts/db.py set-passwords`
-- enables it with the passwords of .env, because this repository is public.

-- Roles belong to the server, not to the database, so they may exist already
do $$
begin
    if not exists (select from pg_roles where rolname = 'rag_reader') then
        create role rag_reader nologin;
    end if;
    if not exists (select from pg_roles where rolname = 'rag_writer') then
        create role rag_writer nologin;
    end if;
end
$$;

-- Supabase grants every table of public to the roles of its Data API, which this project does
-- not use. Those roles do not exist in a plain Postgres.
do $$
declare
    api_role text;
begin
    for api_role in select rolname from pg_roles where rolname in ('anon', 'authenticated') loop
        execute format('revoke all on all tables in schema public from %I', api_role);
        execute format('revoke all on all sequences in schema public from %I', api_role);
        execute format(
            'alter default privileges in schema public revoke all on tables from %I', api_role);
        execute format(
            'alter default privileges in schema public revoke all on sequences from %I', api_role);
    end loop;
end
$$;

-- rag_reader: what protects the data is the lack of write privileges. The timeout and the
-- read-only transactions are a second layer, because a session can change them.
alter role rag_reader set statement_timeout = '5s';
alter role rag_reader set default_transaction_read_only = on;
alter role rag_reader set search_path = public, extensions;

grant usage on schema public, extensions to rag_reader;
grant select on
    public.v_decisions,
    public.v_decision_citations,
    public.v_articles,
    public.v_freshness,
    public.chunks,
    public.chunk_embeddings,
    public.articles,
    public.app_settings,
    public.showcase
to rag_reader;

create policy rag_reader_select on public.chunks for select to rag_reader using (true);
create policy rag_reader_select on public.chunk_embeddings for select to rag_reader using (true);
create policy rag_reader_select on public.articles for select to rag_reader using (true);
create policy rag_reader_select on public.app_settings for select to rag_reader using (true);
create policy rag_reader_select on public.showcase for select to rag_reader using (true);

-- rag_writer: inserts only, and it cannot read back what it inserts. The review columns of
-- feedback are left out of the grant.
grant usage on schema public to rag_writer;
grant insert on public.answer_traces to rag_writer;
grant insert (trace_id, question, rating, comment, created_at) on public.feedback to rag_writer;

create policy rag_writer_insert on public.answer_traces for insert to rag_writer with check (true);
create policy rag_writer_insert on public.feedback for insert to rag_writer with check (true);
