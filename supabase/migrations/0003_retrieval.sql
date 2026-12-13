-- Chunks of articles and decisions, with full-text search, and their embeddings per model.

create table public.chunks (
    chunk_id       bigint generated always as identity primary key,
    article_id     bigint references public.articles on delete cascade,
    decision_id    bigint references public.decisions on delete cascade,
    chunking       text not null check (chunking in ('structure', 'fixed')),
    chunk_index    integer not null,
    context_header text not null,
    text           text not null,
    tsv            tsvector not null generated always as (
                       to_tsvector('english'::regconfig, context_header || ' ' || text)) stored,
    unique nulls not distinct (article_id, decision_id, chunking, chunk_index),
    constraint chunk_has_one_source check (num_nonnulls(article_id, decision_id) = 1)
);

create index chunks_tsv_idx on public.chunks using gin (tsv);

-- The column has no fixed dimension: each model adds its rows, its check and its partial index.
create table public.chunk_embeddings (
    chunk_id  bigint not null references public.chunks on delete cascade,
    model     text not null,
    embedding extensions.vector not null,
    primary key (chunk_id, model),
    constraint text_embedding_3_small_dimensions check (
        model <> 'text-embedding-3-small' or extensions.vector_dims(embedding) = 1536)
);

-- Used only by queries that repeat both the cast and the model filter:
--   where model = 'text-embedding-3-small' order by embedding::vector(1536) <=> $1
create index chunk_embeddings_text_embedding_3_small_idx on public.chunk_embeddings
    using hnsw ((embedding::extensions.vector(1536)) extensions.vector_cosine_ops)
    where model = 'text-embedding-3-small';

alter table public.chunks enable row level security;
alter table public.chunk_embeddings enable row level security;
