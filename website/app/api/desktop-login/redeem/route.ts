import { NextResponse } from "next/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { digestState, validState } from "@/lib/desktop-login";

export async function POST(request: Request) {
  let body: unknown;
  try { body = await request.json(); } catch { return NextResponse.json({ error: "Invalid request" }, { status: 400 }); }
  const { state } = (body ?? {}) as { state?: unknown };
  if (!validState(state)) {
    return NextResponse.json({ error: "Sign-in link invalid or expired" }, { status: 401 });
  }
  try {
    const admin = createSupabaseAdmin();
    const { data, error } = await admin.rpc("redeem_desktop_login", {
      p_state_hash: digestState(state as string),
    });
    if (error) throw error;
    const row = Array.isArray(data) ? data[0] : data;
    if (!row || typeof row.email !== "string" || typeof row.device_token !== "string") {
      return NextResponse.json({ error: "Sign-in link invalid or expired" }, { status: 401 });
    }
    return NextResponse.json({
      issuer: new URL(request.url).origin, email: row.email, device_token: row.device_token,
    }, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ error: "Sign-in handoff unavailable" }, { status: 503 });
  }
}
