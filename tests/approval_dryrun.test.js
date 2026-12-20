// Dry run of the Email Approval + Publishing agents with mocked Gmail/Drive/YouTube/Facebook.
// Run: node tests/approval_dryrun.test.js
const fs = require('fs'), vm = require('vm'), path = require('path'), assert = require('assert');
const src = fs.readFileSync(path.join(__dirname, '..', 'apps_script', 'Code.gs'), 'utf8');
const ctx = {console, Date, JSON, Math, module: undefined};
vm.createContext(ctx); vm.runInContext(src, ctx);
const results = []; const t = (name, fn) => { try { fn(); results.push(['PASS', name]); } catch (e) { results.push(['FAIL', name + ' :: ' + e.message]); } };

const APPROVER = 'karoonaiagent7@yahoo.com';
const AUTH_OK = 'mx.google.com; dkim=pass header.i=@yahoo.com; spf=pass smtp.mailfrom=yahoo.com';
const manifest = {batch_id: 'B20261216', date: '2026-12-16', episodes: [1, 2, 3].map(k => ({
  episode_id: `WMC-20261216-E${k}`, revision: 1, status: 'READY', dir: `E${k}`, fingerprint: `fp${k}`,
  slot_utc: ['2026-12-16T11:44:00Z', '2026-12-16T12:33:00Z', '2026-12-16T13:11:00Z'][k - 1],
  slot_bkk: ['2026-12-16T18:44:00+07:00', '2026-12-16T19:33:00+07:00', '2026-12-16T20:11:00+07:00'][k - 1]}))};
const at = s => Date.parse(s);
const fresh = () => ctx.newBatchState_(JSON.parse(JSON.stringify(manifest)), 'thread-1', 60);
let n = 0; const msg = (body, o = {}) => Object.assign({id: 'm' + (++n), from: 'Karoon <' + APPROVER + '>', subject: 'Re: [WMC] Approval needed: B20261216',
  headers: {'Authentication-Results': AUTH_OK}, body, threadId: 'thread-1'}, o);
const T1500 = at('2026-12-16T08:30:00Z'); // 15:30 BKK

