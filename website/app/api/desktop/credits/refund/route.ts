import { NextResponse } from "next/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { bearerToken, resolveDeviceUser } from "@/lib/desktop-auth";

const noStore = { "Cache-Control": "no-store" };

function validKey(value: unknown): value is string {
  return typeof value === "string" && /^[A-Za-z0-9_-]{8,128}$/.test(value);
}

/** Idempotent canonical reversal (pipeline-failure refunds). Same key replays
 * the balance; a reused key with different terms is refused, never misapplied.
 */
export async function POST(request: Request) {
  let body: unknown;
  try { body = await request.json(); } catch { return NextResponse.json({ error: "Invalid request" }, { status: 400 }); }
  const { idempotency_key, amount, reason, reference } = (body ?? {}) as Record<string, unknown>;
  if (!validKey(idempotency_key) || !Number.isInteger(amount) || (amount as number) < 1 || (amount as number) > 1000) {
    return NextResponse.json({ error: "Invalid request" }, { status: 400 });
  }
  const admin = createSupabaseAdmin();
  const lookupSession = async (tokenHash: string) => {
    const { data } = await admin
      .from("cloud_device_sessions")
      .select("user_id,expires_at,revoked_at")
      .eq("token_hash", tokenHash)
      .maybeSingle();
    return data;
  };
  const resolved = await resolveDeviceUser(lookupSession, bearerToken(request));
  if (!resolved.ok) return NextResponse.json({ error: "Unauthorized" }, { status: 401, headers: noStore });
  const { data: balance, error } = await admin.rpc("refund_credits", {
    p_user_id: resolved.user_id,
    p_amount: amount as number,
    p_reason: typeof reason === "string" ? reason.slice(0, 200) : "",
    p_idempotency_key: idempotency_key as string,
    p_reference: typeof reference === "string" ? reference.slice(0, 200) : "",
  });
  if (!error) return NextResponse.json({ ok: true, balance }, { headers: noStore });
  if (/unique_violation|already used/i.test(`${error.message ?? ""} ${error.code ?? ""}`)) {
    return NextResponse.json({ error: "Duplicate refund refused" }, { status: 409, headers: noStore });
  }
  return NextResponse.json({ error: "Refund unavailable" }, { status: 503, headers: noStore });
}
