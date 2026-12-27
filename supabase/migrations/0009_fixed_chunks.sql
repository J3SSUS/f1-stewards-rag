-- Fixed-size chunks of the baselines (spec 05). One of a regulation is cut across its articles, so
-- it belongs to an issue and `chunk_articles` lists the articles it covers.

alter table public.chunks
    add column issue_id bigint references public.regulation_issues on delete cascade,
    drop constraint chunk_has_one_source,
    add constraint chunk_has_one_source
        check (num_nonnulls(article_id, decision_id, issue_id) = 1),
    add constraint only_fixed_chunks_come_from_an_issue
        check (issue_id is null or chunking = 'fixed'),
    drop constraint chunks_article_id_decision_id_chunking_chunk_index_key,
    add constraint chunks_source_chunking_chunk_index_key
        unique nulls not distinct (article_id, decision_id, issue_id, chunking, chunk_index);
comment on column public.chunks.issue_id is
    'Only for the fixed chunks of a regulation. Their articles are in chunk_articles';

create table public.chunk_articles (
    chunk_id   bigint not null references public.chunks on delete cascade,
    article_id bigint not null references public.articles on delete cascade,
    primary key (chunk_id, article_id)
);
comment on table public.chunk_articles is
    'Articles that a fixed chunk of a regulation issue overlaps';

alter table public.chunk_articles enable row level security;
grant select on public.chunk_articles to rag_reader;
create policy rag_reader_select on public.chunk_articles for select to rag_reader using (true);
