/* The account page model (src/screens/account/model.ts) and the app phase "account". Run: npm test (node --test,
   Node's built-in type stripping; no extra packages). */
import { test } from "node:test";
import assert from "node:assert/strict";
import { normalizeApp } from "../src/bridge/contract.ts";
import { formatRemaining, normalizeAccount, validEmail } from "../src/screens/account/model.ts";

test("normalizeAccount: fail closed", () => {
  assert.equal(normalizeAccount(null), null);
  assert.equal(normalizeAccount({ state: "bogus" }), null);
  const a = normalizeAccount({ state: "trial", email: "a@b.c", verified: true, role: "superadmin", entitled: "yes",
    trial: { remaining_s: 12, expires_at: 99 }, resend_in_s: -3, busy: 1, error: { code: "X" } })!;
  assert.equal(a.role, null); assert.equal(a.entitled, false); assert.equal(a.busy, false); assert.equal(a.error, null);
  assert.equal(a.resend_in_s, 0); assert.deepEqual(a.trial, { remaining_s: 12, expires_at: 99 });
  const b = normalizeAccount({ state: "admin", role: "admin", entitled: true, error: { code: "NETWORK", message: "m" } })!;
  assert.equal(b.role, "admin"); assert.equal(b.entitled, true); assert.deepEqual(b.error, { code: "NETWORK", message: "m" });
});

test("formatRemaining", () => {
  assert.equal(formatRemaining(3600), "60:00"); assert.equal(formatRemaining(59), "0:59");
  assert.equal(formatRemaining(4000), "1:06:40"); assert.equal(formatRemaining(null), "-"); assert.equal(formatRemaining(-5), "0:00");
});

test("validEmail mirrors Python", () => {
  for (const ok of ["a@b.co", " player@example.com "]) assert.ok(validEmail(ok), ok);
  for (const bad of ["a@b", "a b@c.com", "a@@c.com", "no-at", "a@c.com."]) assert.ok(!validEmail(bad), bad);
});

test("contract: the app phase 'account' is accepted, unknown phases are not", () => {
  const a = normalizeApp({ phase: "account", title: "MS Farm Bot", version: "1.0.0", maps: [], current_map: null })!;
  assert.equal(a.phase, "account");
  assert.equal(a.current_map, null);
  for (const p of ["choose_map", "main"]) assert.equal(normalizeApp({ phase: p, maps: [] })!.phase, p);
  for (const p of ["Account", "login", "", null, 1]) assert.equal(normalizeApp({ phase: p, maps: [] }), null);
});
