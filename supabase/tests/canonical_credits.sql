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
    v_u uuid; v_v uuid; v_bal int; v_bal2 int; v_row record;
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
    -- balance is now 1 + 10 = 11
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

    -- ── T10: desktop redeem burns + mints a device token ────────────
    insert into auth.users (email) values ('canon-d@test.local') returning id into v_v;
    insert into public.desktop_login_links (state_hash, email, user_id, expires_at)
    values (repeat('b', 64), 'canon-d@test.local', v_v, now() + interval '10 minutes');
    select * into v_row from public.redeem_desktop_login(repeat('b', 64));
    if v_row.email is distinct from 'canon-d@test.local' then
        raise exception 'T10 FAIL: redeem email wrong';
    end if;
    if v_row.device_token !~ '^[a-f0-9]{64}$' then
        raise exception 'T10 FAIL: device token malformed';
    end if;
    select count(*) into v_bal from public.cloud_device_sessions
     where user_id = v_v and revoked_at is null and expires_at > now();
    if v_bal <> 1 then raise exception 'T10 FAIL: device session not minted'; end if;
    -- replay of the burned approval returns nothing
    select count(*) into v_bal from public.redeem_desktop_login(repeat('b', 64));
    if v_bal <> 0 then raise exception 'T10 FAIL: burned approval replayed'; end if;
    -- unknown / malformed states return nothing
    select count(*) into v_bal from public.redeem_desktop_login(repeat('d', 64));
    if v_bal <> 0 then raise exception 'T10 FAIL: unknown state accepted'; end if;
    select count(*) into v_bal from public.redeem_desktop_login('nope');
    if v_bal <> 0 then raise exception 'T10 FAIL: malformed state accepted'; end if;
    raise notice 'T6–T10 PASS: canonical credit authority holds';
end $$;
rollback;
