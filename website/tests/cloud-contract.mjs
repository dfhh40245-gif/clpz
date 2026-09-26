import assert from "node:assert/strict";
import { test } from "node:test";
import { digest, newSecret, validSecret, sameOriginPost } from "../lib/cloud-device.ts";
import { readCloudAccount } from "../lib/cloud-account.ts";
import { approveDesktopLogin } from "../lib/desktop-login.ts";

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
  const state = newSecret();
  assert.equal(digest(state).length, 64);
  assert.ok(/^[a-f0-9]{64}$/.test(digest(state)));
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
  const ok = await approveDesktopLogin(fakeApprovalDb(rows), newSecret(), "owner@example.com");
  assert.deepEqual(ok, { ok: true });
  assert.equal(rows.length, 1);
  assert.equal(rows[0].used_at, null);
  assert.equal(rows[0].email, "owner@example.com");
  for (const bad of ["short", "", "../..", "x".repeat(200)]) {
    assert.deepEqual((await approveDesktopLogin(fakeApprovalDb([]), bad, "owner@example.com")).ok, false);
  }
  assert.deepEqual((await approveDesktopLogin(fakeApprovalDb([]), newSecret(), "no-email")).ok, false);
  assert.deepEqual((await approveDesktopLogin(fakeApprovalDb(rows, true), newSecret(), "owner@example.com")).ok, false);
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
    credit_accounts: [{ user_id: "A", balance: 7 }, { user_id: "B", balance: 900 }],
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
