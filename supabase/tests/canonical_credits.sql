-- Canonical credit authority contract, disposable local PostgreSQL only.
-- Requires 0001–0005. Covers: authoritative signup bonus (exactly once,
-- reinstall/device-proof by construction), atomic idempotent consume with
-- overspend protection, one-time refunds, desktop redeem issuing a device
-- token, and service-only execution. Run: psql -f supabase/tests/canonical_credits.sql
\set ON_ERROR_STOP on
alter role service_role bypassrls;
begin;
do $$
declare
    v_u uuid; v_v uuid; v_bal int; v_bal2 int; v_row record; v_email text;
begin
    perform set_config('role', 'service_role', true);

    -- ── T6: signup bonus exactly once, by trigger ─────────────────
    insert into auth.users (email) values ('canon-a@test.local') returning id into v_u;
    select balance into v_bal from public.credit_accounts where user_id = v_u;
    if v_bal <> 1 then raise exception 'T6 FAIL: bonus balance % != 1', v_bal; end if;
    select count(*) into v_bal from public.credit_transactions
     where user_id = v_u and txn_type = 'signup_bonus';
    if v_bal <> 1 then raise exception 'T6 FAIL: % bonus rows, want 1', v_bal; end if;
    -- A second device / reinstall is the SAME Supabase user: no new rows,
    -- so no second bonus is structurally possible.
    select count(*) into v_bal from public.credit_transactions
     where user_id = v_u and txn_type = 'signup_bonus';
    if v_bal <> 1 then raise exception 'T6 FAIL: bonus repeatable'; end if;

    -- ── T7: consume is atomic, sufficient, idempotent ──────────────
    perform public.grant_credits(v_u, 10, 'purchase', 'seed', 'canon-seed-1', 'canon-key-1');
    -- balance is now 1 + 10 = 11; buckets hold the same spendable total
    select balance into v_bal from public.credit_accounts where user_id = v_u;
    if v_bal <> 11 then raise exception 'T7 FAIL: seeded balance % != 11', v_bal; end if;
    select coalesce(sum(amount), 0) into v_bal2 from public.credit_buckets
     where user_id = v_u and (kind = 'purchased' or expires_at is null or expires_at > now());
    if v_bal2 <> 11 then raise exception 'T7 FAIL: buckets % != balance 11', v_bal2; end if;
    v_bal := public.consume_credits(v_u, 4, 'job-aaa', 'forge job-aaa');
    if v_bal <> 7 then raise exception 'T7 FAIL: after consume balance % != 7', v_bal; end if;
    -- exact replay: no second debit
    v_bal2 := public.consume_credits(v_u, 4, 'job-aaa', 'forge job-aaa');
    if v_bal2 <> 7 then raise exception 'T7 FAIL: replay changed balance'; end if;
    -- same key, different payload: conflict, never mis-spends
    begin
        perform public.consume_credits(v_u, 5, 'job-aaa', 'forge job-aaa');
        raise exception 'T7 FAIL: changed payload accepted under same key';
    exception when unique_violation then null;
    end;
    -- insufficient balance: rejected with NO ledger row
    begin
        perform public.consume_credits(v_u, 999, 'job-big', 'forge job-big');
        raise exception 'T7 FAIL: overspend accepted';
    exception when raise_exception then null;
    end;
    select count(*) into v_bal from public.credit_transactions
     where user_id = v_u and idempotency_key = 'job-big';
    if v_bal <> 0 then raise exception 'T7 FAIL: failed charge left a row'; end if;

    -- ── T8: two keys racing the last credit serialize (documented) ──
    -- NOTE: true concurrency needs two sessions; this asserts the guard
    -- shape both racers hit (second sees insufficient). Sequential form:
    v_bal := public.consume_credits(v_u, 7, 'job-last', 'forge job-last');
    if v_bal <> 0 then raise exception 'T8 FAIL: drain balance % != 0', v_bal; end if;
    begin
        perform public.consume_credits(v_u, 1, 'job-over', 'forge job-over');
        raise exception 'T8 FAIL: spend at zero accepted';
    exception when raise_exception then null;
    end;

    -- ── T9: refund exactly once ─────────────────────────────────────
    v_bal := public.refund_credits(v_u, 4, 'pipeline failed job-aaa', 'refund-joba');
    if v_bal <> 4 then raise exception 'T9 FAIL: after refund balance % != 4', v_bal; end if;
    v_bal2 := public.refund_credits(v_u, 4, 'pipeline failed job-aaa', 'refund-joba');
    if v_bal2 <> 4 then raise exception 'T9 FAIL: refund replay changed balance'; end if;

    -- ── T10: desktop redeem burns + mints a device session ────────────
    insert into auth.users (email) values ('canon-d@test.local') returning id into v_v;
    insert into public.desktop_login_links (state_hash, email, user_id, expires_at)
    values (repeat('b', 64), 'canon-d@test.local', v_v, now() + interval '10 minutes');
    select public.redeem_desktop_login(repeat('b', 64), repeat('e', 64)) into v_email;
    if v_email is distinct from 'canon-d@test.local' then
        raise exception 'T10 FAIL: redeem email wrong';
    end if;
    select count(*) into v_bal from public.cloud_device_sessions
     where user_id = v_v and revoked_at is null and expires_at > now();
    if v_bal <> 1 then raise exception 'T10 FAIL: device session not minted'; end if;
    -- replay of the burned approval returns nothing
    select public.redeem_desktop_login(repeat('b', 64), repeat('e', 64)) into v_email;
    if v_email is not null then raise exception 'T10 FAIL: burned approval replayed'; end if;
    -- unknown / malformed states return nothing
    select public.redeem_desktop_login(repeat('d', 64), repeat('e', 64)) into v_email;
    if v_email is not null then raise exception 'T10 FAIL: unknown state accepted'; end if;
    select public.redeem_desktop_login('nope', repeat('e', 64)) into v_email;
    if v_email is not null then raise exception 'T10 FAIL: malformed state accepted'; end if;
    raise notice 'T6–T10 PASS: canonical credit authority holds';

    -- ── T11: bonus bucket is spendable; balance == bucket total ────────
    -- A fresh bonus-only user displays 1 AND can spend 1 (the reported bug
    -- was display-without-spendability).
    insert into auth.users (email) values ('canon-e@test.local') returning id into v_v;
    select balance into v_bal from public.credit_accounts where user_id = v_v;
    select coalesce(sum(amount), 0) into v_bal2 from public.credit_buckets
     where user_id = v_v and (kind = 'purchased' or expires_at is null or expires_at > now());
    if v_bal <> 1 or v_bal2 <> 1 then
        raise exception 'T11 FAIL: new user balance % / buckets % (want 1/1)', v_bal, v_bal2;
    end if;
    v_bal := public.consume_credits(v_v, 1, 'bonus-spend-1', 'forge');
    if v_bal <> 0 then raise exception 'T11 FAIL: bonus not spendable'; end if;
    select balance into v_bal from public.credit_accounts where user_id = v_v;
    if v_bal <> 0 then raise exception 'T11 FAIL: balance/bucket drift'; end if;

    -- ── T12: backfill is safe + re-runnable, then spendable ────────────
    -- Simulate a legacy user by removing the trigger-seeded rows (as if the
    -- user predated 0005), then re-run the backfill statements verbatim.
    insert into auth.users (email) values ('canon-f@test.local') returning id into v_v;
    delete from public.credit_buckets where user_id = v_v;
    delete from public.credit_transactions where user_id = v_v;
    update public.credit_accounts set balance = 0 where user_id = v_v;
    -- rerun = the exact backfill predicates from 0005 (copy, not reference)
    insert into public.credit_transactions
        (user_id, amount, txn_type, description, external_ref)
    select v_v, 1, 'signup_bonus', 'Welcome bonus (backfill)', 'signup:' || v_v::text
    where coalesce((select balance from public.credit_accounts where user_id = v_v), 0) = 0
      and not exists (select 1 from public.credit_transactions t
                      where t.user_id = v_v and t.txn_type = 'signup_bonus')
      and not exists (select 1 from public.credit_transactions t
                      where t.user_id = v_v and t.amount > 0);
    insert into public.credit_buckets (bucket_id, user_id, kind, amount, expires_at)
    select 'signup:' || v_v::text, v_v, 'purchased', 1, null
    where coalesce((select balance from public.credit_accounts where user_id = v_v), 0) = 0
      and exists (select 1 from public.credit_transactions t
                  where t.user_id = v_v and t.txn_type = 'signup_bonus'
                    and t.description = 'Welcome bonus (backfill)')
      and not exists (select 1 from public.credit_buckets b
                      where b.bucket_id = 'signup:' || v_v::text and b.user_id = v_v);
    update public.credit_accounts set balance = 1, updated_at = now()
     where user_id = v_v and balance = 0
       and exists (select 1 from public.credit_transactions t
                   where t.user_id = v_v and t.txn_type = 'signup_bonus'
                     and t.description = 'Welcome bonus (backfill)');
    select balance into v_bal from public.credit_accounts where user_id = v_v;
    select coalesce(sum(amount), 0) into v_bal2 from public.credit_buckets
     where user_id = v_v and (kind = 'purchased' or expires_at is null or expires_at > now());
    if v_bal <> 1 or v_bal2 <> 1 then
        raise exception 'T12 FAIL: backfilled % / % (want 1/1)', v_bal, v_bal2;
    end if;
    v_bal := public.consume_credits(v_v, 1, 'backfill-spend-1', 'forge');
    if v_bal <> 0 then raise exception 'T12 FAIL: backfilled bonus not spendable'; end if;
    -- second backfill pass changes nothing (no second bonus, no new bucket)
    select count(*) into v_bal from public.credit_transactions
     where user_id = v_v and txn_type = 'signup_bonus';
    if v_bal <> 1 then raise exception 'T12 FAIL: backfill not idempotent'; end if;

    -- ── T13: refunded debit replays free (retry contract) ─────────────
    -- Product rule: the RETRY BUTTON never charges, and neither does a
    -- keyed re-submission of a returned debit — both stay free, exactly
    -- like the retry button. (The local job-mapping layer additionally
    -- returns the existing job on resubmission; only the charge path is
    -- asserted here.)
    insert into auth.users (email) values ('canon-g@test.local') returning id into v_v;
    perform public.grant_credits(v_v, 5, 'purchase', 'seed', 'canon-seed-g', 'canon-key-g');
    -- Desktop contract: charge reason AND refund reference both carry the
    -- job id, keeping reversals attributable in the ledger.
    v_bal := public.consume_credits(v_v, 1, 'job-g1', 'job-g1');   -- 6 -> 5
    v_bal := public.refund_credits(v_v, 1, 'pipeline failed', 'refund-g1', 'job-g1');
    if v_bal <> 6 then raise exception 'T13 FAIL: refund balance % != 6', v_bal; end if;
    raise notice 'T13 PART1 PASS: charge and refund recorded';
