// tester-kit: test-only. Lets a CI emulator do what the founder's tools/ai-testers/tag.py and grant.cjs do on his PC:
//   POST {action:'tag',   tester:'karan_f'}   marks the caller (an anonymous guest made in the last 6 h, or one already tagged
//                                             for the same tester on an earlier visit) as a TEST account
//   POST {action:'grant', pack:49, key:'...'} gives that tagged guest a free gift credit lot (30 days), capped at 100,000 credits in all
// Two checks on every call: the caller's own session token (it names the user: an id in the body is never read) AND the header
// x-tester-kit-key equal to the secret TESTER_KIT_KEY. With no secret set, the function refuses everything.
// The service role is used inside this function only. Decision rules: logic.ts (run `deno test` there).
import { createClient } from 'https://esm.sh/@supabase/supabase-js@2.45.4';
import { constantTimeEqual, decideGrant, decideTag, LOT_DAYS, TEST_TAG } from './logic.ts';

const SUPABASE_URL = Deno.env.get('SUPABASE_URL')!;
const SERVICE_KEY = Deno.env.get('SUPABASE_SERVICE_ROLE_KEY')!;
const KIT_KEY = Deno.env.get('TESTER_KIT_KEY') ?? '';

const reply = (status: number, body: Record<string, unknown>) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

Deno.serve(async (req) => {
  if (req.method !== 'POST') return reply(405, { ok: false, reason: 'method_not_allowed' });
  if (KIT_KEY.length < 16) return reply(503, { ok: false, reason: 'disabled' }); // fail closed: no secret, no kit
  if (!constantTimeEqual(req.headers.get('x-tester-kit-key') ?? '', KIT_KEY)) return reply(403, { ok: false, reason: 'forbidden' });

  const jwt = (req.headers.get('authorization') ?? '').replace(/^Bearer\s+/i, '');
  if (!jwt) return reply(401, { ok: false, reason: 'no_session' });
  const admin = createClient(SUPABASE_URL, SERVICE_KEY, { auth: { persistSession: false, autoRefreshToken: false } });
  const { data, error } = await admin.auth.getUser(jwt);
  if (error || !data.user) return reply(401, { ok: false, reason: 'bad_session' });
  const user = data.user; // the only source of the user id

  const text = await req.text();
  if (text.length > 2000) return reply(413, { ok: false, reason: 'too_big' });
  let body: Record<string, unknown> = {};
  try {
    body = JSON.parse(text || '{}');
  } catch {
    return reply(400, { ok: false, reason: 'bad_json' });
  }

  if (body.action === 'tag') {
    const d = decideTag(user, body.tester, Date.now());
    if (!d.ok) return reply(d.status, { ok: false, reason: d.reason });
    const { error: e } = await admin.auth.admin.updateUserById(user.id, { user_metadata: d.meta });
    if (e) {
      console.error('tester-kit tag failed', e.message);
      return reply(500, { ok: false, reason: 'tag_failed' });
    }
    console.log('tester-kit tagged', user.id.slice(0, 8), d.meta.tester);
    return reply(200, { ok: true, tagged: true });
  }

  if (body.action === 'grant') {
    // Everything ever granted under our ref prefix, page by page (PostgREST returns 1000 rows at most per call).
    let total = 0;
    for (let from = 0; ; from += 1000) {
      const { data: rows, error: e } = await admin.from('credit_lots').select('amount').like('ref', `${TEST_TAG}:%`)
        .order('id').range(from, from + 999);
      if (e) {
        console.error('tester-kit total failed', e.message);
        return reply(500, { ok: false, reason: 'total_failed' });
      }
      total += (rows ?? []).reduce((s, r) => s + Number(r.amount), 0);
      if (!rows || rows.length < 1000) break;
    }
    const { data: mine } = await admin.from('credit_lots').select('ref').eq('user_id', user.id).like('ref', `${TEST_TAG}:%`);
    const d = decideGrant(user, body.pack, body.key, total, new Set((mine ?? []).map((r) => String(r.ref))));
    if (!d.ok) return reply(d.status, { ok: false, reason: d.reason });
    let balance: unknown = null;
    for (const lot of d.lots) {
      const { data: r, error: e } = await admin.rpc('credits_grant_lot', {
        p_user: user.id,
        p_source: 'gift',
        p_amount: lot.amount,
        p_expires_at: new Date(Date.now() + LOT_DAYS * 86_400_000).toISOString(),
        p_ref: lot.ref,
      });
      if (e) {
        console.error('tester-kit grant failed', e.message);
        return reply(500, { ok: false, reason: 'grant_failed' });
      }
      balance = (r as { balance?: unknown } | null)?.balance ?? balance;
    }
    console.log('tester-kit granted', user.id.slice(0, 8), body.pack, d.newAmount);
    return reply(200, { ok: true, granted: d.newAmount, balance });
  }

  return reply(400, { ok: false, reason: 'bad_action' });
});
