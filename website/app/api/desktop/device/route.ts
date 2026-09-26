import { createHash } from "node:crypto";
import { NextResponse } from "next/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { bearerToken, validDeviceToken } from "@/lib/desktop-auth";

const noStore = { "Cache-Control": "no-store" };

/** Revoke the presenting device token (desktop logout). Idempotent: an
 * unknown token still returns ok so logout never fails visibly.
 */
export async function DELETE(request: Request) {
  const token = bearerToken(request);
  if (!validDeviceToken(token)) return NextResponse.json({ ok: true }, { headers: noStore });
  try {
    const admin = createSupabaseAdmin();
    await admin.from("cloud_device_sessions")
      .update({ revoked_at: new Date().toISOString() })
      .eq("token_hash", createHash("sha256").update(token as string, "utf8").digest("hex"))
      .is("revoked_at", null);
  } catch { /* best-effort: the desktop also drops its local copy */ }
  return NextResponse.json({ ok: true }, { headers: noStore });
}
