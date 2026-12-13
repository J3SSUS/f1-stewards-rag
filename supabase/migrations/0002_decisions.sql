-- Stewards' decisions, the cars they concern, the articles they cite and the chain of documents.

create table public.decisions (
    decision_id       bigint generated always as identity primary key,
    doc_id            bigint not null unique references public.source_documents,
    event_id          bigint not null references public.events,
    doc_number        integer not null,
    session           text,
    incident_time     text,
    fact              text,
    infringement      text,
    decision          text not null,
    reason            text,
    penalty_type      text not null check (penalty_type in (
                          'time_penalty', 'drive_through', 'stop_and_go', 'grid_drop',
                          'pit_lane_start', 'fine', 'reprimand', 'warning', 'disqualification',
                          'lap_time_deleted', 'no_further_action', 'other')),
    penalty_value     numeric,
    penalty_points    integer,
    penalty_suspended boolean not null default false,
    outcome_status    text not null default 'in_force'
                          check (outcome_status in ('in_force', 'amended', 'rescinded')),
    outcome_doc_id    bigint references public.source_documents,
    constraint changed_outcome_names_its_document
        check (outcome_status = 'in_force' or outcome_doc_id is not null)
);
comment on column public.decisions.incident_time is
    'As written in the document: local time of the event, sometimes more than one';
comment on column public.decisions.penalty_value is
    'Seconds, grid places or euros, according to penalty_type';

-- One row per car, so that counting decisions and counting cars both give correct numbers.
create table public.decision_cars (
    decision_car_id bigint generated always as identity primary key,
    decision_id     bigint not null references public.decisions on delete cascade,
    car             integer,
    driver          text,
    competitor      text,
    unique nulls not distinct (decision_id, car, competitor)
);
comment on table public.decision_cars is
    'A decision against a team has one row with only the competitor';

create table public.decision_citations (
    decision_id bigint not null references public.decisions on delete cascade,
    code        text not null check (code in (
                    'F1_REGULATIONS', 'F1_SPORTING_REGULATIONS', 'ISC', 'GUIDELINES')),
    ref         text not null,
    article_id  bigint references public.articles,
    primary key (decision_id, code, ref)
);
comment on column public.decision_citations.article_id is
    'Version in force on the event date. Empty until the citation is resolved';

-- From the document that cites to the cited one, which can belong to another event.
create table public.document_links (
    link_id       bigint generated always as identity primary key,
    from_doc_id   bigint not null references public.source_documents,
    relation      text not null check (relation in (
                      'summons', 'decides', 'admits_review', 'reviews', 'appeals')),
    to_event_id   bigint not null references public.events,
    to_doc_number integer not null,
    to_doc_id     bigint references public.source_documents,
    unique (from_doc_id, relation, to_event_id, to_doc_number)
);
comment on column public.document_links.to_doc_id is
    'Empty until the cited document is loaded';

alter table public.decisions enable row level security;
alter table public.decision_cars enable row level security;
alter table public.decision_citations enable row level security;
alter table public.document_links enable row level security;
