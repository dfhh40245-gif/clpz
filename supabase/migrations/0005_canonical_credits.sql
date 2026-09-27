-- CLPZ Supabase schema — migration 0005_canonical_credits.
--
-- Makes Supabase the canonical account/credit authority shared by website
-- AND desktop (single balance per user). Forward-only; never edits 0001–0004.
-- Idempotent by construction (IF NOT EXISTS / OR REPLACE / NOT EXISTS
-- guards) so partial application converges on re-run.
--
-- What this changes and why:
--  1. Signup bonus becomes authoritative (was: trigger seeded 0 while the
--     desktop granted a separate local 1 → split brain). New accounts seed
--     balance 1 with an auditable `signup_bonus` ledger row, exactly once
--     (trigger fires once per auth.users row; reinstalls/new devices reuse
--     the same Supabase user, so no repeat is possible).
--  2. Backfill (documented conservative rule): users who never received ANY
--     positive grant and sit at balance 0 get the inaugural +1 with a
--     `signup_bonus` row. Anyone with a positive txn, a nonzero balance, or
--     an existing bonus row is untouched. Re-runnable with zero effect.
--  3. consume_credits(): atomic idempotent job charge (per-user advisory
--     lock → no overspend under concurrency; same-key replay returns the
--     balance; same-key/different-payload raises unique_violation;
--     insufficient balance raises before any write).
--  4. refund_credits(): atomic idempotent reversal (pipeline-failure refunds
--     and Dodo reversals share it; same-key replay is a no-op).
--  5. Desktop login links carry user_id; redeem_desktop_login atomically
--     burns the approval AND mints a 30-day device session, returning
--     (email, device_token). The desktop presents the token (Bearer) to the
--     trusted desktop APIs — no Supabase tokens, no service keys leave the
--     server, and the local SQLite balance is no longer authoritative.
--
-- Owner action: run this file in the Supabase SQL editor (after 0001–0004),
-- then redeploy the website.

-- ── 1. Authoritative signup bonus ─────────────────────────────────────
-- Canonical inaugural bonus: balance 1 + auditable ledger row + EXACTLY ONE
-- spendable bucket. The bucket is load-bearing: all spending (0002
-- spend_credits and §3 consume_credits below) sums credit_buckets, so a
-- bonus without a bucket would display 1 but spend 0. Kind is `purchased`
-- (never expires, matching the local bonus it replaces). The deterministic
-- bucket id makes even a hypothetical trigger refire converge.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer set search_path = public
as $$
begin
    insert into public.profiles (id, email, display_name)
    values (new.id, new.email, coalesce(new.raw_user_meta_data->>'display_name', ''))
    on conflict (id) do nothing;
    insert into public.credit_accounts (user_id, balance)
    values (new.id, 1)
    on conflict (user_id) do nothing;
    insert into public.credit_transactions
        (user_id, amount, txn_type, description, external_ref)
    values
        (new.id, 1, 'signup_bonus', 'Welcome bonus', 'signup:' || new.id::text)
    on conflict do nothing;
    insert into public.credit_buckets (bucket_id, user_id, kind, amount, expires_at)
    values ('signup:' || new.id::text, new.id, 'purchased', 1, null)
    on conflict (bucket_id, user_id) do nothing;
    return new;
end;
$$;

-- ── 2. Conservative backfill (documented rule, re-runnable) ───────────
-- Only users with (a) no signup_bonus row, (b) no positive-amount row, (c) a
-- zero/missing balance, AND (d) no signup bucket receive the inaugural +1
-- with ledger row + spendable bucket. Everyone else is untouched — never
-- copy arbitrary state, never double-grant. Every guard below also makes
-- re-runs no-ops.
insert into public.credit_accounts (user_id, balance)
select u.id, 0 from auth.users u
left join public.credit_accounts a on a.user_id = u.id
where a.user_id is null
on conflict (user_id) do nothing;

insert into public.credit_transactions
    (user_id, amount, txn_type, description, external_ref)
select u.id, 1, 'signup_bonus', 'Welcome bonus (backfill)', 'signup:' || u.id::text
from auth.users u
join public.credit_accounts a on a.user_id = u.id
where coalesce(a.balance, 0) = 0
  and not exists (
      select 1 from public.credit_transactions t
      where t.user_id = u.id and t.txn_type = 'signup_bonus')
  and not exists (
      select 1 from public.credit_transactions t
      where t.user_id = u.id and t.amount > 0);

insert into public.credit_buckets (bucket_id, user_id, kind, amount, expires_at)
select 'signup:' || u.id::text, u.id, 'purchased', 1, null
from auth.users u
join public.credit_accounts a on a.user_id = u.id
where coalesce(a.balance, 0) = 0
  and exists (
      select 1 from public.credit_transactions t
      where t.user_id = u.id and t.txn_type = 'signup_bonus'
        and t.description = 'Welcome bonus (backfill)')
  and not exists (
      select 1 from public.credit_buckets b
      where b.bucket_id = 'signup:' || u.id::text and b.user_id = u.id);

