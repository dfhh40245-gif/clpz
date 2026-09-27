import { createHash, randomBytes } from "node:crypto";

// Self-contained primitives (mirroring lib/cloud-device.ts, which plain
// node:test cannot resolve via extensionless imports): sha256 hex digests
// for states at rest, the shared opaque-secret shape, and server-minted
// device tokens (base64url 43 chars — matches the desktop's token shape
// and hashes to hex64 for the sessions table).
export const DESKTOP_LOGIN_TTL_SECONDS = 600;

export function digestState(value: string): string {
  return createHash("sha256").update(value, "utf8").digest("hex");
}

export function validState(value: unknown): value is string {
  return typeof value === "string" && /^[A-Za-z0-9_-]{32,128}$/.test(value);
}

export function newDesktopToken(): string {
  return randomBytes(32).toString("base64url");
}

export type ApprovalDb = {
  from(table: string): {
    upsert(row: Record<string, unknown>, opts?: { onConflict?: string }): PromiseLike<{ error: unknown }>;
  };
};

/** Approve a desktop sign-in state for an authenticated user.
 *
 * Shared by the /account?desktop_link= auto-claim view and the
 * /api/desktop-login/claim route so both enforce the same rules: opaque
 * state shape, authenticated user (id + email), hashed at rest, short TTL,
 * re-claim overwrites (single-use burn happens at redeem, not here).
 */
export async function approveDesktopLogin(
  db: ApprovalDb, state: unknown, email: unknown, userId: unknown,
): Promise<{ ok: true } | { ok: false; error: string }> {
  if (!validState(state)) return { ok: false, error: "Invalid sign-in link" };
  if (typeof email !== "string" || email.length < 3 || email.length > 254 || !email.includes("@")) {
    return { ok: false, error: "Sign in required" };
  }
  if (typeof userId !== "string" || userId.length < 8) {
    return { ok: false, error: "Sign in required" };
  }
  try {
    const { error } = await db.from("desktop_login_links").upsert({
      state_hash: digestState(state as string), email, user_id: userId,
      expires_at: new Date(Date.now() + DESKTOP_LOGIN_TTL_SECONDS * 1000).toISOString(),
      used_at: null,
    }, { onConflict: "state_hash" });
    if (error) throw error;
    return { ok: true };
  } catch {
    return { ok: false, error: "Sign-in handoff unavailable" };
  }
}
