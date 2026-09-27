import { NextResponse } from "next/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { digestState, newDesktopToken, validState } from "@/lib/desktop-login";

export async function POST(request: Request) {
  let body: unknown;
  try { body = await request.json(); } catch { return NextResponse.json({ error: "Invalid request" }, { status: 400 }); }
  const { state } = (body ?? {}) as { state?: unknown };
  if (!validState(state)) {
    return NextResponse.json({ error: "Sign-in link invalid or expired" }, { status: 401 });
  }
  try {
    // Token randomness comes from THIS trusted server (mirrors the cloud
    // device flow): the RPC only ever sees the hash, and the plaintext is
    // returned exactly once, on a successful burn.
    const deviceToken = newDesktopToken();
    const admin = createSupabaseAdmin();
    const { data: email, error } = await admin.rpc("redeem_desktop_login", {
      p_state_hash: digestState(state as string),
      p_token_hash: digestState(deviceToken),
    });
    if (error) throw error;
    if (!email || typeof email !== "string") {
      return NextResponse.json({ error: "Sign-in link invalid or expired" }, { status: 401 });
    }
    return NextResponse.json({
      issuer: new URL(request.url).origin, email, device_token: deviceToken,
    }, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ error: "Sign-in handoff unavailable" }, { status: 503 });
  }
}
