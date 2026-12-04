// tester-kit: the decision rules, with no database and no network, so `deno test` can check them.
// index.ts does the I/O. Same rules as tools/ai-testers/tag.py and grant.cjs of the founder's own kit.

export const TEST_TAG = 'p210_clients';
export const CAP = 100000; // credits in all under ref prefix `p210_clients:` (founder: 40,000 on 1 Dec 2026, 1 lakh on 4 Dec 2026)
export const TAG_WINDOW_MS = 6 * 60 * 60 * 1000; // only a guest made in the last 6 hours can be tagged
export const MAX_LOT = 1000; // credits_grant_lot is called with at most this much at a time, like phone.py
export const LOT_DAYS = 30;
// The app's own credit packs (rupees -> credits), the same table as phone.py `PACKS`.
export const PACKS: Record<number, number> = { 49: 100, 99: 220, 249: 580, 499: 1200, 999: 2700 };

export interface KitUser {
  id: string;
  is_anonymous?: boolean;
  created_at?: string;
  user_metadata?: Record<string, unknown> | null;
}
export type Fail = { ok: false; status: number; reason: string };

const fail = (status: number, reason: string): Fail => ({ ok: false, status, reason });

/** Compares two secrets without stopping at the first different character. */
export function constantTimeEqual(a: string, b: string): boolean {
  const enc = new TextEncoder();
  const x = enc.encode(a);
  const y = enc.encode(b);
  let diff = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return diff === 0;
}

export const validTester = (t: unknown): t is string => typeof t === 'string' && /^[a-z0-9_]{1,40}$/.test(t);

export function decideTag(user: KitUser, tester: unknown, now: number):
  | { ok: true; meta: Record<string, unknown> }
  | Fail {
  if (!validTester(tester)) return fail(400, 'bad_tester');
  if (!user.is_anonymous) return fail(403, 'not_anonymous');
  // A returning tester's restored guest is days old but was tagged on its first visit: the same tag again is no new grant of
  // trust, so it passes at any age (founder 4 Dec 2026: round 8 refused all six returning testers who chose a pack).
  const meta = user.user_metadata ?? {};
  if (meta.test === TEST_TAG) {
    return meta.tester === tester ? { ok: true, meta: { ...meta } } : fail(403, 'tagged_for_another_tester');
  }
  const made = Date.parse(user.created_at ?? '');
  if (!Number.isFinite(made) || now - made > TAG_WINDOW_MS || made - now > 60_000) return fail(403, 'not_a_new_guest');
  return { ok: true, meta: { ...(user.user_metadata ?? {}), test: TEST_TAG, tester, real210: true } };
}

export function decideGrant(
  user: KitUser,
  packRaw: unknown,
  keyRaw: unknown,
  grantedTotal: number,
  existingRefs: ReadonlySet<string>,
): { ok: true; lots: { amount: number; ref: string }[]; newAmount: number } | Fail {
  const meta = user.user_metadata ?? {};
  if (meta.test !== TEST_TAG) return fail(403, 'not_a_test_guest');
  const tester = meta.tester;
  if (!validTester(tester)) return fail(403, 'not_a_test_guest');
  const pack = typeof packRaw === 'number' ? packRaw : NaN;
  const credits = PACKS[pack];
  if (!credits) return fail(400, 'bad_pack');
  if (typeof keyRaw !== 'string' || !/^[a-z0-9_.-]{3,40}$/i.test(keyRaw)) return fail(400, 'bad_key');
  const lots: { amount: number; ref: string }[] = [];
  for (let left = credits, k = 1; left > 0; k++) {
    const amount = Math.min(MAX_LOT, left);
    lots.push({ amount, ref: `${TEST_TAG}:${tester}:pay${pack}:${keyRaw}:${k}` });
    left -= amount;
  }
  // A lot that already exists costs nothing again (credits_grant_lot answers duplicate), so a retry never trips the cap.
  const newAmount = lots.filter((l) => !existingRefs.has(l.ref)).reduce((s, l) => s + l.amount, 0);
  if (grantedTotal + newAmount > CAP) return fail(409, 'budget');
  return { ok: true, lots, newAmount };
}
