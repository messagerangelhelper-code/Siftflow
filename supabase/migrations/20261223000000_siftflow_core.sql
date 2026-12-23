-- SiftFlow core: accounts with credits, jobs (each AI request) and the credit ledger.
-- Only the SiftFlow server (service role) touches these; RLS is on with no policies.

create table if not exists public.sf_accounts (
  user_id uuid primary key references auth.users(id) on delete cascade,
  credits integer not null default 0 check (credits >= 0),
  plan text not null default 'free',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.sf_jobs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  kind text not null check (kind in ('write', 'research', 'image', 'video', 'game', 'voice')),
  ai text not null,
  prompt text not null,
  status text not null default 'running' check (status in ('running', 'done', 'failed')),
  result text,
  error text,
  credits integer not null default 0,
  cost_cents numeric(10, 4),
  created_at timestamptz not null default now(),
  finished_at timestamptz
);
create index if not exists sf_jobs_user_created on public.sf_jobs (user_id, created_at desc);

create table if not exists public.sf_ledger (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users(id) on delete cascade,
  change integer not null,
  reason text not null,
  job_id uuid references public.sf_jobs(id) on delete set null,
  created_at timestamptz not null default now()
);
create index if not exists sf_ledger_user on public.sf_ledger (user_id, created_at desc);

alter table public.sf_accounts enable row level security;
alter table public.sf_jobs enable row level security;
alter table public.sf_ledger enable row level security;
revoke all on public.sf_accounts, public.sf_jobs, public.sf_ledger from anon, authenticated;

-- Makes the account on first visit with the free credits. Returns the balance.
create or replace function public.sf_ensure_account(p_user uuid, p_free integer)
returns integer language plpgsql security definer set search_path = public as $$
declare bal integer;
begin
  insert into sf_accounts (user_id, credits) values (p_user, p_free)
  on conflict (user_id) do nothing;
  if found then
    insert into sf_ledger (user_id, change, reason) values (p_user, p_free, 'free credits');
  end if;
  select credits into bal from sf_accounts where user_id = p_user;
  return bal;
end $$;

-- Takes credits for a job, all or nothing. Returns the new balance, or -1 if there aren't enough.
create or replace function public.sf_charge(p_user uuid, p_amount integer, p_job uuid, p_reason text)
returns integer language plpgsql security definer set search_path = public as $$
declare bal integer;
begin
  update sf_accounts set credits = credits - p_amount, updated_at = now()
   where user_id = p_user and credits >= p_amount
   returning credits into bal;
  if bal is null then return -1; end if;
  insert into sf_ledger (user_id, change, reason, job_id) values (p_user, -p_amount, p_reason, p_job);
  return bal;
end $$;

-- Gives credits back (failed job) or adds bought credits. Returns the new balance.
create or replace function public.sf_credit(p_user uuid, p_amount integer, p_job uuid, p_reason text)
returns integer language plpgsql security definer set search_path = public as $$
declare bal integer;
begin
  update sf_accounts set credits = credits + p_amount, updated_at = now()
   where user_id = p_user returning credits into bal;
  insert into sf_ledger (user_id, change, reason, job_id) values (p_user, p_amount, p_reason, p_job);
  return bal;
end $$;

revoke all on function public.sf_ensure_account(uuid, integer) from public, anon, authenticated;
revoke all on function public.sf_charge(uuid, integer, uuid, text) from public, anon, authenticated;
revoke all on function public.sf_credit(uuid, integer, uuid, text) from public, anon, authenticated;
