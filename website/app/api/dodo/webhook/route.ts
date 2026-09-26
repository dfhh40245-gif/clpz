import { NextResponse } from "next/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { allowedProduct, dodoStatus, normalizeDodo, verifyDodoSignature } from "@/lib/dodo-webhook";

const noStore = { "Cache-Control": "no-store" };

function creditsFor(productId: string): number {
  for (const entry of (process.env.DODO_PRODUCT_CREDITS || "").split(",")) {
    const [pid, amt] = entry.split(":").map(s => s.trim());
    if (pid === productId && /^\d+$/.test(amt || "")) return Number.parseInt(amt, 10);
  }
  return Number.parseInt(process.env.DODO_DEFAULT_CREDITS || "100", 10) || 0;
}

/** Verified Dodo inbox → canonical Supabase ledger. Grants happen ONLY on
 * documented paid events, reversals ONLY on documented refund events, both
 * exactly once per provider event (webhook_events dedupe + grant_credits /
 * refund_credits idempotency keys). Unknown products are NOT acknowledged
 * (non-2xx so Dodo retries after configuration is fixed).
 */
export async function POST(request: Request) {
  const secret = process.env.DODO_PAYMENTS_WEBHOOK_KEY || "";
  const rawBody = await request.text();
  const ok = verifyDodoSignature(
    rawBody,
    request.headers.get("webhook-id"),
    request.headers.get("webhook-timestamp"),
    request.headers.get("webhook-signature"),
    secret,
  );
  if (!ok) return NextResponse.json({ error: "Invalid signature" }, { status: 403, headers: noStore });
  let data: unknown;
  try {
    data = JSON.parse(rawBody);
  } catch {
    return NextResponse.json({ error: "Invalid JSON payload" }, { status: 400, headers: noStore });
  }
  if (!data || typeof data !== "object") {
    return NextResponse.json({ error: "Invalid JSON payload" }, { status: 400, headers: noStore });
  }
  const norm = normalizeDodo(data);
  if (!norm.externalId) {
    return NextResponse.json({ error: "Invalid payload" }, { status: 400, headers: noStore });
  }
  if (!allowedProduct(norm.productId, process.env.DODO_PRODUCT_IDS || "")) {
    return NextResponse.json({ error: "Unknown product" }, { status: 400, headers: noStore });
  }
  const db = createSupabaseAdmin();

  // Durable receipt BEFORE any fulfillment decision (dedupes redelivery).
  const { error: inboxError } = await db.from("webhook_events").upsert(
    {
      provider: "dodo",
      external_id: norm.externalId,
      event_state: norm.status,
      payload: data,
      received_at: new Date().toISOString(),
      processed: false,
    },
    { onConflict: "provider,external_id,event_state" },
  );
  if (inboxError) {
    return NextResponse.json({ error: "Persistence failed" }, { status: 500, headers: noStore });
  }

  // Ownership: server-bound metadata first, verified account email second.
  let userId: string | null = null;
  if (norm.supabaseUserId) {
    const { data: owner } = await db.auth.admin.getUserById(norm.supabaseUserId);
    if (owner?.user) userId = owner.user.id;
  }
  if (!userId && norm.email) {
    const { data: profile } = await db.from("profiles").select("id").eq("email", norm.email).maybeSingle();
    userId = profile?.id ?? null;
  }
  if (norm.status === "ignored" || !userId) {
    await db.from("webhook_events").update({ processed: true })
      .eq("provider", "dodo").eq("external_id", norm.externalId).eq("event_state", norm.status);
    return NextResponse.json({ ok: true, linked: Boolean(userId), credits: 0 }, { headers: noStore });
  }

  const key = `dodo:${norm.externalId}:${norm.status}`;
  if (norm.status === "paid") {
    const amount = creditsFor(norm.productId);
    const { error } = await db.rpc("grant_credits", {
      p_user_id: userId,
      p_amount: amount,
      p_txn_type: "purchase",
      p_description: `Dodo purchase ${norm.externalId}`,
      p_external_ref: `dodo:${norm.externalId}`,
      p_idempotency_key: key,
    });
    if (error) {
      return NextResponse.json({ error: "Fulfillment failed" }, { status: 500, headers: noStore });
    }
  } else if (norm.status === "refunded") {
    // Reverse exactly what the original purchase granted (stored amount).
    const { data: prior } = await db.from("credit_transactions").select("amount")
      .eq("external_ref", `dodo:${norm.externalId}`).eq("txn_type", "purchase").maybeSingle();
    const amount = prior && typeof prior.amount === "number" && prior.amount > 0 ? prior.amount : 0;
    if (amount > 0) {
      const { error } = await db.rpc("refund_credits", {
        p_user_id: userId,
        p_amount: amount,
        p_reason: `Dodo refund ${norm.externalId}`,
        p_idempotency_key: `dodo:${norm.externalId}:refund`,
        p_reference: `dodo:${norm.externalId}`,
      });
      if (error) {
        return NextResponse.json({ error: "Fulfillment failed" }, { status: 500, headers: noStore });
      }
    }
  }
  // Cancelled lifecycle events: recorded, no money movement.
  await db.from("webhook_events").update({ processed: true })
    .eq("provider", "dodo").eq("external_id", norm.externalId).eq("event_state", norm.status);
  return NextResponse.json({ ok: true, linked: true, status: norm.status }, { headers: noStore });
}
