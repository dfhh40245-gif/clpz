-- CLPZ Supabase schema — migration 0006_refund_reference_idempotency.
--
-- Forward-only fix for ONE remaining replay-identity bug in 0005 (which is
-- already applied to production and therefore NOT edited): refund_credits()
-- treated replay identity as (user, amount, txn_type), so the same
-- idempotency key reused for a DIFFERENT refund/reference with the same
-- user and amount was incorrectly replayed instead of conflicting.
--
-- The fix extends the identity with the normalized logical reference,
-- using the EXACT expression stored in external_ref:
--     coalesce(nullif(p_reference, ''), p_reason)
-- Required behavior (executed in supabase/tests/canonical_credits.sql T18):
--   same key + same user + same amount + same reference → free replay
--   same key + different user | amount | reference → unique_violation
--
-- Same signature as 0005, so CREATE OR REPLACE suffices (no DROP, no data
-- touched, re-runnable). Revokes/grants restated for the replaced body.
--
-- Owner action: run this file in the Supabase SQL editor (after 0001–0005).
-- No website redeploy is required by this change (no route/signature
-- changes); no desktop rebuild is required.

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
    -- Replay identity is (user, amount, reference) using the EXACT stored
    -- expression below: the same key for a different refund/reference is a
    -- conflict, never a silent free replay for another reversal.
    select user_id, amount, txn_type, external_ref into v_existing
    from public.credit_transactions
    where idempotency_key = p_idempotency_key
    limit 1;
    if found then
        if v_existing.user_id = p_user_id
           and v_existing.amount = p_amount
           and v_existing.txn_type = 'refund'
           and v_existing.external_ref = coalesce(nullif(p_reference, ''), p_reason) then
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
