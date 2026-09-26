import { NextResponse } from "next/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { bearerToken, resolveDeviceUser } from "@/lib/desktop-auth";
import { readCloudAccount } from "@/lib/cloud-account";

const noStore = { "Cache-Control": "no-store" };

/** Canonical account snapshot for a linked desktop (service-role read).
 * Identity derives from the device token only — never client-supplied ids.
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
  try {
    const [{ data: authUser }, account, { data: profile }] = await Promise.all([
      admin.auth.admin.getUserById(resolved.user_id),
      readCloudAccount(admin, resolved.user_id),
      admin.from("profiles").select("display_name,full_name").eq("id", resolved.user_id).maybeSingle(),
    ]);
    const email = authUser?.user?.email ?? "";
    const displayName =
      profile?.display_name || profile?.full_name || (email.includes("@") ? email.split("@")[0] : "Creator");
    return NextResponse.json({
      email,
      display_name: displayName,
      credits: account.credits,
      subscription: account.subscription,
      entitlements: account.entitlements.map(item => item.feature),
    }, { headers: noStore });
  } catch {
    return NextResponse.json({ error: "Account unavailable" }, { status: 503, headers: noStore });
  }
}
