import { NextResponse } from "next/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { bearerToken, resolveDeviceUser } from "@/lib/desktop-auth";

const noStore = { "Cache-Control": "no-store" };

/** Charge proof for rollback decisions: whether a spend txn with this
 * idempotency key committed. Only proven debits are refunded; anything
 * else heals via idempotent retry (same key replays without charging).
 */
export async function GET(request: Request) {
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
  const key = new URL(request.url).searchParams.get("key") || "";
  if (!/^[A-Za-z0-9_-]{8,128}$/.test(key)) return NextResponse.json({ charged: false }, { headers: noStore });
  const { data, error } = await admin
    .from("credit_transactions")
    .select("id")
    .eq("user_id", resolved.user_id)
    .eq("idempotency_key", key)
    .eq("txn_type", "spend")
    .limit(1);
  if (error) return NextResponse.json({ error: "Ledger unavailable" }, { status: 503, headers: noStore });
  return NextResponse.json({ charged: (data?.length ?? 0) > 0 }, { headers: noStore });
}
