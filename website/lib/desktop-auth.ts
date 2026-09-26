import { createHash } from "node:crypto";

// Device-token authentication for trusted desktop APIs (self-contained for
// node:test). Tokens are minted by redeem_desktop_login (hex64), stored
// hashed with 30-day TTL, and presented as `Authorization: Bearer <token>`.
// Resolves to the Supabase user_id or null — never trusts client ids.
// Expiry/revocation are enforced HERE (not only in SQL) so the rule is
// unit-testable and independent of query depth.
export function validDeviceToken(value: unknown): value is string {
  return typeof value === "string" && /^[A-Za-z0-9_-]{32,128}$/.test(value);
}

export function bearerToken(request: Request): string | null {
  const header = request.headers.get("authorization") || "";
  const match = /^Bearer ([A-Za-z0-9_-]{32,128})$/.exec(header.trim());
  return match ? match[1] : null;
}

export type SessionRow = {
  user_id: unknown;
  expires_at: unknown;
  revoked_at: unknown;
} | null;

export type SessionLookup = (tokenHash: string) => Promise<SessionRow>;

export async function resolveDeviceUser(
  lookupSession: SessionLookup,
  token: unknown,
): Promise<{ ok: true; user_id: string } | { ok: false }> {
  if (!validDeviceToken(token)) return { ok: false };
  try {
    const tokenHash = createHash("sha256").update(token as string, "utf8").digest("hex");
    const row = await lookupSession(tokenHash);
    if (!row || typeof row.user_id !== "string" || !row.user_id) return { ok: false };
    if (row.revoked_at !== null && row.revoked_at !== undefined) return { ok: false };
    if (typeof row.expires_at !== "string" || row.expires_at <= new Date().toISOString()) {
      return { ok: false };
    }
    return { ok: true, user_id: row.user_id };
  } catch {
    return { ok: false };
  }
}
