import { NextResponse } from "next/server";
import { createClient } from "@/lib/supabase/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { sameOriginPost } from "@/lib/cloud-device";
import { DESKTOP_LOGIN_TTL_SECONDS, approveDesktopLogin, validState } from "@/lib/desktop-login";

export async function POST(request: Request) {
  if (!sameOriginPost(request)) return NextResponse.json({ error: "Invalid origin" }, { status: 403 });
  let body: unknown;
  try { body = await request.json(); } catch { return NextResponse.json({ error: "Invalid request" }, { status: 400 }); }
  const state = (body as { state?: unknown })?.state;
  if (!validState(state)) return NextResponse.json({ error: "Invalid sign-in link" }, { status: 400 });
  const client = await createClient();
  const { data: { user }, error } = await client.auth.getUser();
  if (error || !user?.email) return NextResponse.json({ error: "Sign in required" }, { status: 401 });
  const admin = createSupabaseAdmin();
  const result = await approveDesktopLogin(admin, state, user.email, user.id);
  if (!result.ok) {
    const status = result.error === "Sign in required" ? 401 : 503;
    return NextResponse.json({ error: result.error }, { status });
  }
  return NextResponse.json({ ok: true, expires_in: DESKTOP_LOGIN_TTL_SECONDS },
    { headers: { "Cache-Control": "no-store" } });
}
