-- Regulations and citation resolution (spec 03).

-- How far the link of a citation can be trusted. The rows stored before the regulations have no
-- article yet, so the default is right for them.
alter table public.decision_citations
    add column resolution text not null default 'unresolved'
        constraint citation_resolution_is_known
            check (resolution in ('exact', 'parent', 'uncertain', 'unresolved')),
    add constraint only_unresolved_citations_lack_an_article
        check ((article_id is null) = (resolution = 'unresolved'));
comment on column public.decision_citations.resolution is
    'exact: the cited article. parent: the cited level does not exist, linked to the nearest one '
    'above. uncertain: the article changed that year and the date is unknown. unresolved: no link';
comment on column public.decision_citations.article_id is
    'Version in force on the event date. Empty only when resolution is unresolved';

-- `create or replace` keeps the permissions of rag_reader; a new column can only go last.
create or replace view public.v_decision_citations as
select
    d.decision_id,
    e.season,
    e.name as event,
    c.code,
    c.ref,
    c.article_id,
    c.resolution
from public.decision_citations c
join public.decisions d on d.decision_id = c.decision_id
join public.events e on e.event_id = d.event_id
join public.source_documents doc on doc.doc_id = d.doc_id
where doc.status = 'published' and doc.superseded_by is null;
comment on column public.v_decision_citations.resolution is
    'exact, parent (linked to a level above the cited one), uncertain (the version in force that '
    'day is not known for sure) or unresolved (no article_id)';
