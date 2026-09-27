import type { SupabaseClient } from "@supabase/supabase-js";

/** Read account state from Supabase each time; never infer it from checkout. */
export async function readCloudAccount(db: SupabaseClient, userId: string) {
  const [buckets, subscriptions, entitlements] = await Promise.all([
    db.from("credit_buckets").select("kind,amount,expires_at").eq("user_id", userId),
    db.from("subscriptions").select("plan,status,current_period_end,provider")
      .eq("user_id", userId).order("created_at", { ascending: false }).limit(1),
    db.from("entitlements").select("feature,expires_at")
      .eq("user_id", userId).order("created_at", { ascending: false }),
  ]);
  if (buckets.error || subscriptions.error || entitlements.error) {
    throw new Error("Account data is unavailable");
  }
  // Canonical DISPLAYED balance = current spendable bucket total, computed
  // at read time. Never the materialized credit_accounts.balance: an
  // expired subscription bucket changes spendability with no transaction,
  // so any stored number can be stale the instant expiry passes.
  const now = Date.now();
  const credits = (buckets.data ?? []).reduce((sum, row) => {
    if (typeof row.amount !== "number" || row.amount <= 0) return sum;
    if (row.kind !== "purchased" && row.expires_at && Date.parse(row.expires_at) <= now) {
      return sum; // expired subscription credit: not spendable, not shown
    }
    return sum + row.amount;
  }, 0);
  return {
    user_id: userId,
    credits,
    subscription: subscriptions.data?.[0] ?? null,
    entitlements: (entitlements.data ?? []).filter(item =>
      !item.expires_at || Date.parse(item.expires_at) > Date.now()),
  };
}
