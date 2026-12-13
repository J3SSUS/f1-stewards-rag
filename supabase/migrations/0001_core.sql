-- Core tables: events, source documents, regulation issues and article versions.
-- Supabase keeps extensions in their own schema; a plain Postgres gets the same layout.

create schema if not exists extensions;
create extension if not exists vector with schema extensions;

create table public.events (
    event_id   bigint generated always as identity primary key,
    season     integer not null,
    name       text not null,
    round      integer,
    event_date date,
    unique (season, name)
);

-- A corrected PDF (same url, new hash) is a new row, and superseded_by of the old one points to it.
create table public.source_documents (
    doc_id        bigint generated always as identity primary key,
    event_id      bigint references public.events,
    kind          text not null check (kind in (
                      'decision', 'summons', 'right_of_review', 'protest',
                      'regulation', 'guidelines', 'other', 'unknown')),
    status        text not null default 'published' check (status in ('published', 'recalled')),
    title         text not null,
    doc_number    integer,
    url           text,
    sha256        text,
    published_at  timestamptz,
    fetched_at    timestamptz,
    raw_text      text,
    norm_text     text,
    superseded_by bigint references public.source_documents,
    unique (url, sha256),
    -- The FIA removes the file of a recalled document; the row explains the gap in the numbering
    constraint published_document_has_file
        check (status = 'recalled' or (url is not null and sha256 is not null))
);

create table public.regulation_issues (
    issue_id       bigint generated always as identity primary key,
    doc_id         bigint not null references public.source_documents,
    code           text not null check (code in (
                       'F1_REGULATIONS', 'F1_SPORTING_REGULATIONS', 'ISC', 'GUIDELINES')),
    section        text,
    season         integer not null,
    issue_no       text not null,
    effective_from date not null,
    effective_to   date,
    unique nulls not distinct (code, section, season, issue_no),
    check (effective_to >= effective_from)
);
comment on column public.regulation_issues.issue_no is
    'Text such as "09" or "6 V2". Order issues by effective_from, not by this column';
comment on column public.regulation_issues.effective_to is
    'Last day in force, included. Empty while the issue is in force';

-- A new row only when the text changes: an issue that leaves it unchanged moves valid_to_issue.
create table public.articles (
    article_id       bigint generated always as identity primary key,
    code             text not null check (code in (
                         'F1_REGULATIONS', 'F1_SPORTING_REGULATIONS', 'ISC', 'GUIDELINES')),
    ref              text not null,
    title            text,
    text             text not null,
    text_sha256      text not null,
    parent_ref       text,
    valid_from_issue bigint not null references public.regulation_issues,
    valid_to_issue   bigint not null references public.regulation_issues,
    unique (code, ref, valid_from_issue)
);
comment on column public.articles.valid_to_issue is
    'Last issue that contains this text, included';

create table public.article_crosswalk (
    old_article_id bigint not null references public.articles,
    new_article_id bigint not null references public.articles,
    relation       text not null check (relation in ('same', 'modified', 'split', 'merged')),
    confidence     real not null check (confidence between 0 and 1),
    validated_by   text,
    primary key (old_article_id, new_article_id)
);

-- No policies here: only the owner gets through. 0006 opens what each role needs.
alter table public.events enable row level security;
alter table public.source_documents enable row level security;
alter table public.regulation_issues enable row level security;
alter table public.articles enable row level security;
alter table public.article_crosswalk enable row level security;
