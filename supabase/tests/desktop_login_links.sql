-- Desktop login handoff contract, disposable local PostgreSQL only.
-- Requires 0001–0005 (0005 supersedes 0004's email-only redeem: the burn
-- stays atomic, the device token is minted by the trusted website server
-- and passed in as a hash). Run: psql -f supabase/tests/desktop_login_links.sql
\set ON_ERROR_STOP on
alter role service_role bypassrls;
begin;
do $$
declare
    v_user uuid;
    v_email text;
    v_tok text := repeat('e', 64);
    v_visible integer;
begin
    insert into auth.users (email) values ('desk-a@test.local') returning id into v_user;
    perform set_config('role', 'service_role', true);
    insert into public.desktop_login_links(state_hash, email, user_id, expires_at)
    values (repeat('b', 64), 'desk-a@test.local', v_user, now() + interval '5 minutes');
    -- wrong state burns nothing
    select public.redeem_desktop_login(repeat('d', 64), v_tok) into v_email;
    if v_email is not null then raise exception 'wrong state accepted'; end if;
    -- malformed token hash burns nothing
    select public.redeem_desktop_login(repeat('b', 64), 'nope') into v_email;
    if v_email is not null then raise exception 'malformed token accepted'; end if;
    -- valid approval burns once, yields the email, and mints one session
    select public.redeem_desktop_login(repeat('b', 64), v_tok) into v_email;
    if v_email is distinct from 'desk-a@test.local' then raise exception 'valid link rejected'; end if;
    select count(*) into v_visible from public.cloud_device_sessions
     where user_id = v_user and revoked_at is null and expires_at > now();
    if v_visible <> 1 then raise exception 'device session not minted'; end if;
    -- replay rejected
    select public.redeem_desktop_login(repeat('b', 64), v_tok) into v_email;
    if v_email is not null then raise exception 'replayed link accepted'; end if;
    -- service-only execution
    perform set_config('role', 'authenticated', true);
    begin
        perform public.redeem_desktop_login(repeat('b', 64), v_tok);
        raise exception 'client executed service-only RPC';
    exception when insufficient_privilege then null;
    end;
end $$;
rollback;