t('cutoffs are 60 min before each slot (17:44 / 18:33 / 19:11 Bangkok)', () => {
  const st = fresh(); const c = Object.values(st.episodes).map(e => new Date(e.cutoffMs).toISOString());
  assert.deepStrictEqual(c, ['2026-12-16T10:44:00.000Z', '2026-12-16T11:33:00.000Z', '2026-12-16T12:11:00.000Z']);
});
t('APPROVE ALL approves every pending episode', () => {
  const st = fresh(); const r = ctx.applyReply_(st, msg('APPROVE ALL B20261216\n\nOn Tue, 16 Dec wrote:\n> REJECT WMC-20261216-E1 1'), APPROVER, T1500);
  assert.deepStrictEqual(Object.values(st.episodes).map(e => e.status), ['APPROVED', 'APPROVED', 'APPROVED']);
});
t('quoted commands are ignored', () => {
  const st = fresh(); ctx.applyReply_(st, msg('thanks!\n\nOn Tue, 16 Dec 2026 at 15:00, WMC wrote:\n> APPROVE ALL B20261216'), APPROVER, T1500);
  assert.ok(Object.values(st.episodes).every(e => e.status === 'PENDING'));
});
t('Yahoo-style quoted history is ignored', () => {
  const st = fresh(); ctx.applyReply_(st, msg('ok\nSent from Yahoo Mail on Android\nAPPROVE ALL B20261216'), APPROVER, T1500);
  assert.ok(Object.values(st.episodes).every(e => e.status === 'PENDING'));
});
t('duplicate message is ignored', () => {
  const st = fresh(); const m = msg('APPROVE WMC-20261216-E1 1'); ctx.applyReply_(st, m, APPROVER, T1500);
  const r = ctx.applyReply_(st, m, APPROVER, T1500); assert.match(r.log[0], /duplicate message/);
});
t('duplicate command after a decision does not change it', () => {
  const st = fresh(); ctx.applyReply_(st, msg('REJECT WMC-20261216-E2 1'), APPROVER, T1500);
  const r = ctx.applyReply_(st, msg('APPROVE WMC-20261216-E2 1'), APPROVER, T1500);
  assert.strictEqual(st.episodes['WMC-20261216-E2'].status, 'REJECTED'); assert.match(r.log.join(), /duplicate: WMC-20261216-E2 already REJECTED/);
});
t('wrong revision is invalid', () => {
  const st = fresh(); const r = ctx.applyReply_(st, msg('APPROVE WMC-20261216-E1 2'), APPROVER, T1500);
  assert.strictEqual(st.episodes['WMC-20261216-E1'].status, 'PENDING'); assert.match(r.log[0], /revision/);
});
t('other batch / unknown episode are invalid', () => {
  const st = fresh(); const r = ctx.applyReply_(st, msg('APPROVE ALL B20261215\nAPPROVE WMC-20261216-E9 1'), APPROVER, T1500);
  assert.ok(Object.values(st.episodes).every(e => e.status === 'PENDING')); assert.strictEqual(r.log.length, 2);
});
t('sender not on allowlist is ignored', () => {
  const st = fresh(); const r = ctx.applyReply_(st, msg('APPROVE ALL B20261216', {from: 'x@evil.com'}), APPROVER, T1500);
  assert.match(r.log[0], /not allowlisted/);
});
t('spoofed sender (no DKIM/SPF pass) is ignored', () => {
  const st = fresh(); const r = ctx.applyReply_(st, msg('APPROVE ALL B20261216', {headers: {'Authentication-Results': 'dkim=fail; spf=softfail'}}), APPROVER, T1500);
  assert.match(r.log[0], /authentication/);
});
t('automatic reply is ignored', () => {
  const st = fresh(); const r = ctx.applyReply_(st, msg('APPROVE ALL B20261216', {headers: {'Authentication-Results': AUTH_OK, 'Auto-Submitted': 'auto-replied'}}), APPROVER, T1500);
  assert.match(r.log[0], /automatic/);
});
t('forwarded message is ignored', () => {
  const st = fresh(); const r = ctx.applyReply_(st, msg('APPROVE ALL B20261216', {subject: 'Fwd: [WMC] Approval needed'}), APPROVER, T1500);
  assert.match(r.log[0], /forward/);
});
t('reply outside the approval thread is ignored', () => {
  const st = fresh(); const r = ctx.applyReply_(st, msg('APPROVE ALL B20261216', {threadId: 'other'}), APPROVER, T1500);
  assert.match(r.log[0], /thread/);
});
t('late approval after cutoff is not applied; pending slot is skipped (approval expiry)', () => {
  const st = fresh(); const late = at('2026-12-16T10:50:00Z'); // 17:50 BKK > E1 cutoff 17:44
  const r = ctx.applyReply_(st, msg('APPROVE ALL B20261216'), APPROVER, late);
  assert.strictEqual(st.episodes['WMC-20261216-E1'].status, 'PENDING'); assert.strictEqual(st.episodes['WMC-20261216-E2'].status, 'APPROVED');
  const acts = ctx.planActions_(st, late); assert.ok(acts.some(a => a.type === 'SKIP' && a.ep === 'WMC-20261216-E1'));
});
t('REVISE records notes; without fresh approval the slot is skipped', () => {
  const st = fresh(); ctx.applyReply_(st, msg('REVISE WMC-20261216-E3 1 make the podium hold longer'), APPROVER, T1500);
  assert.strictEqual(st.episodes['WMC-20261216-E3'].decision.notes, 'make the podium hold longer');
  const acts = ctx.planActions_(st, at('2026-12-16T12:12:00Z')); assert.ok(acts.some(a => a.type === 'SKIP' && a.ep === 'WMC-20261216-E3'));
});

