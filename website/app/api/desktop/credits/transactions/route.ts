import { NextResponse } from "next/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { bearerToken, resolveDeviceUser } from "@/lib/desktop-auth";

const noStore = { "Cache-Control": "no-store" };

/** Own ledger history for a linked desktop (read-only, capped). */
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
  const limit = Math.min(100, Math.max(1,
    Number.parseInt(new URL(request.url).searchParams.get("limit") || "50", 10) || 50));
  const { data, error } = await admin
    .from("credit_transactions")
    .select("amount,txn_type,description,external_ref,created_at")
    .eq("user_id", resolved.user_id)
    .order("created_at", { ascending: false })
    .limit(limit);
  if (error) return NextResponse.json({ error: "Ledger unavailable" }, { status: 503, headers: noStore });
  return NextResponse.json({ transactions: data ?? [] }, { headers: noStore });
}
