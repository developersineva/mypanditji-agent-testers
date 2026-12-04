// Run: deno test supabase/functions/tester-kit/logic_test.ts   (no database, no network)
import assert from 'node:assert/strict';
import { CAP, constantTimeEqual, decideGrant, decideTag, PACKS, TEST_TAG } from './logic.ts';

const NOW = Date.parse('2026-12-02T10:00:00Z');
const ago = (h: number) => new Date(NOW - h * 3_600_000).toISOString();
const guest = (over: Record<string, unknown> = {}) => ({ id: 'u1', is_anonymous: true, created_at: ago(1), user_metadata: {}, ...over });
const tagged = (tester = 'karan_f') => guest({ user_metadata: { test: TEST_TAG, tester, real210: true } });

Deno.test('constantTimeEqual', () => {
  assert.equal(constantTimeEqual('abc', 'abc'), true);
  assert.equal(constantTimeEqual('abc', 'abd'), false);
  assert.equal(constantTimeEqual('abc', 'abcd'), false);
  assert.equal(constantTimeEqual('', 'a'), false);
  assert.equal(constantTimeEqual('', ''), true);
});

Deno.test('tag: only a new anonymous guest, keeps other metadata', () => {
  const ok = decideTag(guest({ user_metadata: { x: 1 } }), 'karan_f', NOW);
  assert.ok(ok.ok && ok.meta.test === TEST_TAG && ok.meta.tester === 'karan_f' && ok.meta.real210 === true && ok.meta.x === 1);
  assert.equal(decideTag(guest({ is_anonymous: false }), 'karan_f', NOW).ok, false);
  assert.equal(decideTag(guest({ created_at: ago(7) }), 'karan_f', NOW).ok, false);
  assert.equal(decideTag(guest({ created_at: ago(5.9) }), 'karan_f', NOW).ok, true);
  assert.equal(decideTag(guest({ created_at: undefined }), 'karan_f', NOW).ok, false);
  assert.equal(decideTag(guest({ created_at: 'nonsense' }), 'karan_f', NOW).ok, false);
  assert.equal(decideTag(guest(), 'Karan; drop', NOW).ok, false);
  assert.equal(decideTag(guest(), undefined, NOW).ok, false);
});

Deno.test('tag: a returning guest already tagged for the same tester passes at any age; nobody else does', () => {
  const back = decideTag(guest({ created_at: ago(24 * 9), user_metadata: { test: TEST_TAG, tester: 'karan_f', real210: true, x: 1 } }), 'karan_f', NOW);
  assert.ok(back.ok && back.meta.test === TEST_TAG && back.meta.tester === 'karan_f' && back.meta.x === 1);
  const other = decideTag(guest({ created_at: ago(24 * 9), user_metadata: { test: TEST_TAG, tester: 'riya_f' } }), 'karan_f', NOW);
  assert.ok(!other.ok && other.reason === 'tagged_for_another_tester');
  const old = decideTag(guest({ created_at: ago(24 * 9), user_metadata: { test: 'other', tester: 'karan_f' } }), 'karan_f', NOW);
  assert.ok(!old.ok && old.reason === 'not_a_new_guest'); // an old guest never tagged by us stays refused
  assert.equal(decideTag(guest({ is_anonymous: false, created_at: ago(24 * 9), user_metadata: { test: TEST_TAG, tester: 'karan_f' } }), 'karan_f', NOW).ok, false);
});

Deno.test('grant: only a tagged guest', () => {
  const r = decideGrant(guest(), 49, 'k1x', 0, new Set());
  assert.ok(!r.ok && r.reason === 'not_a_test_guest' && r.status === 403);
  assert.equal(decideGrant(guest({ user_metadata: { test: 'other', tester: 'a' } }), 49, 'k1x', 0, new Set()).ok, false);
  assert.equal(decideGrant(guest({ user_metadata: null }), 49, 'k1x', 0, new Set()).ok, false);
});

Deno.test('grant: packs, chunks and refs', () => {
  const a = decideGrant(tagged(), 49, 'k1x', 0, new Set());
  assert.ok(a.ok && a.lots.length === 1 && a.lots[0].amount === 100 && a.lots[0].ref === 'p210_clients:karan_f:pay49:k1x:1');
  const b = decideGrant(tagged(), 999, 'k1x', 0, new Set());
  assert.ok(b.ok && b.lots.map((l) => l.amount).join() === '1000,1000,700' && b.newAmount === PACKS[999]);
  for (const bad of [50, '49', null, NaN, 0, -49]) assert.equal(decideGrant(tagged(), bad, 'k1x', 0, new Set()).ok, false);
  for (const bad of [undefined, '', 'a', 'x y z', 'a'.repeat(41), "k';--"]) assert.equal(decideGrant(tagged(), 49, bad, 0, new Set()).ok, false);
});

Deno.test('grant: the 100,000 cap, and a retry never trips it', () => {
  assert.equal(CAP, 100000);
  assert.equal(decideGrant(tagged(), 49, 'k1x', CAP - 100, new Set()).ok, true); // exactly at the cap
  const over = decideGrant(tagged(), 49, 'k1x', CAP - 99, new Set());
  assert.ok(!over.ok && over.reason === 'budget' && over.status === 409);
  const retry = decideGrant(tagged(), 49, 'k1x', CAP, new Set(['p210_clients:karan_f:pay49:k1x:1'])); // already granted
  assert.ok(retry.ok && retry.newAmount === 0);
});