update public.credit_accounts a
   set balance = 1, updated_at = now()
  from public.credit_transactions t
 where t.user_id = a.user_id
   and t.txn_type = 'signup_bonus'
   and t.description = 'Welcome bonus (backfill)'
   and a.balance = 0;

-- ── 3. Atomic idempotent job charge ───────────────────────────────────
-- Product contract (also stated in HANDOFF): the RETRY BUTTON never calls
-- this function (free by construction — retries re-queue without charging).
-- For keyed re-submissions: same key + same terms replays free (double-
-- submit protection — a retried job never pays twice); same key +
-- different terms conflicts (unique_violation, mapped to 409); insufficient
-- funds fail before any write. Refunds do NOT void keys and keys do NOT
-- expire: a returned debit retried under the same key stays free, exactly
-- like the retry button. New attempts always use new keys and charge
-- normally. The money-safe direction throughout: replays can never debit,
-- conflicts can never misapply, failures never write.
--
-- Replay identity is (user, amount, job reference): the desktop always
-- passes the stable job id as BOTH the idempotency key scope note and the
-- reason, which is stored as the spend's external_ref. The same key reused
-- for a DIFFERENT job/reference is a conflict, never a free ride — without
-- the reference check, an accidental key reuse across two 1-credit jobs
-- would silently comp the second one.
create or replace function public.consume_credits(
    p_user_id uuid,
    p_amount integer,
    p_idempotency_key text,
    p_reason text default ''
)
returns integer
language plpgsql
security definer set search_path = public
as $$
declare
    v_balance integer;
    v_existing record;
    v_bucket record;
    v_remaining integer;
    v_total integer;
begin
    if p_amount is null or p_amount <= 0 then
        raise exception 'spend amount must be positive';
    end if;
    if p_idempotency_key is null or p_idempotency_key = '' then
        raise exception 'idempotency key is required';
    end if;

    -- Serialize all spending per user: concurrent job starts (same or
    -- different keys) cannot jointly overspend.
    perform pg_advisory_xact_lock(hashtext('consume:' || p_user_id::text));

    -- Same-key replay: identical payload → current balance, no second debit.
    -- Same key with different terms is always a conflict, never misapplied.
    select user_id, amount, txn_type, external_ref into v_existing
    from public.credit_transactions
    where idempotency_key = p_idempotency_key
    limit 1;
    if found then
        if v_existing.user_id = p_user_id
           and v_existing.amount = -p_amount
           and v_existing.txn_type = 'spend'
           and v_existing.external_ref = p_reason then
            select balance into v_balance
            from public.credit_accounts where user_id = p_user_id;
            return coalesce(v_balance, 0);
        end if;
        raise exception 'idempotency key % already used with a different payload', p_idempotency_key
              using errcode = 'unique_violation';
    end if;

    -- Sufficiency is checked BEFORE any write (failed attempts leave no rows).
    select coalesce(sum(amount), 0) into v_total
    from public.credit_buckets
    where user_id = p_user_id
      and (kind = 'purchased' or expires_at is null or expires_at > now());
    if v_total < p_amount then
        raise exception 'insufficient credits (% available, % requested)', v_total, p_amount;
    end if;

    -- Reserve the key first: a concurrent duplicate fails on the unique
    -- index instead of double-spending.
    insert into public.credit_transactions
        (user_id, amount, txn_type, description, external_ref, idempotency_key)
    values
        (p_user_id, -p_amount, 'spend', p_reason, p_reason, p_idempotency_key);

    -- Defined spend order: soonest-expiring subscription credits first,
    -- then purchased FIFO (mirrors spend_credits).
    v_remaining := p_amount;
    for v_bucket in
        select bucket_id, amount
        from public.credit_buckets
        where user_id = p_user_id
          and (kind = 'purchased' or expires_at is null or expires_at > now())
          and amount > 0
        order by (kind = 'subscription') desc, expires_at nulls last, created_at
        for update
    loop
        exit when v_remaining <= 0;
        update public.credit_buckets
           set amount = amount - least(v_bucket.amount, v_remaining)
         where bucket_id = v_bucket.bucket_id and user_id = p_user_id;
        v_remaining := v_remaining - least(v_bucket.amount, v_remaining);
    end loop;

    update public.credit_accounts
       set balance = (select coalesce(sum(amount), 0) from public.credit_buckets
                      where user_id = p_user_id
                        and (kind = 'purchased' or expires_at is null or expires_at > now())),
           updated_at = now()
     where user_id = p_user_id
    returning balance into v_balance;

    return coalesce(v_balance, 0);
