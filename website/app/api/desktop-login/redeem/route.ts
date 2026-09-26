import { NextResponse } from "next/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { digest, validSecret } from "@/lib/cloud-device";

export async function POST(request: Request) {
  let body: unknown;
  try { body = await request.json(); } catch { return NextResponse.json({ error: "Invalid request" }, { status: 400 }); }
  const { state } = (body ?? {}) as { state?: unknown };
  if (!validSecret(state)) {
    return NextResponse.json({ error: "Sign-in link invalid or expired" }, { status: 401 });
  }
  try {
    const admin = createSupabaseAdmin();
    const { data: email, error } = await admin.rpc("redeem_desktop_login", {
      p_state_hash: digest(state as string),
    });
    if (error) throw error;
    if (!email || typeof email !== "string") {
      return NextResponse.json({ error: "Sign-in link invalid or expired" }, { status: 401 });
    }
    return NextResponse.json({
      issuer: new URL(request.url).origin, email,
    }, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ error: "Sign-in handoff unavailable" }, { status: 503 });
  }
}
