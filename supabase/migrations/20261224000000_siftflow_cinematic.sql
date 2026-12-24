-- Cinematic scenes (fal.ai: Kling, Veo) and music join the job kinds.
alter table public.sf_jobs drop constraint if exists sf_jobs_kind_check;
alter table public.sf_jobs add constraint sf_jobs_kind_check
  check (kind in ('write', 'research', 'image', 'video', 'game', 'voice', 'scene', 'music'));
