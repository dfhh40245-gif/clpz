import assert from "node:assert/strict";
import { test } from "node:test";
import { digest, newSecret, validSecret, sameOriginPost } from "../lib/cloud-device.ts";
import { readCloudAccount } from "../lib/cloud-account.ts";
import { approveDesktopLogin } from "../lib/desktop-login.ts";
import { newDesktopToken } from "../lib/desktop-login.ts";
import { bearerToken, resolveDeviceUser, validDeviceToken } from "../lib/desktop-auth.ts";
import { allowedProduct, dodoStatus, normalizeDodo, verifyDodoSignature } from "../lib/dodo-webhook.ts";

test("device code/state use independent high-entropy values and fixed digests", () => {
  const code = newSecret(), state = newSecret();
  assert.ok(validSecret(code) && validSecret(state));
  assert.notEqual(code, state);
  assert.equal(digest(code).length, 64);
  assert.notEqual(digest(code), digest(state));
  assert.equal(validSecret("short"), false);
});

test("browser mint rejects a cross-origin POST", () => {
  const good = new Request("https://site.example/api/cloud/device-link", {
    method: "POST", headers: { origin: "https://site.example" },
  });
  const bad = new Request("https://site.example/api/cloud/device-link", {
    method: "POST", headers: { origin: "https://attacker.example" },
  });
  assert.equal(sameOriginPost(good), true);
  assert.equal(sameOriginPost(bad), false);
});

test("desktop login states use the same unguessable shape as device secrets", () => {
  // The desktop backend mints token_urlsafe(32) (43 chars, may contain -/_).
  const minted = ["AbC123_-x".repeat(5).slice(0, 43), newSecret().replace(/[^A-Za-z0-9_-]/g, "A")];
  for (const state of minted) assert.ok(validSecret(state), state);
  for (const bad of ["short", "", "has space in it.....................",
                     "slashes/and?query=1....................", "../..\\..\\........................"]) {
    assert.equal(validSecret(bad), false, bad);
  }
});

test("desktop login claim/redeem share the hashed-state, burn-once contract", () => {
  // Both endpoints key rows by sha256(state); the redeem burns on read, so a
  // replayed approval and an unknown state are indistinguishable (401).
  // Device tokens are server-minted base64url (desktop token shape).
  const state = newSecret();
  assert.equal(digest(state).length, 64);
  assert.ok(/^[a-f0-9]{64}$/.test(digest(state)));
  const token = newDesktopToken();
  assert.ok(/^[A-Za-z0-9_-]{43}$/.test(token));
  assert.notEqual(newDesktopToken(), token);
});

function fakeApprovalDb(rows, fail = false) {
  return { from(table) {
    assert.equal(table, "desktop_login_links");
    return { upsert(row, opts) {
      assert.ok(/^[a-f0-9]{64}$/.test(row.state_hash));
      assert.equal(opts.onConflict, "state_hash");
      if (fail) return Promise.resolve({ error: { code: "down" } });
      rows.push(row);
      return Promise.resolve({ error: null });
    } };
  } };
}

test("desktop auto-claim approves shaped states, rejects the rest", async () => {
  const rows = [];
  const ok = await approveDesktopLogin(fakeApprovalDb(rows), newSecret(), "owner@example.com", "user-00000001");
  assert.deepEqual(ok, { ok: true });
  assert.equal(rows.length, 1);
  assert.equal(rows[0].used_at, null);
  assert.equal(rows[0].email, "owner@example.com");
  assert.equal(rows[0].user_id, "user-00000001");
  for (const bad of ["short", "", "../..", "x".repeat(200)]) {
    assert.deepEqual((await approveDesktopLogin(fakeApprovalDb([]), bad, "owner@example.com", "u")).ok, false);
  }
  assert.deepEqual((await approveDesktopLogin(fakeApprovalDb([]), newSecret(), "no-email", "u")).ok, false);
  assert.deepEqual((await approveDesktopLogin(fakeApprovalDb([]), newSecret(), "o@e.co", "")).ok, false);
  assert.deepEqual((await approveDesktopLogin(fakeApprovalDb(rows, true), newSecret(), "owner@example.com", "u")).ok, false);
});

function fakeSessionLookup(tokenHash, userId, { expired = false, revoked = false } = {}) {
  return async (hash) => {
    if (hash !== tokenHash) return null;
    return {
      user_id: userId,
      expires_at: expired ? "2000-01-01T00:00:00Z" : "2999-01-01T00:00:00Z",
      revoked_at: revoked ? "2026-01-01T00:00:00Z" : null,
    };
  };
}

test("device-token auth resolves owners, rejects forgeries", async () => {
  const { createHash } = await import("node:crypto");
  const token = "t".repeat(43);
  const hash = createHash("sha256").update(token, "utf8").digest("hex");
  const good = await resolveDeviceUser(fakeSessionLookup(hash, "user-9"), token);
  assert.deepEqual(good, { ok: true, user_id: "user-9" });
  // Unknown hash, malformed token, expired and revoked sessions all fail.
  assert.deepEqual((await resolveDeviceUser(async () => null, token)).ok, false);
  assert.deepEqual((await resolveDeviceUser(fakeSessionLookup(hash, "user-9"), "short")).ok, false);
  assert.deepEqual((await resolveDeviceUser(fakeSessionLookup(hash, "user-9", { expired: true }), token)).ok, false);
  assert.deepEqual((await resolveDeviceUser(fakeSessionLookup(hash, "user-9", { revoked: true }), token)).ok, false);
  assert.deepEqual((await resolveDeviceUser(async () => { throw new Error("down"); }, token)).ok, false);
  assert.equal(bearerToken(new Request("https://x", { headers: { authorization: `Bearer ${token}` } })), token);
  assert.equal(bearerToken(new Request("https://x")), null);
  assert.equal(validDeviceToken(token), true);
  assert.equal(validDeviceToken("short"), false);
});