end;
$$;

revoke execute on function public.consume_credits(uuid, integer, text, text)
    from anon, authenticated, public;
grant execute on function public.consume_credits(uuid, integer, text, text)
    to service_role;

-- ── 4. Atomic idempotent reversal (failure refunds, Dodo reversals) ────
-- p_reference records which debit is being reversed (normally the job id)
-- for audit; same-key refund replays are free no-ops via the guard below.
-- The idempotency key is REQUIRED (never null/empty): an unkeyed reversal
-- would grant on every call, so the function refuses instead of minting.
create or replace function public.refund_credits(
    p_user_id uuid,
    p_amount integer,
    p_reason text default '',
    p_idempotency_key text default null,
    p_reference text default ''
)
returns integer
language plpgsql
security definer set search_path = public
as $$
declare
    v_balance integer;
    v_existing record;
begin
    if p_amount is null or p_amount <= 0 then
        raise exception 'refund amount must be positive';
    end if;
    if p_idempotency_key is null or p_idempotency_key = '' then
        raise exception 'refund requires an idempotency key';
    end if;

    perform pg_advisory_xact_lock(hashtext(p_idempotency_key));
    select user_id, amount, txn_type into v_existing
    from public.credit_transactions
    where idempotency_key = p_idempotency_key
    limit 1;
    if found then
        if v_existing.user_id = p_user_id
           and v_existing.amount = p_amount
           and v_existing.txn_type = 'refund' then
            select balance into v_balance
            from public.credit_accounts where user_id = p_user_id;
            return coalesce(v_balance, 0);
        end if;
        raise exception 'idempotency key % already used with a different payload', p_idempotency_key
              using errcode = 'unique_violation';
    end if;

    insert into public.credit_transactions
        (user_id, amount, txn_type, description, external_ref, idempotency_key)
    values
        (p_user_id, p_amount, 'refund', p_reason,
         coalesce(nullif(p_reference, ''), p_reason), p_idempotency_key);

    -- Reversals restore purchased (never-expiring) credit so bucket totals
    -- and the legacy balance stay consistent. The bucket id reuses the
    -- idempotency key: a concurrent duplicate fails on the unique index
    -- instead of double-restoring.
    insert into public.credit_buckets (bucket_id, user_id, kind, amount, expires_at)
    values (p_idempotency_key, p_user_id, 'purchased', p_amount, null)
    on conflict (bucket_id, user_id) do nothing;

    update public.credit_accounts
       set balance = (select coalesce(sum(amount), 0) from public.credit_buckets
                      where user_id = p_user_id
                        and (kind = 'purchased' or expires_at is null or expires_at > now())),
           updated_at = now()
     where user_id = p_user_id
    returning balance into v_balance;
    if not found then
        insert into public.credit_accounts (user_id, balance)
        values (p_user_id, p_amount)
        returning balance into v_balance;
    end if;

    return coalesce(v_balance, 0);
end;
$$;

revoke execute on function public.refund_credits(uuid, integer, text, text, text)
    from anon, authenticated, public;
grant execute on function public.refund_credits(uuid, integer, text, text, text)
    to service_role;

-- ── 5. Desktop approval carries the owner; redeem burns atomically ──
-- Follows the 0003 precedent exactly: randomness is generated by the
-- TRUSTED WEBSITE SERVER (which returns the plaintext token to the
-- desktop), never inside SECURITY DEFINER SQL — server-side pgcrypto
-- placement varies by platform, while the RPC stays portable. The burn +
-- session insert remain one atomic statement: a crash between them is
-- impossible, and the plaintext token is only ever returned on success.
alter table public.desktop_login_links
    add column if not exists user_id uuid references auth.users(id) on delete cascade;

drop function if exists public.redeem_desktop_login(text);

create function public.redeem_desktop_login(p_state_hash text, p_token_hash text)
returns text
language plpgsql
security definer set search_path = ''
as $$
declare
    v_email text;
    v_user_id uuid;
begin
    if p_state_hash !~ '^[a-f0-9]{64}$'
       or p_token_hash !~ '^[a-f0-9]{64}$' then
        return null;
    end if;
    update public.desktop_login_links
       set used_at = now()
     where state_hash = p_state_hash
       and used_at is null and expires_at > now()
    returning desktop_login_links.email, desktop_login_links.user_id
         into v_email, v_user_id;
    if v_email is null or v_user_id is null then
        return null;
    end if;
    insert into public.cloud_device_sessions(token_hash, user_id, expires_at)
    values (p_token_hash, v_user_id, now() + interval '30 days');
    return v_email;
end;
$$;

revoke execute on function public.redeem_desktop_login(text, text)
    from public, anon, authenticated;
grant execute on function public.redeem_desktop_login(text, text)
    to service_role;