// ---- publishing with mocked platforms
function wirePlatforms(opts) {
  const calls = [];
  ctx.ledger_ = row => calls.push(['ledger', row]);
  ctx.saveState_ = () => {};
  ctx.dayFolder_ = () => ({});
  ctx.purgeBatchMedia_ = (st) => { ctx.__purged = (ctx.__purged || 0) + 1; };
  ctx.fileIn_ = (f, p) => ({getBlob: () => ({getDataAsString: () => JSON.stringify({episode_id: p.split('/')[0], youtube: {}, facebook: {}})})});
  ctx.ytSchedule_ = (b, m, ep) => { calls.push(['yt.insert', ep.slotMs]); if (opts.ytFail) throw new Error('YouTube 403 quotaExceeded'); return {id: 'yt' + calls.length, mode: 'native'}; };
  ctx.fbUpload_ = (b, m, ep) => { calls.push(['fb.upload', ep.slotMs]); if (opts.fbFail) throw new Error('Facebook 400: (#100) invalid video'); return {id: 'fb' + calls.length, mode: 'native', finished: true}; };
  ctx.ytFind_ = () => opts.ytFound || null; ctx.fbFind_ = () => opts.fbFound || null;
  ctx.ytVerify_ = id => ({public: true, url: 'https://youtube.com/shorts/' + id, publicAt: new Date(opts.publicAt).toISOString()});
  ctx.fbVerify_ = id => ({public: true, url: 'https://facebook.com/reel/' + id, publicAt: new Date(opts.publicAt).toISOString()});
  ctx.sendSummary_ = () => calls.push(['summary']);
  return calls;
}
function runTick(st, now, c = {DRY_RUN: false}) {
  ctx.planActions_(st, now).forEach(a => { try { ctx.act_(st, a, c); } catch (e) { st.episodes[a.ep][a.platform].error = String(e); } });
}
t('approved episodes are scheduled on both platforms at cutoff, natively, once', () => {
  const st = fresh(); ctx.applyReply_(st, msg('APPROVE ALL B20261216'), APPROVER, T1500);
  const calls = wirePlatforms({publicAt: at('2026-12-16T11:44:20Z')});
  runTick(st, at('2026-12-16T10:41:00Z')); runTick(st, at('2026-12-16T10:46:00Z'));
  const e1 = st.episodes['WMC-20261216-E1'];
  assert.ok(e1.youtube.mediaId && e1.facebook.mediaId);
  assert.strictEqual(calls.filter(c => c[0] === 'yt.insert').length, 1, 'no duplicate YouTube upload');
  assert.strictEqual(calls.filter(c => c[0] === 'fb.upload').length, 1, 'no duplicate Facebook upload');
});
t('all three slots: scheduled for 11:44 / 12:33 / 13:11 UTC, verified, summary after last', () => {
  const st = fresh(); ctx.applyReply_(st, msg('APPROVE ALL B20261216'), APPROVER, T1500);
  const calls = wirePlatforms({publicAt: at('2026-12-16T11:44:10Z')});
  for (let m = at('2026-12-16T10:40:00Z'); m <= at('2026-12-16T13:30:00Z'); m += 5 * 60000) runTick(st, m);
  const sched = calls.filter(c => c[0] === 'yt.insert').map(c => new Date(c[1]).toISOString().substr(11, 5));
  assert.deepStrictEqual(sched, ['11:44', '12:33', '13:11']);
  assert.ok(Object.values(st.episodes).every(e => e.youtube.verified && e.facebook.verified));
  assert.strictEqual(calls.filter(c => c[0] === 'summary').length, 1);
});
t('destination-specific error: Facebook fails, YouTube post retained, FB retried max 3 then reported', () => {
  const st = fresh(); ctx.applyReply_(st, msg('APPROVE WMC-20261216-E1 1'), APPROVER, T1500);
  const calls = wirePlatforms({fbFail: true, publicAt: at('2026-12-16T11:44:10Z')});
  for (let m = at('2026-12-16T10:40:00Z'); m <= at('2026-12-16T12:00:00Z'); m += 5 * 60000) {
    runTick(st, m);
    const fb = st.episodes['WMC-20261216-E1'].facebook; if (fb.uncertain) fb.uncertain = false; // reconcile found nothing (mock) -> retry allowed
  }
  const e1 = st.episodes['WMC-20261216-E1'];
  assert.ok(e1.youtube.mediaId && e1.youtube.verified, 'YouTube kept');
  assert.ok(!e1.facebook.mediaId && /invalid video/.test(e1.facebook.error));
  assert.ok(calls.filter(c => c[0] === 'fb.upload').length <= 3);
});
t('uncertain upload is reconciled (found) instead of re-uploaded', () => {
  const st = fresh(); ctx.applyReply_(st, msg('APPROVE WMC-20261216-E2 1'), APPROVER, T1500);
  const calls = wirePlatforms({ytFound: 'yt-existing', publicAt: at('2026-12-16T12:33:05Z')});
  const e2 = st.episodes['WMC-20261216-E2']; e2.youtube.uncertain = true; e2.youtube.attempts = 1;
  runTick(st, at('2026-12-16T11:30:00Z'));
  assert.strictEqual(e2.youtube.mediaId, 'yt-existing'); assert.strictEqual(calls.filter(c => c[0] === 'yt.insert').length, 0);
});
t('material change after approval blocks publication', () => {
  const st = fresh(); ctx.applyReply_(st, msg('APPROVE WMC-20261216-E3 1'), APPROVER, T1500);
  wirePlatforms({publicAt: 0}); st.episodes['WMC-20261216-E3'].fingerprint = 'changed';
  runTick(st, at('2026-12-16T12:09:00Z'));
  assert.strictEqual(st.episodes['WMC-20261216-E3'].status, 'SKIPPED');
});

