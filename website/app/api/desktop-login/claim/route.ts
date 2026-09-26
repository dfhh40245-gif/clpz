import { NextResponse } from "next/server";
import { createClient } from "@/lib/supabase/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { DEVICE_LINK_TTL_SECONDS, digest, sameOriginPost, validSecret } from "@/lib/cloud-device";

export async function POST(request: Request) {
  if (!sameOriginPost(request)) return NextResponse.json({ error: "Invalid origin" }, { status: 403 });
  let body: unknown;
  try { body = await request.json(); } catch { return NextResponse.json({ error: "Invalid request" }, { status: 400 }); }
  const state = (body as { state?: unknown })?.state;
  if (!validSecret(state)) return NextResponse.json({ error: "Invalid sign-in link" }, { status: 400 });
  try {
    const client = await createClient();
    const { data: { user }, error } = await client.auth.getUser();
    if (error || !user?.email) return NextResponse.json({ error: "Sign in required" }, { status: 401 });
    const admin = createSupabaseAdmin();
    const { error: upsertError } = await admin.from("desktop_login_links").upsert({
      state_hash: digest(state), email: user.email,
      expires_at: new Date(Date.now() + DEVICE_LINK_TTL_SECONDS * 2 * 1000).toISOString(),
      used_at: null,
    }, { onConflict: "state_hash" });
    if (upsertError) throw upsertError;
    return NextResponse.json({ ok: true, expires_in: DEVICE_LINK_TTL_SECONDS * 2 },
      { headers: { "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ error: "Sign-in handoff unavailable" }, { status: 503 });
  }
}