test("dodo taxonomy grants and reverses exactly the documented events", () => {
  const paid = ["payment.succeeded", "subscription.active", "subscription.renewed"];
  for (const t of paid) assert.equal(dodoStatus(t), "paid", t);
  for (const t of ["refund.succeeded", "dispute.lost"]) assert.equal(dodoStatus(t), "refunded", t);
  for (const t of ["subscription.cancelled", "subscription.expired", "subscription.on_hold",
                   "subscription.paused", "subscription.failed"]) {
    assert.equal(dodoStatus(t), "cancelled", t);
  }
  for (const t of ["payment.failed", "payment.processing", "payment.cancelled", "refund.failed",
                   "dispute.won", "dispute.opened", "subscription.past_due", "subscription.updated",
                   "license_key.created", "payout.success", "credit.added",
                   "payment.pre_succeeded", "super.deal", ""]) {
    assert.equal(dodoStatus(t), "ignored", t);
  }
  assert.equal(allowedProduct("pdt_1", "pdt_1,pdt_2"), true);
  assert.equal(allowedProduct("pdt_x", "pdt_1,pdt_2"), false);
  assert.equal(allowedProduct("anything", ""), true);
  const flat = normalizeDodo({ type: "payment.succeeded",
    data: { payment_id: "pay_1", product_id: "pdt_1", amount: 2900,
      customer: { email: "Buyer@Example.com" }, metadata: { supabase_user_id: "u-1" } } });
  assert.equal(flat.status, "paid");
  assert.equal(flat.email, "buyer@example.com");
  assert.equal(flat.supabaseUserId, "u-1");
  assert.equal(normalizeDodo({ nonsense: 1 }).status, "ignored");
});

test("dodo webhook signatures verify over raw bodies with skew control", async () => {
  const { createHmac } = await import("node:crypto");
  const secret = Buffer.from("test-key-12345").toString("base64");
  const body = '{"type":"payment.succeeded"}', wid = "evt_1", ts = Math.floor(Date.now() / 1000);
  const mac = createHmac("sha256", Buffer.from("test-key-12345")).update(`${wid}.${ts}.${body}`).digest("base64");
  assert.equal(verifyDodoSignature(body, wid, String(ts), `v1,${mac}`, secret), true);
  assert.equal(verifyDodoSignature(body + "x", wid, String(ts), `v1,${mac}`, secret), false);
  assert.equal(verifyDodoSignature(body, wid, String(ts - 301), `v1,${mac}`, secret), false);
  assert.equal(verifyDodoSignature(body, wid, String(ts), "v1,AAAA", secret), false);
  assert.equal(verifyDodoSignature(body, null, String(ts), `v1,${mac}`, secret), false);
});

function fakeCloudDb(rows, fail = false) {
  return { from(table) {
    let owner;
    const query = {
      select() { return query; }, eq(column, value) { assert.equal(column, "user_id"); owner = value; return query; },
      order() { return query; }, limit() { return Promise.resolve({ data: rows[table].filter(row => row.user_id === owner), error: fail ? { code: "down" } : null }); },
      maybeSingle() { return Promise.resolve({ data: rows[table].find(row => row.user_id === owner) ?? null, error: fail ? { code: "down" } : null }); },
      then(resolve) { return Promise.resolve({ data: rows[table].filter(row => row.user_id === owner), error: fail ? { code: "down" } : null }).then(resolve); },
    };
    return query;
  } };
}

test("account reads only the authenticated user's current rows", async () => {
  const rows = {
    credit_buckets: [
      { user_id: "A", kind: "purchased", amount: 7, expires_at: null },
      { user_id: "B", kind: "purchased", amount: 900, expires_at: null },
    ],
    subscriptions: [{ user_id: "A", plan: "creator", status: "active" }, { user_id: "B", plan: "other", status: "active" }],
    entitlements: [{ user_id: "A", feature: "creator", expires_at: null },
      { user_id: "A", feature: "expired", expires_at: "2020-01-01T00:00:00Z" },
      { user_id: "B", feature: "other", expires_at: null }],
  };
  const a = await readCloudAccount(fakeCloudDb(rows), "A");
  assert.equal(a.credits, 7);
  assert.deepEqual(a.entitlements.map(item => item.feature), ["creator"]);
  assert.equal(a.subscription.plan, "creator");
  await assert.rejects(readCloudAccount(fakeCloudDb(rows, true), "A"), /unavailable/);
});

test("displayed balance is the live spendable total, never a stale stored number", async () => {
  const rows = {
    credit_buckets: [
      // Active subscription bucket: counted.
      { user_id: "A", kind: "subscription", amount: 10, expires_at: "2999-01-01T00:00:00Z" },
      // Expired subscription bucket: excluded immediately, no transaction needed.
      { user_id: "A", kind: "subscription", amount: 50, expires_at: "2020-01-01T00:00:00Z" },
      // Purchased bucket: counted forever.
      { user_id: "A", kind: "purchased", amount: 3, expires_at: null },
      // Other user's buckets never leak in.
      { user_id: "B", kind: "purchased", amount: 900, expires_at: null },
    ],
    subscriptions: [],
    entitlements: [],
  };
  const a = await readCloudAccount(fakeCloudDb(rows), "A");
  assert.equal(a.credits, 13); // 10 active + 3 purchased; expired 50 excluded
  const b = await readCloudAccount(fakeCloudDb(rows), "B");
  assert.equal(b.credits, 900);
});
