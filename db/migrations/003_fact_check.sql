-- The online check (FS1 task 3.4). Only information for staff. It never changes the score, a status or a button.
-- Run once, after 002_ai_rules.sql and before the new backend goes online. Then never edit it.
begin;

-- links found online, in the shape FactCheck in backend/app/models/fact_check.py. Empty means no result yet
alter table public.requests add column if not exists fact_check jsonb;

-- the job that runs the check, next to advice and group_alert
alter table public.processing_jobs drop constraint if exists processing_jobs_kind_check;
alter table public.processing_jobs add constraint processing_jobs_kind_check
  check (kind in ('read_proposal','score_request','advice','fact_check','send_message','tell_event','group_alert'));

-- cost and errors of each AI call, now also for the online check
alter table public.ai_runs drop constraint if exists ai_runs_step_check;
alter table public.ai_runs add constraint ai_runs_step_check
  check (step in ('read_proposal','match_question','advice','draft_message','fact_check'));

commit;
