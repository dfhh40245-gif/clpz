-- Desktop login handoff contract, disposable local PostgreSQL only.
-- Requires 0001-0004. Mirrors cloud_device_identity.sql conventions:
-- run with psql against a disposable database, never production.
\set ON_ERROR_STOP on
-- The disposable fixture role lacks Supabase's built-in BYPASSRLS flag;
-- give it the same behavior for this local test.
alter role service_role bypassrls;
begin;
do $$
declare
    v_state text := repeat('b', 64);
    v_other text := repeat('d', 64);
    v_email text;
begin
    perform set_config('role', 'service_role', true);
    insert into public.desktop_login_links(state_hash, email, expires_at)
    values (v_state, 'owner@example.com', now() + interval '10 minutes');
    -- Wrong state burns nothing and returns null.
    v_email := public.redeem_desktop_login(v_other);
    if v_email is not null then raise exception 'wrong state accepted'; end if;
    -- Valid approval burns exactly once and returns the email.
    v_email := public.redeem_desktop_login(v_state);
    if v_email is distinct from 'owner@example.com' then raise exception 'valid link rejected'; end if;
    -- Replay after burn returns null.
    v_email := public.redeem_desktop_login(v_state);
    if v_email is not null then raise exception 'replayed link accepted'; end if;
    -- Expired approvals return null.
    insert into public.desktop_login_links(state_hash, email, expires_at)
    values (repeat('f', 64), 'owner@example.com', now() - interval '1 second');
    if public.redeem_desktop_login(repeat('f', 64)) is not null then
        raise exception 'expired link accepted';
    end if;
    -- Malformed hashes return null, never error.
    if public.redeem_desktop_login('not-a-hash') is not null then
        raise exception 'malformed state accepted';
    end if;
    -- Clients have no execute right on the service-only RPC.
    perform set_config('role', 'authenticated', true);
    begin
        perform public.redeem_desktop_login(v_state);
        raise exception 'client executed service-only RPC';
    exception when insufficient_privilege then
        -- expected: RLS posture holds
    end;
end $$;
rollback;
