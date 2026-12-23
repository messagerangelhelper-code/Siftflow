-- Images live in a public storage bucket (links are long random paths); only the server uploads.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('siftflow', 'siftflow', true, 10485760, array['image/png', 'image/jpeg', 'image/webp'])
on conflict (id) do nothing;

-- A Stripe checkout can add credits only once.
alter table public.sf_ledger add column if not exists stripe_session text;
create unique index if not exists sf_ledger_stripe_session on public.sf_ledger (stripe_session) where stripe_session is not null;

-- Adds bought credits once per Stripe checkout. Returns the new balance, or -1 if already added.
create or replace function public.sf_add_purchase(p_user uuid, p_amount integer, p_session text)
returns integer language plpgsql security definer set search_path = public as $$
declare bal integer;
begin
  if exists (select 1 from sf_ledger where stripe_session = p_session) then return -1; end if;
  insert into sf_accounts (user_id, credits) values (p_user, 0) on conflict (user_id) do nothing;
  update sf_accounts set credits = credits + p_amount, updated_at = now()
   where user_id = p_user returning credits into bal;
  insert into sf_ledger (user_id, change, reason, stripe_session) values (p_user, p_amount, 'purchase', p_session);
  return bal;
end $$;
revoke all on function public.sf_add_purchase(uuid, integer, text) from public, anon, authenticated;
