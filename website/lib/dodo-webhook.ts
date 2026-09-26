import { createHmac, timingSafeEqual } from "node:crypto";

// Dodo Standard-Webhooks verification + exact event taxonomy (self-contained
// for node:test). Docs: verify webhook-id/timestamp/signature against the
// RAW body; fulfill ONLY on payment.succeeded / subscription.active /
// subscription.renewed; reverse ONLY on refund.succeeded / dispute.lost.
export const TIMESTAMP_TOLERANCE_SECONDS = 300;

export function signingKey(secret: string): Buffer | null {
  const raw = secret.startsWith("whsec_") ? secret.slice("whsec_".length) : secret;
  if (!raw) return null;
  try {
    return Buffer.from(raw, "base64");
  } catch {
    return null;
  }
}

export function verifyDodoSignature(
  rawBody: string, webhookId: string | null, timestamp: string | null,
  signature: string | null, secret: string, nowSeconds: number = Date.now() / 1000,
): boolean {
  const key = signingKey(secret);
  if (!key || !rawBody || !webhookId || !timestamp || !signature) return false;
  const ts = Number.parseInt(String(timestamp).trim(), 10);
  if (!Number.isFinite(ts) || Math.abs(nowSeconds - ts) > TIMESTAMP_TOLERANCE_SECONDS) return false;
  const mac = createHmac("sha256", key).update(`${webhookId}.${ts}.${rawBody}`, "utf8").digest();
  for (const entry of String(signature).split(" ")) {
    const b64 = entry.trim().replace(/,$/, "").replace(/^v1,/, "");
    if (!b64 || b64.includes(",")) continue;
    try {
      const candidate = Buffer.from(b64, "base64");
      if (candidate.length === mac.length && timingSafeEqual(candidate, mac)) return true;
    } catch { /* next entry */ }
  }
  return false;
}

const PAID = new Set(["payment.succeeded", "subscription.active", "subscription.renewed"]);
const REFUNDED = new Set(["refund.succeeded", "dispute.lost"]);
const CANCELLED = new Set([
  "subscription.cancelled", "subscription.expired", "subscription.on_hold",
  "subscription.paused", "subscription.failed",
]);

export type DodoStatus = "paid" | "refunded" | "cancelled" | "ignored";

export function dodoStatus(eventType: string): DodoStatus {
  const t = (eventType || "").trim().toLowerCase();
  if (REFUNDED.has(t)) return "refunded";
  if (CANCELLED.has(t)) return "cancelled";
  if (PAID.has(t)) return "paid";
  return "ignored";
}

export type NormalizedDodo = {
  type: string; status: DodoStatus; externalId: string; productId: string;
  email: string; supabaseUserId: string; amountCents: number; currency: string;
};

/** Flatten envelope/flat Dodo payloads. Unknown shapes fail closed (ignored).
 * Ownership prefers server-bound metadata.supabase_user_id (set at OUR
 * checkout creation); customer email is the fallback lookup, never proof.
 */
export function normalizeDodo(data: unknown): NormalizedDodo {
  const root = (data ?? {}) as Record<string, unknown>;
  const type = String(root.type ?? root.event ?? "").trim().toLowerCase();
  const inner = (root.data && typeof root.data === "object" ? root.data : root.object && typeof root.object === "object" ? root.object : root) as Record<string, unknown>;
  const customer = (inner.customer && typeof inner.customer === "object" ? inner.customer : {}) as Record<string, unknown>;
  const metadata = (inner.metadata && typeof inner.metadata === "object" ? inner.metadata : {}) as Record<string, unknown>;
  const pick = (...keys: string[]): string => {
    for (const k of keys) {
      const v = inner[k];
      if (typeof v === "string" && v.trim()) return v.trim();
    }
    return "";
  };
  const amountRaw = inner.amount ?? inner.total_amount ?? 0;
  const amount = typeof amountRaw === "number" && Number.isFinite(amountRaw) ? Math.trunc(amountRaw) : 0;
  return {
    type,
    status: dodoStatus(type),
    externalId: pick("payment_id", "subscription_id", "invoice_id", "id"),
    productId: pick("product_id", "plan_id"),
    email: String(customer.email ?? inner.email ?? "").trim().toLowerCase(),
    supabaseUserId: String(metadata.supabase_user_id ?? ""),
    amountCents: amount,
    currency: String(inner.currency ?? "usd").toLowerCase(),
  };
}

export function allowedProduct(productId: string, allowlist: string): boolean {
  if (!allowlist.trim()) return true;
  return allowlist.split(",").map(s => s.trim()).filter(Boolean).includes(productId);
}
