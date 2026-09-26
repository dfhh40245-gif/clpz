import { NextResponse } from "next/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { bearerToken, resolveDeviceUser } from "@/lib/desktop-auth";

const noStore = { "Cache-Control": "no-store" };

function validKey(value: unknown): value is string {
  return typeof value === "string" && /^[A-Za-z0-9_-]{8,128}$/.test(value);
}

/** Atomic canonical job charge. Same idempotency key + same payload replays
 * the balance; conflicts and insufficient funds fail WITHOUT spending.
 */
export async function POST(request: Request) {
  let body: unknown;
  try { body = await request.json(); } catch { return NextResponse.json({ error: "Invalid request" }, { status: 400 }); }
  const { idempotency_key, amount, reason } = (body ?? {}) as Record<string, unknown>;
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
  const { data: balance, error } = await admin.rpc("consume_credits", {
    p_user_id: resolved.user_id,
    p_amount: amount as number,
    p_idempotency_key: idempotency_key as string,
    p_reason: typeof reason === "string" ? reason.slice(0, 200) : "",
  });
  if (!error) return NextResponse.json({ ok: true, balance }, { headers: noStore });
  const message = `${error.message ?? ""} ${error.code ?? ""}`;
  if (/insufficient/i.test(message)) {
    return NextResponse.json({ error: "Not enough credits", balance: null }, { status: 402, headers: noStore });
  }
  if (/unique_violation|already used/i.test(message)) {
    return NextResponse.json({ error: "Duplicate charge refused" }, { status: 409, headers: noStore });
  }
  return NextResponse.json({ error: "Charge unavailable" }, { status: 503, headers: noStore });
}