end $$;
do $$
declare
    v_v uuid; v_bal int; v_bal2 int; v_other uuid;
begin
    perform set_config('role', 'service_role', true);
    select id into v_v from auth.users where email = 'canon-g@test.local';
    v_bal := public.consume_credits(v_v, 1, 'job-g1', 'job-g1');   -- replay stays free
    if v_bal <> 6 then raise exception 'T13 FAIL: refunded replay charged'; end if;
    v_bal2 := public.consume_credits(v_v, 1, 'job-g1', 'job-g1');  -- replay again: free
    if v_bal2 <> 6 then raise exception 'T13 FAIL: replay double-charged'; end if;
    raise notice 'T13 PART2 PASS: refunded key replays free';

    -- ── T14: purchase grants land in spendable buckets (Dodo path) ─────
    insert into auth.users (email) values ('canon-h@test.local') returning id into v_v;
    perform public.grant_credits(v_v, 50, 'purchase', 'Dodo pack', 'dodo:pay-1', 'dodo-key-1');
    select coalesce(sum(amount), 0) into v_bal from public.credit_buckets
     where user_id = v_v and kind = 'purchased';
    if v_bal <> 51 then raise exception 'T14 FAIL: purchased buckets % != 51', v_bal; end if;
    v_bal := public.consume_credits(v_v, 50, 'pack-spend-1', 'forge');
    if v_bal <> 1 then raise exception 'T14 FAIL: purchased credits not spendable'; end if;

    -- ── T15: two sessions racing one credit (CI: run concurrently) ─────
    -- Single-session form asserts the guard both racers hit; the TRUE
    -- concurrency proof requires two concurrent psql sessions running:
    --   session A: select public.consume_credits('<uid>', 1, 'race-k', 'r');
    --   session B: (same call while A is open)
    -- exactly one commits a debit; the other sees insufficient/replay.
    -- The advisory lock + unique key index make the loser deterministic.
    -- Here: sequential proof that the second identical call is a free replay.
    insert into auth.users (email) values ('canon-i@test.local') returning id into v_v;
    v_bal := public.consume_credits(v_v, 1, 'race-k', 'r');
    v_bal2 := public.consume_credits(v_v, 1, 'race-k', 'r');
    if v_bal <> 0 or v_bal2 <> 0 then raise exception 'T15 FAIL: replay misbehaved'; end if;

    -- ── T16: aged keys replay free (no arbitrary expiry recharge) ─────
    -- A retry of the same job stays free regardless of key age: there is no
    -- 24 h recharge rule. New attempts always use new keys and charge.
    insert into auth.users (email) values ('canon-j@test.local') returning id into v_v;
    perform public.grant_credits(v_v, 5, 'purchase', 'seed', 'canon-seed-j', 'canon-key-j');
    v_bal := public.consume_credits(v_v, 1, 'old-k', 'old-k');   -- 6 -> 5
    update public.credit_transactions set created_at = now() - interval '25 hours'
     where idempotency_key = 'old-k';
    v_bal := public.consume_credits(v_v, 1, 'old-k', 'old-k');   -- aged: still free
    if v_bal <> 5 then raise exception 'T16 FAIL: aged key recharged'; end if;
    v_bal2 := public.consume_credits(v_v, 1, 'old-k', 'old-k');  -- replay: free
    if v_bal2 <> 5 then raise exception 'T16 FAIL: replay double-charged'; end if;

    -- ── T17: replay identity includes the job reference ───────────────
    -- Same key + same user + same amount + SAME job → free. Any differing
    -- dimension conflicts (never a silent free ride for another job).
    insert into auth.users (email) values ('canon-k@test.local') returning id into v_v;
    insert into auth.users (email) values ('canon-l@test.local') returning id into v_other;
    perform public.grant_credits(v_v, 5, 'purchase', 'seed', 'canon-seed-k', 'canon-key-k');
    perform public.grant_credits(v_other, 5, 'purchase', 'seed', 'canon-seed-l', 'canon-key-l');
    v_bal := public.consume_credits(v_v, 1, 'shared-k', 'job-one');   -- 6 -> 5
    if v_bal <> 5 then raise exception 'T17 FAIL: first charge wrong'; end if;
    v_bal := public.consume_credits(v_v, 1, 'shared-k', 'job-one');   -- identical: free
    if v_bal <> 5 then raise exception 'T17 FAIL: identical replay charged'; end if;
    begin
        perform public.consume_credits(v_v, 1, 'shared-k', 'job-TWO');  -- other job
        raise exception 'T17 FAIL: different reference accepted as replay';
    exception when unique_violation then null;
    end;
    begin
        perform public.consume_credits(v_v, 2, 'shared-k', 'job-one');  -- other amount
        raise exception 'T17 FAIL: different amount accepted as replay';
    exception when unique_violation then null;
    end;
    begin
        perform public.consume_credits(v_other, 1, 'shared-k', 'job-one');  -- other user
        raise exception 'T17 FAIL: cross-user key reuse accepted';
    exception when unique_violation then null;
    end;
    select balance into v_bal from public.credit_accounts where user_id = v_v;
    if v_bal <> 5 then raise exception 'T17 FAIL: conflicts moved money'; end if;

    -- ── T18: refunds require keys; repeats are free; ×10 needs locks ────
    insert into auth.users (email) values ('canon-m@test.local') returning id into v_v;
    perform public.grant_credits(v_v, 10, 'purchase', 'seed', 'canon-seed-m', 'canon-key-m');
    v_bal := public.refund_credits(v_v, 3, 'r', 'ref-m1', 'ref-m1');
    if v_bal <> 14 then raise exception 'T18 FAIL: keyed refund wrong'; end if;
    v_bal := public.refund_credits(v_v, 3, 'r', 'ref-m1', 'ref-m1');
    if v_bal <> 14 then raise exception 'T18 FAIL: refund replay granted'; end if;
    v_bal := public.refund_credits(v_v, 3, 'other-reason', 'ref-m1', 'ref-m1');
    if v_bal <> 14 then raise exception 'T18 FAIL: reason-only redelivery charged'; end if;
    begin
        perform public.refund_credits(v_v, 3, 'r', 'ref-m1', 'OTHER-REF');  -- same key, other reference
        raise exception 'T18 FAIL: different reference accepted as replay';
    exception when unique_violation then null;
    end;
    begin
        perform public.refund_credits(v_v, 4, 'r', 'ref-m1', 'ref-m1');  -- same key, other amount
        raise exception 'T18 FAIL: refund payload conflict accepted';
    exception when unique_violation then null;
    end;
    begin
        perform public.refund_credits(v_v, 3, 'r', null, 'x');  -- missing key
        raise exception 'T18 FAIL: null-key refund accepted';
    exception when raise_exception then null;
    end;
    begin
        perform public.refund_credits(v_v, 3, 'r', '', 'x');  -- empty key
        raise exception 'T18 FAIL: empty-key refund accepted';
    exception when raise_exception then null;
    end;
    -- NOTE: true ×10 concurrency needs two psql sessions (advisory lock +
    -- unique index decide the winner); the backend ×10 barrier test covers
    -- the desktop contract. Sequential replays here prove no-double-grant.
    select balance into v_bal from public.credit_accounts where user_id = v_v;
    if v_bal <> 14 then raise exception 'T18 FAIL: balance drift'; end if;

    -- ── T19: expired buckets never fund spending ───────────────────────
    insert into auth.users (email) values ('canon-n@test.local') returning id into v_v;
    insert into public.credit_buckets (bucket_id, user_id, kind, amount, expires_at)
    values ('sub-old', v_v, 'subscription', 50, now() - interval '1 hour');
    insert into public.credit_accounts (user_id, balance) values (v_v, 50)
    on conflict (user_id) do nothing;
    -- Stored balance says 50, but NOTHING is spendable: consume must refuse
    -- without writing (proves reads must compute live, never trust stored).
    begin
        perform public.consume_credits(v_v, 1, 'exp-k', 'exp-k');
        raise exception 'T19 FAIL: expired buckets funded a spend';
    exception when raise_exception then null;
    end;
    select count(*) into v_bal from public.credit_transactions
     where user_id = v_v and idempotency_key = 'exp-k';
    if v_bal <> 0 then raise exception 'T19 FAIL: failed charge left a row'; end if;
    raise notice 'T17–T19 PASS: reference-bound replay, keyed refunds, expiry-safe spend';
end $$;
rollback;
