-- Read paths of rag_reader. The views run with the permissions of their owner, so the role
-- reads them without access to the tables behind them.

create view public.v_decisions as
select
    d.decision_id,
    e.season,
    e.name as event,
    e.event_date,
    d.doc_number,
    doc.url,
    doc.published_at,
    d.session,
    d.incident_time,
    array(select c.car from public.decision_cars c
          where c.decision_id = d.decision_id and c.car is not null
          order by c.car) as cars,
    array(select c.driver from public.decision_cars c
          where c.decision_id = d.decision_id and c.driver is not null
          order by c.car, c.driver) as drivers,
    array(select distinct c.competitor from public.decision_cars c
          where c.decision_id = d.decision_id and c.competitor is not null
          order by c.competitor) as competitors,
    d.fact,
    d.infringement,
    d.decision,
    d.reason,
    d.penalty_type,
    d.penalty_value,
    d.penalty_points,
    d.penalty_suspended,
    d.outcome_status,
    outcome.url as outcome_url
from public.decisions d
join public.events e on e.event_id = d.event_id
join public.source_documents doc on doc.doc_id = d.doc_id
left join public.source_documents outcome on outcome.doc_id = d.outcome_doc_id
where doc.status = 'published' and doc.superseded_by is null;
comment on view public.v_decisions is
    'One row per decision in its current version. outcome_url is the document that changed it';

create view public.v_decision_citations as
select
    d.decision_id,
    e.season,
    e.name as event,
    c.code,
    c.ref,
    c.article_id
from public.decision_citations c
join public.decisions d on d.decision_id = c.decision_id
join public.events e on e.event_id = d.event_id
join public.source_documents doc on doc.doc_id = d.doc_id
where doc.status = 'published' and doc.superseded_by is null;
comment on view public.v_decision_citations is
    'One row per decision and cited article';

create view public.v_articles as
select
    a.article_id,
    a.code,
    a.ref,
    a.title,
    a.text,
    first_issue.effective_from as in_force_from,
    last_issue.effective_to as in_force_to,
    doc.url
from public.articles a
join public.regulation_issues first_issue on first_issue.issue_id = a.valid_from_issue
join public.regulation_issues last_issue on last_issue.issue_id = a.valid_to_issue
join public.source_documents doc on doc.doc_id = last_issue.doc_id;
comment on view public.v_articles is
    'One row per article version. Both dates are included; in_force_to is empty while the version '
    'is in force. url is the last issue that contains the text';

-- Regulations have no event or number, so the newest document is the newest one of an event.
create view public.v_freshness as
select
    newest.season,
    newest.event,
    newest.doc_number,
    newest.published_at,
    (select max(r.finished_at) from public.ingestion_runs r where r.status = 'succeeded')
        as last_successful_run
from (select) as always_one_row
left join lateral (
    select e.season, e.name as event, doc.doc_number, doc.published_at
    from public.source_documents doc
    join public.events e on e.event_id = doc.event_id
    where doc.status = 'published' and doc.superseded_by is null
    order by doc.published_at desc nulls last, doc.doc_number desc nulls last
    limit 1
) newest on true;
comment on view public.v_freshness is
    'Always one row: newest event document loaded and date of the last successful run';
