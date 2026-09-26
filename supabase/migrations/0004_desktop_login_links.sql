-- Desktop login handoff: website approval for a desktop-minted state.
-- Apply after 0003. The logged-out desktop mints an opaque pending state
-- locally and opens <site>/account?desktop_link=<state>; the authenticated
-- website user approves it here. The desktop backend then burns the approval
-- server-to-server (POST /api/desktop-login/redeem) and mints its LOCAL
-- session. The state identifies the attempt only and never grants access.
-- Only the website service role may read or write these rows.
create table if not exists public.desktop_login_links (
    state_hash text primary key check (state_hash ~ '^[a-f0-9]{64}$'),
    email text not null check (char_length(email) between 3 and 254),
    expires_at timestamptz not null,
    used_at timestamptz,
    created_at timestamptz not null default now()
);
create index if not exists desktop_login_links_expiry on public.desktop_login_links(expires_at);
alter table public.desktop_login_links enable row level security;
revoke all on public.desktop_login_links from public, anon, authenticated;
grant select, insert, update, delete on public.desktop_login_links to service_role;

-- One transaction burns an approved, unexpired, unused state and returns the
-- approved email. Unknown/expired/replayed states update zero rows (null).
create or replace function public.redeem_desktop_login(p_state_hash text)
returns text
language plpgsql security definer set search_path = ''
as $$
declare v_email text;
begin
    if p_state_hash !~ '^[a-f0-9]{64}$' then
        return null;
    end if;
    update public.desktop_login_links
       set used_at = now()
     where state_hash = p_state_hash
       and used_at is null and expires_at > now()
    returning email into v_email;
    return v_email;
end $$;
revoke execute on function public.redeem_desktop_login(text)
    from public, anon, authenticated;
grant execute on function public.redeem_desktop_login(text)
    to service_role;
