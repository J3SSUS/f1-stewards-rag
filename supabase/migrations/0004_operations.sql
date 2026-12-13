-- Operation of the system: pipeline runs, traces, feedback, recorded answers and settings.

create table public.ingestion_runs (
    run_id       bigint generated always as identity primary key,
    mode         text not null check (mode in ('backfill', 'incremental')),
    window_from  date not null,
    window_to    date not null,
    started_at   timestamptz not null default now(),
    finished_at  timestamptz,
    new_docs     integer not null default 0,
    changed_docs integer not null default 0,
    failed_docs  integer not null default 0,
    status       text not null default 'running'
                     check (status in ('running', 'succeeded', 'failed'))
);

-- trace_id has no default: the API generates it, because rag_writer cannot read what it inserts.
create table public.answer_traces (
    trace_id           uuid primary key,
    question           text not null,
    rewritten_question text,
    steps              jsonb not null default '[]',
    sql                text,
    citations          jsonb not null default '[]',
    tokens             integer,
    latency_ms         integer,
    created_at         timestamptz not null default now()
);

create table public.feedback (
    feedback_id      bigint generated always as identity primary key,
    trace_id         uuid not null references public.answer_traces,
    question         text not null,
    rating           smallint not null check (rating in (-1, 1)),
    comment          text check (char_length(comment) <= 2000),
    created_at       timestamptz not null default now(),
    reviewed         boolean not null default false,
    promoted_to_eval boolean not null default false
);

create table public.showcase (
    showcase_id bigint generated always as identity primary key,
    question    text not null,
    answer      text not null,
    citations   jsonb not null default '[]',
    trace_ref   uuid,
    recorded_at timestamptz not null default now()
);
comment on column public.showcase.trace_ref is
    'Trace the answer came from. Not a foreign key: the answer outlives its trace';

create table public.app_settings (
    key        text primary key,
    value      jsonb not null,
    updated_at timestamptz not null default now()
);

-- No paid model call until someone turns it on
insert into public.app_settings (key, value) values ('llm_enabled', 'false');

alter table public.ingestion_runs enable row level security;
alter table public.answer_traces enable row level security;
alter table public.feedback enable row level security;
alter table public.showcase enable row level security;
alter table public.app_settings enable row level security;
