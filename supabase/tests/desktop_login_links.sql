-- Desktop login handoff contract, disposable local PostgreSQL only.
-- Requires 0001–0005 (0005 supersedes 0004's email-only redeem with the
-- burn-and-mint-token version). Run: psql -f supabase/tests/desktop_login_links.sql
\set ON_ERROR_STOP on
alter role service_role bypassrls;
begin;
do $$
declare
    v_user uuid;
    v_row record;
    v_visible integer;
begin
    insert into auth.users (email) values ('desk-a@test.local') returning id into v_user;
    perform set_config('role', 'service_role', true);
    insert into public.desktop_login_links(state_hash, email, user_id, expires_at)
    values (repeat('b', 64), 'desk-a@test.local', v_user, now() + interval '5 minutes');
    -- wrong state burns nothing
    select count(*) into v_visible from public.redeem_desktop_login(repeat('d', 64));
    if v_visible <> 0 then raise exception 'wrong state accepted'; end if;
    -- valid approval burns once and yields email + device token
    select * into v_row from public.redeem_desktop_login(repeat('b', 64));
    if v_row.email is distinct from 'desk-a@test.local' then raise exception 'valid link rejected'; end if;
    if v_row.device_token !~ '^[a-f0-9]{64}$' then raise exception 'device token malformed'; end if;
    -- replay rejected
    select count(*) into v_visible from public.redeem_desktop_login(repeat('b', 64));
    if v_visible <> 0 then raise exception 'replayed link accepted'; end if;
    -- service-only execution
    perform set_config('role', 'authenticated', true);
    begin
        perform public.redeem_desktop_login(repeat('b', 64));
        raise exception 'client executed service-only RPC';
    exception when insufficient_privilege then null;
    end;
end $$;
rollback;
