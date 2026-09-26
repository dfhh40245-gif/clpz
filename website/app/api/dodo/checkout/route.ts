import { NextResponse } from "next/server";
import { createClient } from "@/lib/supabase/server";
import { allowedProduct } from "@/lib/dodo-webhook";

const noStore = { "Cache-Control": "no-store" };

function apiBase(): string {
  const env = (process.env.DODO_PAYMENTS_ENV || "test_mode").trim().toLowerCase();
  return env === "live" || env === "live_mode" || env === "production"
    ? "https://live.dodopayments.com"
    : "https://test.dodopayments.com";
}

/** Server-side Dodo checkout creation (website-authenticated buyer only).
 * Fail-closed: no key, no configured products, or a non-allowlisted product
 * all refuse with 503/400 — checkout stays shut until configured. The buyer
 * is bound via server-side metadata (Supabase id); grants happen ONLY via
 * the verified webhook, never the return URL.
 */
export async function POST(request: Request) {
  let body: unknown;
  try { body = await request.json(); } catch { return NextResponse.json({ error: "Invalid request" }, { status: 400 }); }
  const { product_id } = (body ?? {}) as { product_id?: unknown };
  if (typeof product_id !== "string" || !product_id) {
    return NextResponse.json({ error: "Invalid request" }, { status: 400 });
  }
  const key = process.env.DODO_PAYMENTS_API_KEY || "";
  const allowlist = process.env.DODO_PRODUCT_IDS || "";
  if (!key || !allowlist.trim() || !allowedProduct(product_id, allowlist)) {
    return NextResponse.json({ error: "Checkout is not available right now" }, { status: 503, headers: noStore });
  }
  const client = await createClient();
  const { data: { user }, error } = await client.auth.getUser();
  if (error || !user?.email) return NextResponse.json({ error: "Sign in required" }, { status: 401, headers: noStore });
  let response: Response;
  try {
    response = await fetch(`${apiBase()}/checkouts`, {
      method: "POST",
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        product_cart: [{ product_id, quantity: 1 }],
        customer: { email: user.email, name: user.user_metadata?.full_name || user.email },
        metadata: { supabase_user_id: user.id },
        return_url: `${process.env.NEXT_PUBLIC_SITE_URL || new URL(request.url).origin}/account`,
      }),
    });
  } catch {
    return NextResponse.json({ error: "Checkout is unavailable right now" }, { status: 503, headers: noStore });
  }
  if (response.status !== 200 && response.status !== 201) {
    return NextResponse.json({ error: "Checkout is unavailable right now" }, { status: 503, headers: noStore });
  }
  let created: { checkout_url?: unknown };
  try {
    created = await response.json();
  } catch {
    return NextResponse.json({ error: "Checkout answer failed validation" }, { status: 503, headers: noStore });
  }
  const url = created?.checkout_url;
  if (typeof url !== "string" || !url.startsWith("https://") ||
      !url.split("/")[2].toLowerCase().endsWith(".dodopayments.com")) {
    return NextResponse.json({ error: "Checkout answer failed validation" }, { status: 503, headers: noStore });
  }
  return NextResponse.json({ ok: true, checkout_url: url }, { headers: noStore });
}