const fails = results.filter(r => r[0] === 'FAIL');

t('POST NOW (Thai or English) after every cutoff approves and re-slots unposted episodes', () => {
  for (const word of ['โพสเลย', 'โพสต์เลย', 'โพสเลยตอนนี้', 'POST NOW']) {
    const st = fresh(); const late = at('2026-12-16T12:40:00Z');           // 19:40 BKK, all cutoffs passed
    Object.values(st.episodes).forEach(e => { e.status = 'SKIPPED'; });
    st.episodes['WMC-20261216-E3'].status = 'REJECTED';
    st.episodes['WMC-20261216-E2'].youtube.mediaId = 'yt2';                  // already out
    const r = ctx.applyReply_(st, msg(word), APPROVER, late);
    assert.strictEqual(st.episodes['WMC-20261216-E1'].status, 'APPROVED', word);
    assert.strictEqual(st.episodes['WMC-20261216-E1'].slotBkk, '19:55', word + ' ' + r.log);
    assert.strictEqual(st.episodes['WMC-20261216-E2'].status, 'SKIPPED');
    assert.strictEqual(st.episodes['WMC-20261216-E3'].status, 'REJECTED');
    const acts = ctx.planActions_(st, late).filter(a => a.type === 'UPLOAD').map(a => a.ep + ':' + a.platform);
    assert.deepStrictEqual(acts, ['WMC-20261216-E1:youtube', 'WMC-20261216-E1:facebook']);
  }
});
t('postNow_ slots episodes 15 minutes apart', () => {
  const st = fresh(); const mv = ctx.postNow_(st, at('2026-12-20T02:00:30Z'), 'test');
  assert.deepStrictEqual(mv, ['E1 09:16', 'E2 09:31', 'E3 09:46']);
});
results.forEach(r => console.log(r[0], r[1]));
console.log(`\n${results.length - fails.length}/${results.length} passed`);
process.exit(fails.length ? 1 : 0);
