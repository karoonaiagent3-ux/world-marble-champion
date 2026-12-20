/**
 * World Marble Champion — Email Approval Agent + Publishing & Reliability Agent
 * + Analytics collector. Runs in Google Apps Script (free) under the owner's
 * Google account, with the computer off.
 *
 * Triggers (create once with installTriggers()):
 *   dailyBatchJob  — every day ~15:00 Asia/Bangkok: send the approval email
 *   tick           — every 5 minutes: parse replies, release at cutoff, verify, report
 *   analyticsJob   — every day ~09:00: 24 h / 7 d metrics; Monday weekly report
 *
 * Script properties (Project Settings > Script properties):
 *   APPROVER_EMAIL      the only address whose replies count
 *   GITHUB_REPO         owner/name of the private renderer repository
 *   GITHUB_TOKEN        fine-grained token for that one repo (Contents: read & write) — reads the
 *                       day's private release (batch-YYYY-MM-DD) and requests re-renders
 *   LEDGER_SHEET_ID     (created automatically on first run) Google Sheet used as the audit ledger
 *   FB_PAGE_ID, FB_PAGE_TOKEN, FB_GRAPH_VERSION (e.g. v24.0)
 *   FB_SCHEDULING       "native" once a SCHEDULED reel has been verified on the Page, else "fallback"
 *   PREP_MINUTES        minutes before a slot that the approval closes (default 60)
 *   DRY_RUN             "true" = never call YouTube/Facebook; log what would happen
 */

var SLOTS = [ {ep: 1, bkk: '18:44'}, {ep: 2, bkk: '19:33'}, {ep: 3, bkk: '20:11'} ];
var TZ = 'Asia/Bangkok';

/* ======================= pure logic (unit-tested in Node) ======================= */

function senderAddress_(from) {
  var m = /<([^>]+)>/.exec(from || '');
  return (m ? m[1] : String(from || '')).trim().toLowerCase();
}

/** Keep only the fresh text the approver typed: drop quoted lines and quoted history. */
function freshText_(body) {
  var lines = String(body || '').replace(/\r/g, '').split('\n');
  var out = [];
  for (var i = 0; i < lines.length; i++) {
    var l = lines[i];
    if (/^\s*>/.test(l)) break;                                     // quoted block starts
    if (/^\s*On .+wrote:\s*$/i.test(l)) break;                      // Gmail / Yahoo / Apple
    if (/^\s*On .+,\s*$/i.test(l) && i + 1 < lines.length && /wrote:\s*$/i.test(lines[i + 1])) break;
    if (/^-{2,}\s*(Original|Forwarded) Message\s*-{2,}/i.test(l)) break;
    if (/^\s*From:\s.+/i.test(l) && out.length) break;               // Outlook-style header block
    if (/^\s*Sent from (Yahoo Mail|my )/i.test(l)) break;
    out.push(l);
  }
  return out.join('\n');
}

function isAutoOrForward_(subject, headers) {
  var h = headers || {};
  var auto = (h['Auto-Submitted'] && !/^no$/i.test(h['Auto-Submitted'])) ||
             /auto[_-]?reply|bulk|junk/i.test(h['Precedence'] || '') ||
             !!h['X-Autoreply'] || !!h['X-Autorespond'] ||
             /^(auto(matic)? reply|out of (the )?office|vacation)/i.test(subject || '');
  var fwd = /^\s*(fwd?|fw)\s*:/i.test(subject || '');
  return { auto: !!auto, forward: fwd };
}

function authPassed_(authResults, approver) {
  // Gmail stamps Authentication-Results; require DKIM or SPF pass for the approver's domain
  var dom = approver.split('@')[1];
  var a = String(authResults || '').toLowerCase();
  return (a.indexOf('dkim=pass') >= 0 && a.indexOf(dom) >= 0) || (a.indexOf('spf=pass') >= 0 && a.indexOf(dom) >= 0);
}

/** Parse commands from fresh text. Returns [{cmd, batch|episode, revision, notes}] */
function parseCommands_(text) {
  // English or Thai. Batch id / revision may be omitted: the reply is bound to its batch thread,
  // and an omitted revision means the revision shown in that email.
  var cmds = [];
  var EP = '((?:WMC-\\d{8}-)?E\\d)', REV = '(?:\\s+R?(\\d+))?';
  var lines = String(text || '').split('\n');
  for (var i = 0; i < lines.length; i++) {
    var l = lines[i].trim().replace(/[.!。]+$/, '').trim();
    var m;
    if (/^(?:POST\s+NOW|(?:โพสต์|โพส)\s*(?:เลย|ตอนนี้|เดี๋ยวนี้)(?:\s*ตอนนี้)?)$/i.test(l)) cmds.push({cmd: 'POST_NOW'});
    else if ((m = new RegExp('^(?:APPROVE\\s+ALL|อนุมัติทั้งหมด)(?:\\s+(B\\d{8}))?$', 'i').exec(l))) cmds.push({cmd: 'APPROVE_ALL', batch: m[1] ? m[1].toUpperCase() : null});
    else if ((m = new RegExp('^(?:REJECT|ไม่อนุมัติ|ปฏิเสธ)\\s*' + EP + REV + '$', 'i').exec(l))) cmds.push({cmd: 'REJECT', episode: m[1].toUpperCase(), revision: m[2] ? +m[2] : null});
    else if ((m = new RegExp('^(?:APPROVE|อนุมัติ)\\s*' + EP + REV + '$', 'i').exec(l))) cmds.push({cmd: 'APPROVE', episode: m[1].toUpperCase(), revision: m[2] ? +m[2] : null});
    else if ((m = new RegExp('^(?:REVISE|แก้ไข|แก้)\\s*' + EP + REV + '\\s+(.+)$', 'i').exec(l))) cmds.push({cmd: 'REVISE', episode: m[1].toUpperCase(), revision: m[2] ? +m[2] : null, notes: m[3].trim()});
  }
  return cmds;
}

/**
 * Apply one reply message to the batch state. Pure: returns {state, log[]}.
 * msg = {id, from, subject, headers, body, date(ms), threadId}
 */
function applyReply_(state, msg, approver, nowMs) {
  var log = [];
  if (state.processed.indexOf(msg.id) >= 0) { log.push('duplicate message ignored ' + msg.id); return {state: state, log: log}; }
  state.processed.push(msg.id);
  if (msg.threadId !== state.threadId) { log.push('ignored: not in the approval thread'); return {state: state, log: log}; }
  if (senderAddress_(msg.from) !== approver.toLowerCase()) { log.push('ignored: sender not allowlisted (' + senderAddress_(msg.from) + ')'); return {state: state, log: log}; }
  if (!authPassed_(msg.headers['Authentication-Results'], approver)) { log.push('ignored: sender authentication (DKIM/SPF) did not pass'); return {state: state, log: log}; }
  var af = isAutoOrForward_(msg.subject, msg.headers);
  if (af.auto) { log.push('ignored: automatic reply'); return {state: state, log: log}; }
  if (af.forward) { log.push('ignored: forwarded message'); return {state: state, log: log}; }
  var cmds = parseCommands_(freshText_(msg.body));
  if (!cmds.length) { log.push('no valid command in fresh text'); return {state: state, log: log}; }
  cmds.forEach(function (c) {
    var targets = [];
    if (c.cmd === 'POST_NOW') {
      var mv = postNow_(state, nowMs, 'owner replied POST NOW (' + msg.id + ')');
      state.postNowRequested = true;
      log.push(mv.length ? 'POST NOW: ' + mv.join(', ') + ' Bangkok' : 'POST NOW: nothing left to post');
      return;
    }
    if (c.cmd === 'APPROVE_ALL') {
      if (c.batch && c.batch !== state.batchId) { log.push('invalid: APPROVE ALL for other batch ' + c.batch); return; }
      targets = Object.keys(state.episodes).filter(function (k) { return state.episodes[k].status === 'PENDING'; });
      if (!targets.length) { log.push('APPROVE ALL: nothing pending'); }
    } else {
      if (/^E\d$/.test(c.episode)) c.episode = Object.keys(state.episodes).filter(function (k) { return k.slice(-3) === '-' + c.episode; })[0] || c.episode;
      var ep = state.episodes[c.episode];
      if (!ep) { log.push('invalid: unknown episode ' + c.episode); return; }
      if (c.revision === null) c.revision = ep.revision;
      if (ep.revision !== c.revision) { log.push('invalid: ' + c.episode + ' revision R' + c.revision + ' is not the reviewed R' + ep.revision); return; }
      targets = [c.episode];
    }
    targets.forEach(function (k) {
      var ep = state.episodes[k];
      if (nowMs >= ep.cutoffMs) { log.push('late: ' + k + ' cutoff passed, ' + c.cmd + ' not applied'); return; }
      if (ep.status !== 'PENDING') { log.push('duplicate: ' + k + ' already ' + ep.status); return; }
      var map = {APPROVE: 'APPROVED', APPROVE_ALL: 'APPROVED', REJECT: 'REJECTED', REVISE: 'REVISE_REQUESTED'};
      ep.status = map[c.cmd];
      ep.decision = {cmd: c.cmd, msgId: msg.id, at: nowMs, notes: c.notes || null,
                     approvedFingerprint: c.cmd.indexOf('APPROVE') === 0 ? ep.fingerprint : null};
      log.push(k + ' R' + ep.revision + ' -> ' + ep.status);
    });
  });
  return {state: state, log: log};
}

/** Owner override: approve every episode that has not been uploaded and slot it now, gap minutes apart,
 *  starting `lead` minutes from nowMs. Ignores cutoffs. Returns the moved episodes. Pure. */
function postNow_(state, nowMs, why, lead, gap) {
  lead = lead == null ? 15 : lead; gap = gap == null ? 15 : gap;
  var base = Math.ceil(nowMs / 60000) * 60000, i = 0, moved = [];
  Object.keys(state.episodes).sort().forEach(function (k) {
    var e = state.episodes[k];
    if (e.status === 'REJECTED' || e.youtube.mediaId || e.facebook.mediaId) return;   // rejected or already out: leave alone
    e.slotMs = base + (lead + gap * i++) * 60000; e.cutoffMs = nowMs;
    var b = new Date(e.slotMs + 7 * 3600000);                                           // Bangkok wall clock
    e.slotBkk = ('0' + b.getUTCHours()).slice(-2) + ':' + ('0' + b.getUTCMinutes()).slice(-2);
    e.status = 'APPROVED'; e.skipReason = null;
    ['youtube', 'facebook'].forEach(function (p) { e[p].attempts = 0; e[p].error = null; e[p].verifyTries = 0; });
    e.decision = {cmd: 'POST_NOW', msgId: null, at: nowMs, notes: why, approvedFingerprint: e.fingerprint};
    moved.push(k.slice(-2) + ' ' + e.slotBkk);
  });
  if (moved.length) { state.summarySent = false; state.mediaPurged = false; }
  return moved;
}

/** What the tick should do for each episode right now. Pure. */
function planActions_(state, nowMs) {
  var acts = [];
  Object.keys(state.episodes).forEach(function (k) {
    var ep = state.episodes[k];
    if (nowMs >= ep.cutoffMs && ep.status === 'PENDING') acts.push({type: 'SKIP', ep: k, reason: 'no approval before cutoff'});
    if (nowMs >= ep.cutoffMs && ep.status === 'REVISE_REQUESTED') acts.push({type: 'SKIP', ep: k, reason: 'revision requested; fresh approval needed for a new date/time'});
    if (ep.status === 'APPROVED' && nowMs >= ep.cutoffMs - 5 * 60000) {
      ['youtube', 'facebook'].forEach(function (p) {
        var d = ep[p];
        if (!d.mediaId && !d.uncertain && d.attempts < 3 && nowMs < ep.slotMs - 2 * 60000) acts.push({type: 'UPLOAD', ep: k, platform: p});
        if (d.uncertain) acts.push({type: 'RECONCILE', ep: k, platform: p});
        if (p === 'facebook' && d.mediaId && d.mode === 'fallback' && !d.finished && nowMs >= ep.slotMs - 6 * 60000) acts.push({type: 'FB_FINISH_AT_SLOT', ep: k});
      });
    }
    if (ep.status === 'APPROVED' && nowMs >= ep.slotMs + 3 * 60000) {
      ['youtube', 'facebook'].forEach(function (p) {
        if (ep[p].mediaId && !ep[p].verified && ep[p].verifyTries < 6) acts.push({type: 'VERIFY', ep: k, platform: p});
      });
    }
  });
  var last = Math.max.apply(null, Object.keys(state.episodes).map(function (k) { return state.episodes[k].slotMs; }));
  if (!state.summarySent && nowMs >= last + 12 * 60000) acts.push({type: 'SUMMARY'});
  // Free storage: once every slot is final (published+verified, skipped, or out of verify retries), delete the
  // day's video release. Race logs, seeds, course locks and the ledger stay, so a race can be re-rendered.
  var done = Object.keys(state.episodes).every(function (k) {
    var e = state.episodes[k];
    if (e.status !== 'APPROVED') return nowMs >= e.slotMs;
    return ['youtube', 'facebook'].every(function (p) { return e[p].verified || e[p].verifyTries >= 6 || (e[p].error && !e[p].mediaId); });
  });
  if (state.summarySent && !state.mediaPurged && done) acts.push({type: 'PURGE_MEDIA'});
  return acts;
}

function newBatchState_(manifest, threadId, prepMinutes) {
  var st = {batchId: manifest.batch_id, date: manifest.date, threadId: threadId, processed: [], episodes: {}, summarySent: false, log: []};
  manifest.episodes.forEach(function (e) {
    if (e.status !== 'READY') return;
    var slotMs = Date.parse(e.slot_utc);
    st.episodes[e.episode_id] = {
      revision: e.revision, slotMs: slotMs, slotBkk: e.slot_bkk, cutoffMs: slotMs - prepMinutes * 60000,
      status: 'PENDING', fingerprint: e.fingerprint || null, dir: e.dir, tag: e.race_tag || e.episode_id, experiment: e.experiment || null,
      youtube: {mediaId: null, attempts: 0, uncertain: false, verified: false, verifyTries: 0, url: null, error: null},
      facebook: {mediaId: null, attempts: 0, uncertain: false, verified: false, verifyTries: 0, url: null, error: null, mode: null, finished: false}
    };
  });
  return st;
}

/* ======================= Apps Script service layer ======================= */

function cfg_() {
  var p = PropertiesService.getScriptProperties().getProperties();
  p.PREP_MINUTES = +(p.PREP_MINUTES || 60);
  p.DRY_RUN = String(p.DRY_RUN || 'true') === 'true';
  p.FB_GRAPH_VERSION = p.FB_GRAPH_VERSION || 'v24.0';
  p.FB_SCHEDULING = p.FB_SCHEDULING || 'fallback';
  return p;
}

function loadState_(batchId) {
  var s = PropertiesService.getScriptProperties().getProperty('STATE_' + batchId);
  return s ? JSON.parse(s) : null;
}
function saveState_(st) {
  PropertiesService.getScriptProperties().setProperty('STATE_' + st.batchId, JSON.stringify(st));
}
function ledger_(row) {
  var c = cfg_();
  if (!c.LEDGER_SHEET_ID) return;
  var sh = SpreadsheetApp.openById(c.LEDGER_SHEET_ID).getSheetByName('ledger') || SpreadsheetApp.openById(c.LEDGER_SHEET_ID).insertSheet('ledger');
  sh.appendRow([new Date()].concat(row));
}

/* The renderer publishes each day's batch as a PRIVATE release of the private repo
 * (tag batch-YYYY-MM-DD, assets named E1__final.mp4, E1__metadata.json, ..., manifest.json last). */
function gh_(path, opt) {
  var c = cfg_(); opt = opt || {};
  return UrlFetchApp.fetch('https://api.github.com/repos/' + c.GITHUB_REPO + path, {method: opt.method || 'get',
    headers: {Authorization: 'Bearer ' + c.GITHUB_TOKEN, Accept: opt.accept || 'application/vnd.github+json'},
    followRedirects: opt.follow !== false, muteHttpExceptions: true});
}
function dayFolder_(date) {
  var r = gh_('/releases/tags/batch-' + date);
  if (r.getResponseCode() !== 200) return null;
  var rel = JSON.parse(r.getContentText());
  return rel.assets.some(function (a) { return a.name === 'manifest.json'; }) ? rel : null;   // manifest = upload complete
}
function fileIn_(rel, path) {
  var name = path.replace('/', '__'), a = rel.assets.filter(function (x) { return x.name === name; })[0];
  if (!a) return null;
  return {getBlob: function () {
    var r = gh_('/releases/assets/' + a.id, {accept: 'application/octet-stream', follow: false});
    if (r.getResponseCode() === 302 || r.getResponseCode() === 301) r = UrlFetchApp.fetch(r.getHeaders()['Location'] || r.getHeaders()['location']);
    if (r.getResponseCode() !== 200) throw new Error('asset ' + name + ' HTTP ' + r.getResponseCode());
    return r.getBlob().setName(name);
  }};
}

function todayBkk_() { return Utilities.formatDate(new Date(), TZ, 'yyyy-MM-dd'); }

/** 15:00 BKK: send ONE batch email with private previews attached. */
function dailyBatchJob() {
  var c = cfg_(), date = todayBkk_();
  var folder = dayFolder_(date);
  if (!folder) { notify_('[WMC] No batch for ' + date, 'The renderer did not deliver a batch folder for ' + date + '. All three slots will be skipped unless a batch arrives and is approved.'); return; }
  var manifest = JSON.parse(fileIn_(folder, 'manifest.json').getBlob().getDataAsString());
  if (loadState_(manifest.batch_id)) return;                       // never send twice
  var atts = [], rows = [], cmds = ['APPROVE ALL ' + manifest.batch_id];
  manifest.episodes.forEach(function (e) {
    if (e.status !== 'READY') { rows.push('<tr><td>' + e.episode_id + '</td><td colspan=5>NOT READY: ' + (e.error || e.failed_checks) + ' — slot will be skipped</td></tr>'); return; }
    var meta = JSON.parse(fileIn_(folder, e.dir + '/metadata.json').getBlob().getDataAsString());
    var prev = fileIn_(folder, e.dir + '/preview_720.mp4'), cover = fileIn_(folder, e.dir + '/cover.jpg');
    atts.push(prev.getBlob().setName(e.episode_id + '_R' + e.revision + '_preview.mp4'));
    atts.push(cover.getBlob().setName(e.episode_id + '_R' + e.revision + '_cover.jpg'));
    var slotMs = Date.parse(e.slot_utc), cutoff = new Date(slotMs - c.PREP_MINUTES * 60000);
    rows.push('<tr><td><b>' + e.episode_id + '</b></td><td>R' + e.revision + '</td><td>' + e.duration_s.toFixed(1) + ' s</td><td>' +
      Utilities.formatDate(new Date(slotMs), TZ, 'HH:mm') + ' Bangkok</td><td>' + Utilities.formatDate(cutoff, TZ, 'HH:mm') + ' Bangkok</td><td>' +
      '<b>YouTube title:</b> ' + esc_(meta.youtube.title) + '<br><b>YouTube description:</b><pre>' + esc_(meta.youtube.description) + '</pre>' +
      '<b>Facebook Reel text:</b><pre>' + esc_(meta.facebook.description) + '</pre></td></tr>');
    cmds.push('APPROVE ' + e.episode_id + ' ' + e.revision, 'REJECT ' + e.episode_id + ' ' + e.revision, 'REVISE ' + e.episode_id + ' ' + e.revision + ' <your notes>');
  });
  var html = '<p>World Marble Champion — approval batch <b>' + manifest.batch_id + '</b> for ' + date + '.</p>' +
    '<p>Full-length private previews (720p) and cover frames are attached. Each approval covers the exact video, copy, both platforms (YouTube Short + Facebook Reel) and the slot shown.</p>' +
    '<table border=1 cellpadding=6 style="border-collapse:collapse"><tr><th>Episode</th><th>Rev</th><th>Length</th><th>Slot</th><th>Approval deadline</th><th>Proposed copy</th></tr>' + rows.join('') + '</table>' +
    '<p>Reply in this thread with one command per line (copy-ready):</p><pre>' + cmds.join('\n') + '</pre>' +
    '<p>ตอบเป็นภาษาไทยได้: <b>อนุมัติทั้งหมด</b> · <b>อนุมัติ E1</b> · <b>ไม่อนุมัติ E2</b> · <b>แก้ E3 &lt;สิ่งที่ต้องการแก้&gt;</b></p>' +
    '<p>Missing, late or invalid replies mean the slot is skipped and reported. Quoted text, forwards and automatic replies are ignored.</p>';
  var subject = '[WMC] Approval needed: ' + manifest.batch_id + ' (' + date + ')';
  var draft = GmailApp.createDraft(c.APPROVER_EMAIL, subject, htmlToText_(html), {htmlBody: html, attachments: atts, name: 'World Marble Champion'});
  var msg = draft.send();
  var st = newBatchState_(manifest, msg.getThread().getId(), c.PREP_MINUTES);
  saveState_(st);
  ledger_([manifest.batch_id, 'EMAIL_SENT', msg.getId(), Object.keys(st.episodes).join(',')]);
}

function tick() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return;                                   // never run two ticks at once
  try {
    var c = cfg_();
    try { runRepoCommands_(c); } catch (err) { ledger_(['-', 'ERROR', 'repo commands', String(err)]); }
    activeBatchIds_().forEach(function (id) {
      var st = loadState_(id);
      if (st) tickBatch_(st, cfg_());
    });
  } finally { lock.releaseLock(); }
}

/** Today's and yesterday's batches (a late POST NOW reply may come on yesterday's mail), plus any batch an owner
 *  command re-opened (ACTIVE_BATCHES), until its media is purged. */
function activeBatchIds_() {
  var ids = [0, 1].map(function (d) { return 'B' + Utilities.formatDate(new Date(Date.now() - d * 86400000), TZ, 'yyyyMMdd'); });
  String(PropertiesService.getScriptProperties().getProperty('ACTIVE_BATCHES') || '').split(',').forEach(function (b) {
    if (b && ids.indexOf(b) < 0) ids.push(b);
  });
  return ids;
}
function setActive_(batchId, on) {
  var props = PropertiesService.getScriptProperties();
  var list = String(props.getProperty('ACTIVE_BATCHES') || '').split(',').filter(function (b) { return b && b !== batchId; });
  if (on) list.push(batchId);
  props.setProperty('ACTIVE_BATCHES', list.join(','));
}

/** Cloud command channel: the owner (or Claude, on the owner's word in chat) commits a JSON file to the private
 *  repo under commands/, e.g. commands/2026-12-20-post-now.json = {"action":"post_now","batch":"B20261219"}.
 *  Each file runs once; the ledger records it. No computer needed. */
function runRepoCommands_(c) {
  var r = gh_('/contents/commands');
  if (r.getResponseCode() !== 200) return;
  var props = PropertiesService.getScriptProperties(), done = JSON.parse(props.getProperty('CMD_DONE') || '[]');
  JSON.parse(r.getContentText()).filter(function (f) { return /\.json$/.test(f.name) && done.indexOf(f.sha) < 0; }).forEach(function (f) {
    done.push(f.sha); props.setProperty('CMD_DONE', JSON.stringify(done.slice(-200)));
    var body = gh_('/contents/commands/' + encodeURIComponent(f.name), {accept: 'application/vnd.github.raw'});
    var cmd = JSON.parse(body.getContentText());
    if (cmd.action !== 'post_now') { ledger_(['-', 'COMMAND', f.name, 'unknown action ' + cmd.action]); return; }
    var st = loadState_(cmd.batch);
    if (!st) { ledger_([cmd.batch, 'COMMAND', f.name, 'no such batch']); return; }
    var mv = postNow_(st, Date.now(), 'repo command ' + f.name, cmd.lead, cmd.gap);
    st.log.push(new Date().toISOString() + ' repo command ' + f.name + ': ' + mv.join(', '));
    saveState_(st); setActive_(st.batchId, true);
    props.setProperty('DRY_RUN', 'false');
    ledger_([st.batchId, 'POST_NOW', mv.join(' / ') + ' Bangkok', 'repo command ' + f.name]);
  });
}

function tickBatch_(st, c) {
  {
    var now = Date.now();
    // 1) parse fresh replies in the approval thread
    var thread = GmailApp.getThreadById(st.threadId);
    thread.getMessages().slice(1).forEach(function (m) {
      if (st.processed.indexOf(m.getId()) >= 0) return;
      var headers = {'Auto-Submitted': m.getHeader('Auto-Submitted'), 'Precedence': m.getHeader('Precedence'),
                     'X-Autoreply': m.getHeader('X-Autoreply'), 'X-Autorespond': m.getHeader('X-Autorespond'),
                     'Authentication-Results': m.getHeader('Authentication-Results')};
      if (/^\s*"?World Marble Champion"?\s*</.test(m.getFrom()) && senderAddress_(m.getFrom()) !== senderAddress_(c.APPROVER_EMAIL)) { st.processed.push(m.getId()); return; }   // our own messages in the thread (no userinfo scope needed)
      var r = applyReply_(st, {id: m.getId(), from: m.getFrom(), subject: m.getSubject(), headers: headers, body: m.getPlainBody(),
                               date: m.getDate().getTime(), threadId: thread.getId()}, c.APPROVER_EMAIL, m.getDate().getTime());
      r.log.forEach(function (l) { st.log.push(new Date().toISOString() + ' ' + l); ledger_([st.batchId, 'REPLY', m.getId(), l]); });
      Object.keys(st.episodes).forEach(function (k) {
        var e = st.episodes[k];
        if (e.status === 'REVISE_REQUESTED' && !e.reviseDispatched) { requestRevision_(k, e); e.reviseDispatched = true; }
      });
    });
    // 2) act
    planActions_(st, now).forEach(function (a) {
      try { act_(st, a, c); } catch (err) { st.log.push(new Date().toISOString() + ' ERROR ' + JSON.stringify(a) + ' ' + err); ledger_([st.batchId, 'ERROR', JSON.stringify(a), String(err)]); }
    });
    if (st.postNowRequested) { st.postNowRequested = false; setActive_(st.batchId, true); PropertiesService.getScriptProperties().setProperty('DRY_RUN', 'false'); }
    if (st.mediaPurged) setActive_(st.batchId, false);
    saveState_(st);
  }
}

function act_(st, a, c) {
  var ep = a.ep ? st.episodes[a.ep] : null;
  if (a.type === 'SKIP') {
    ep.status = 'SKIPPED'; ep.skipReason = a.reason;
    ledger_([st.batchId, 'SKIP', a.ep, a.reason]);
  } else if (a.type === 'UPLOAD') {
    if (ep.decision.approvedFingerprint !== ep.fingerprint) { ep.status = 'SKIPPED'; ep.skipReason = 'material change after approval'; return; }
    var d = ep[a.platform];
    d.attempts++;
    d.uncertain = true; saveState_(st);                            // if we die mid-call, reconcile before retrying
    var folder = dayFolder_(st.date);
    var meta = JSON.parse(fileIn_(folder, ep.dir + '/metadata.json').getBlob().getDataAsString());
    var blob = fileIn_(folder, ep.dir + '/final.mp4').getBlob();
    var res = a.platform === 'youtube' ? ytSchedule_(blob, meta, ep, c) : fbUpload_(blob, meta, ep, c);
    d.mediaId = res.id; d.mode = res.mode || null; d.finished = !!res.finished; d.uncertain = false; d.error = null;
    ledger_([st.batchId, 'SCHEDULED', a.ep, a.platform, res.id, res.mode || 'native']);
  } else if (a.type === 'RECONCILE') {
    var found = a.platform === 'youtube' ? ytFind_(ep.tag || a.ep, c) : fbFind_(ep.tag || a.ep, c);
    var d2 = ep[a.platform];
    d2.uncertain = false;
    if (found) { d2.mediaId = found; ledger_([st.batchId, 'RECONCILED', a.ep, a.platform, found]); }
    else ledger_([st.batchId, 'RECONCILED_NONE', a.ep, a.platform]);
  } else if (a.type === 'FB_FINISH_AT_SLOT') {
    var waitMs = ep.slotMs - Date.now();
    if (waitMs > 0 && waitMs < 5.5 * 60000) Utilities.sleep(waitMs);   // land on the exact minute
    var lateMin = (Date.now() - ep.slotMs) / 60000;
    if (lateMin > 10) { ep.facebook.error = 'fallback scheduler late by ' + lateMin.toFixed(1) + ' min: not published'; ep.facebook.finished = true; return; }
    fbFinish_(ep.facebook.mediaId, JSON.parse(fileIn_(dayFolder_(st.date), ep.dir + '/metadata.json').getBlob().getDataAsString()), 'PUBLISHED', null, c);
    ep.facebook.finished = true; ep.facebook.publishCallAt = Date.now();
  } else if (a.type === 'VERIFY') {
    var v = a.platform === 'youtube' ? ytVerify_(ep.youtube.mediaId, c) : fbVerify_(ep.facebook.mediaId, c);
    var d3 = ep[a.platform]; d3.verifyTries++;
    if (v.public) { d3.verified = true; d3.url = v.url; d3.publicAt = v.publicAt; ledger_([st.batchId, 'PUBLIC', a.ep, a.platform, v.url, v.publicAt]); }
    else d3.error = v.detail;
  } else if (a.type === 'PURGE_MEDIA') {
    purgeBatchMedia_(st); st.mediaPurged = true;
  } else if (a.type === 'SUMMARY') {
    sendSummary_(st, c); st.summarySent = true;
  }
}

/* ---------- YouTube via our own OAuth token, so the BRAND channel (World Marble Champion) can be chosen.
 * Apps Script's built-in authorization always acts as the personal channel of the script owner.
 * One-time: Script properties YT_CLIENT_ID, YT_CLIENT_SECRET (Google Cloud OAuth "Web application" client whose
 * redirect URI is https://script.google.com/macros/d/<SCRIPT_ID>/usercallback), then run ytAuthorize and open the URL. */
var YT_SCOPES = 'https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly https://www.googleapis.com/auth/yt-analytics.readonly';
function ytRedirectUri_() { return 'https://script.google.com/macros/d/' + ScriptApp.getScriptId() + '/usercallback'; }
function ytAuthorize() {
  var c = cfg_();
  var state = ScriptApp.newStateToken().withMethod('ytAuthCallback').withTimeout(3600).createToken();
  var url = 'https://accounts.google.com/o/oauth2/v2/auth?client_id=' + encodeURIComponent(c.YT_CLIENT_ID) +
    '&redirect_uri=' + encodeURIComponent(ytRedirectUri_()) + '&response_type=code&access_type=offline&prompt=' +
    encodeURIComponent('select_account consent') + '&include_granted_scopes=true&scope=' + encodeURIComponent(YT_SCOPES) + '&state=' + state;
  Logger.log('Open this URL, choose the World Marble Champion channel, and allow:\n' + url);
  return url;
}
function ytAuthCallback(e) {
  var c = cfg_();
  var r = UrlFetchApp.fetch('https://oauth2.googleapis.com/token', {method: 'post', muteHttpExceptions: true, payload: {
    code: e.parameter.code, client_id: c.YT_CLIENT_ID, client_secret: c.YT_CLIENT_SECRET, redirect_uri: ytRedirectUri_(), grant_type: 'authorization_code'}});
  var j = JSON.parse(r.getContentText());
  if (!j.refresh_token) return HtmlService.createHtmlOutput('Authorization failed: ' + esc_(r.getContentText().slice(0, 300)));
  var props = PropertiesService.getScriptProperties();
  props.setProperty('YT_REFRESH_TOKEN', j.refresh_token);
  CacheService.getScriptCache().put('yt_at', j.access_token, 3000);
  var ch = yt_('get', 'channels', {part: 'snippet', mine: true});
  var name = (ch.items || []).map(function (x) { return x.snippet.title; }).join(', ');
  ledger_(['SETUP', 'YT_AUTH', name]);
  return HtmlService.createHtmlOutput('<p style="font:16px sans-serif">YouTube connected to channel: <b>' + esc_(name) + '</b>. You can close this tab.</p>');
}
function ytAccessToken_() {
  var cache = CacheService.getScriptCache(), at = cache.get('yt_at');
  if (at) return at;
  var c = cfg_();
  if (!c.YT_REFRESH_TOKEN) throw new Error('YouTube not authorized: run ytAuthorize');
  var r = UrlFetchApp.fetch('https://oauth2.googleapis.com/token', {method: 'post', muteHttpExceptions: true, payload: {
    refresh_token: c.YT_REFRESH_TOKEN, client_id: c.YT_CLIENT_ID, client_secret: c.YT_CLIENT_SECRET, grant_type: 'refresh_token'}});
  var j = JSON.parse(r.getContentText());
  if (!j.access_token) throw new Error('YouTube token refresh failed: ' + r.getContentText().slice(0, 200));
  cache.put('yt_at', j.access_token, Math.max(60, (j.expires_in || 3600) - 300));
  return j.access_token;
}
function qs_(o) { return Object.keys(o).map(function (k) { return encodeURIComponent(k) + '=' + encodeURIComponent(o[k]); }).join('&'); }
function yt_(method, path, params, body, base) {
  var r = UrlFetchApp.fetch((base || 'https://www.googleapis.com/youtube/v3/') + path + '?' + qs_(params || {}), {method: method,
    headers: {Authorization: 'Bearer ' + ytAccessToken_()}, contentType: body ? 'application/json' : undefined,
    payload: body ? JSON.stringify(body) : undefined, muteHttpExceptions: true});
  var j = JSON.parse(r.getContentText() || '{}');
  if (r.getResponseCode() >= 300) throw new Error('YouTube ' + path + ' HTTP ' + r.getResponseCode() + ': ' + JSON.stringify(j.error || j).slice(0, 300));
  return j;
}
function ytInsert_(resource, blob) {
  var boundary = 'wmc' + Utilities.getUuid().replace(/-/g, '');
  var head = '--' + boundary + '\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n' + JSON.stringify(resource) +
             '\r\n--' + boundary + '\r\nContent-Type: video/mp4\r\n\r\n';
  var bytes = Utilities.newBlob(head).getBytes().concat(blob.getBytes()).concat(Utilities.newBlob('\r\n--' + boundary + '--').getBytes());
  var r = UrlFetchApp.fetch('https://www.googleapis.com/upload/youtube/v3/videos?uploadType=multipart&part=snippet,status', {method: 'post',
    contentType: 'multipart/related; boundary=' + boundary, payload: bytes, headers: {Authorization: 'Bearer ' + ytAccessToken_()}, muteHttpExceptions: true});
  var j = JSON.parse(r.getContentText() || '{}');
  if (r.getResponseCode() >= 300) throw new Error('YouTube upload HTTP ' + r.getResponseCode() + ': ' + JSON.stringify(j.error || j).slice(0, 300));
  return j;
}
function yta_(params) { return yt_('get', 'reports', params, null, 'https://youtubeanalytics.googleapis.com/v2/'); }

/* ---------- YouTube (official Data API v3) ---------- */
function ytSchedule_(blob, meta, ep, c) {
  if (c.DRY_RUN) return {id: 'dry-yt-' + meta.episode_id, mode: 'native'};
  var res = ytInsert_({
    snippet: {title: meta.youtube.title, description: meta.youtube.description + '\n\n' + (meta.race_tag || meta.episode_id), tags: meta.youtube.tags, categoryId: meta.youtube.categoryId},
    status: {privacyStatus: 'private', publishAt: new Date(ep.slotMs).toISOString(), selfDeclaredMadeForKids: false, containsSyntheticMedia: false}
  }, blob);
  return {id: res.id, mode: 'native'};
}
function ytFind_(episodeId, c) {
  if (c.DRY_RUN) return null;
  var ch = yt_('get', 'channels', {part: 'contentDetails', mine: true}).items[0];
  var up = ch.contentDetails.relatedPlaylists.uploads;
  var items = yt_('get', 'playlistItems', {part: 'snippet', playlistId: up, maxResults: 25}).items || [];
  for (var i = 0; i < items.length; i++) if ((items[i].snippet.description || '').indexOf(episodeId) >= 0) return items[i].snippet.resourceId.videoId;
  return null;
}
function ytVerify_(id, c) {
  if (c.DRY_RUN) return {public: true, url: 'https://youtube.com/shorts/' + id, publicAt: new Date().toISOString()};
  var v = (yt_('get', 'videos', {part: 'status,snippet', id: id}).items || [])[0];
  if (!v) return {public: false, detail: 'video not found'};
  return v.status.privacyStatus === 'public' ? {public: true, url: 'https://youtube.com/shorts/' + id, publicAt: v.snippet.publishedAt}
                                             : {public: false, detail: 'status ' + v.status.privacyStatus + ' / ' + v.status.uploadStatus};
}

/* ---------- Facebook Page Reels (official Graph API) ---------- */
function fbApi_(path, params, c, method) {
  var url = 'https://graph.facebook.com/' + c.FB_GRAPH_VERSION + '/' + path;
  params = params || {}; params.access_token = c.FB_PAGE_TOKEN;
  var opt = {method: method || 'post', muteHttpExceptions: true, payload: params};
  if ((method || 'post') === 'get') { url += '?' + Object.keys(params).map(function (k) { return k + '=' + encodeURIComponent(params[k]); }).join('&'); delete opt.payload; }
  var r = UrlFetchApp.fetch(url, opt), j = JSON.parse(r.getContentText());
  if (r.getResponseCode() >= 300 || j.error) throw new Error('Facebook ' + r.getResponseCode() + ': ' + JSON.stringify(j.error || j));
  return j;
}
function fbUpload_(blob, meta, ep, c) {
  if (c.DRY_RUN) return {id: 'dry-fb-' + meta.episode_id, mode: c.FB_SCHEDULING, finished: c.FB_SCHEDULING === 'native'};
  var start = fbApi_(c.FB_PAGE_ID + '/video_reels', {upload_phase: 'start'}, c);
  var bytes = blob.getBytes();
  var up = UrlFetchApp.fetch(start.upload_url, {method: 'post', muteHttpExceptions: true, contentType: 'application/octet-stream',
    headers: {Authorization: 'OAuth ' + c.FB_PAGE_TOKEN, offset: '0', file_size: String(bytes.length)}, payload: bytes});
  if (up.getResponseCode() >= 300) throw new Error('Facebook upload ' + up.getResponseCode() + ' ' + up.getContentText());
  if (c.FB_SCHEDULING === 'native') {
    fbFinish_(start.video_id, meta, 'SCHEDULED', Math.floor(ep.slotMs / 1000), c);
    return {id: start.video_id, mode: 'native', finished: true};
  }
  return {id: start.video_id, mode: 'fallback', finished: false};
}
function fbFinish_(videoId, meta, state, whenSec, c) {
  if (c.DRY_RUN) return;
  var p = {upload_phase: 'finish', video_id: videoId, video_state: state, description: meta.facebook.description + '\n' + (meta.race_tag || meta.episode_id), title: meta.facebook.title};
  if (whenSec) p.scheduled_publish_time = String(whenSec);
  return fbApi_(c.FB_PAGE_ID + '/video_reels', p, c);
}
function fbFind_(episodeId, c) {
  if (c.DRY_RUN) return null;
  var j = fbApi_(c.FB_PAGE_ID + '/video_reels', {fields: 'id,description', limit: '25'}, c, 'get');
  for (var i = 0; i < (j.data || []).length; i++) if ((j.data[i].description || '').indexOf(episodeId) >= 0) return j.data[i].id;
  return null;
}
function fbVerify_(id, c) {
  if (c.DRY_RUN) return {public: true, url: 'https://www.facebook.com/reel/' + id, publicAt: new Date().toISOString()};
  var j = fbApi_(id, {fields: 'status,permalink_url,published,created_time'}, c, 'get');
  var ok = j.published === true || (j.status && j.status.video_status === 'ready' && j.status.publishing_phase && j.status.publishing_phase.status === 'complete');
  return ok ? {public: true, url: 'https://www.facebook.com' + (j.permalink_url || ('/reel/' + id)), publicAt: j.created_time}
            : {public: false, detail: JSON.stringify(j.status || j)};
}

/* ---------- reports ---------- */
function sendSummary_(st, c) {
  var lines = ['World Marble Champion — delivery summary ' + st.batchId, ''];
  Object.keys(st.episodes).sort().forEach(function (k) {
    var e = st.episodes[k];
    lines.push(k + ' R' + e.revision + ' slot ' + e.slotBkk.substr(11, 5) + ' Bangkok: ' + e.status + (e.skipReason ? ' (' + e.skipReason + ')' : ''));
    ['youtube', 'facebook'].forEach(function (p) {
      var d = e[p];
      if (e.status !== 'APPROVED') return;
      var delay = d.publicAt ? Math.round((Date.parse(d.publicAt) - e.slotMs) / 60000) : null;
      lines.push('   ' + p + ': ' + (d.verified ? 'PUBLIC ' + d.url + ' at ' + Utilities.formatDate(new Date(d.publicAt), TZ, 'HH:mm') + (delay ? ' (' + delay + ' min vs slot)' : '') : 'NOT VERIFIED — ' + (d.error || 'unknown') + ' — ACTION NEEDED'));
    });
  });
  lines.push('', 'Replies log:'); st.log.slice(-30).forEach(function (l) { lines.push('  ' + l); });
  notify_('[WMC] Delivery summary ' + st.batchId, lines.join('\n'));
}
function notify_(subject, text) { GmailApp.sendEmail(cfg_().APPROVER_EMAIL, subject, text, {name: 'World Marble Champion'}); }
function requestRevision_(epId, ep) {
  var c = cfg_();
  ledger_([epId, 'REVISE', ep.decision.notes]);
  if (!c.GITHUB_TOKEN || !c.GITHUB_REPO) return;
  UrlFetchApp.fetch('https://api.github.com/repos/' + c.GITHUB_REPO + '/dispatches', {method: 'post', contentType: 'application/json',
    headers: {Authorization: 'Bearer ' + c.GITHUB_TOKEN, Accept: 'application/vnd.github+json'}, muteHttpExceptions: true,
    payload: JSON.stringify({event_type: 'wmc-revise', client_payload: {episode: epId, revision: ep.revision, notes: ep.decision.notes}})});
}

/* ---------- analytics (24 h and 7 d) ---------- */
function analyticsJob() {
  var c = cfg_(); if (c.DRY_RUN) return;
  var props = PropertiesService.getScriptProperties().getProperties();
  Object.keys(props).filter(function (k) { return k.indexOf('STATE_B') === 0; }).forEach(function (k) {
    var st = JSON.parse(props[k]);
    Object.keys(st.episodes).forEach(function (id) {
      var e = st.episodes[id];
      [['h24', 24], ['d7', 168]].forEach(function (w) {
        var due = e.slotMs + w[1] * 3600000;
        if (Date.now() < due || (e.analytics && e.analytics[w[0]])) return;
        e.analytics = e.analytics || {};
        e.analytics[w[0]] = {youtube: e.youtube.verified ? ytMetrics_(e.youtube.mediaId, st.date) : 'not published',
                             facebook: e.facebook.verified ? fbMetrics_(e.facebook.mediaId, c) : 'not published'};
        ledger_([id, 'ANALYTICS_' + w[0], JSON.stringify(e.analytics[w[0]])]);
      });
    });
    PropertiesService.getScriptProperties().setProperty(k, JSON.stringify(st));
  });
  cleanupJob_();
}
/** Delete the day's private video release (and its tag) from GitHub after publishing. */
function purgeBatchMedia_(st) {
  var r = gh_('/releases/tags/batch-' + st.date);
  if (r.getResponseCode() === 200) {
    var rel = JSON.parse(r.getContentText());
    var d = gh_('/releases/' + rel.id, {method: 'delete'});
    gh_('/git/refs/tags/batch-' + st.date, {method: 'delete'});
    ledger_([st.batchId, 'MEDIA_PURGED', 'release batch-' + st.date + ' HTTP ' + d.getResponseCode()]);
  } else ledger_([st.batchId, 'MEDIA_PURGED', 'release already gone']);
  // approval mail carries 720p previews: move it to Trash now that the day is final (Gmail empties Trash after 30 days)
  try { GmailApp.getThreadById(st.threadId).moveToTrash(); } catch (e) {}
}
/** Storage hygiene so the free 15 GB Google quota never fills: sent
 *  approval mails > 30 days (both go to Trash), batch state > 9 days (after the 7-day analytics). */
function cleanupJob_() {
  // batch releases older than 21 days are deleted by the GitHub workflow itself
  GmailApp.search('in:sent subject:"[WMC] Approval needed" older_than:30d').forEach(function (t) { t.moveToTrash(); });
  var props = PropertiesService.getScriptProperties();
  Object.keys(props.getProperties()).forEach(function (k) {
    if (k.indexOf('STATE_B') !== 0) return;
    var st = JSON.parse(props.getProperty(k));
    if (Date.now() - Date.parse(st.date) > 9 * 86400000) { ledger_([st.batchId, 'ARCHIVE_STATE', JSON.stringify(st).slice(0, 45000)]); props.deleteProperty(k); }
  });
}
function ytMetrics_(videoId, date) {
  try {
    var r = yta_({ids: 'channel==MINE', startDate: date, endDate: Utilities.formatDate(new Date(), TZ, 'yyyy-MM-dd'),
      metrics: 'views,averageViewDuration,averageViewPercentage,likes,comments,shares,subscribersGained', filters: 'video==' + videoId});
    var ret = yta_({ids: 'channel==MINE', startDate: date, endDate: Utilities.formatDate(new Date(), TZ, 'yyyy-MM-dd'),
      metrics: 'audienceWatchRatio', dimensions: 'elapsedVideoTimeRatio', filters: 'video==' + videoId});
    return {totals: r.rows ? r.rows[0] : 'no data yet', columns: r.columnHeaders.map(function (h) { return h.name; }), retention: ret.rows || 'no data yet'};
  } catch (e) { return 'unavailable: ' + e; }
}
function fbMetrics_(videoId, c) {
  try { return fbApi_(videoId + '/video_insights', {}, c, 'get').data.map(function (m) { return {name: m.name, values: m.values}; }); }
  catch (e) { return 'unavailable: ' + e; }
}

/** Monday: compare experiment arms on 24 h data; keep / retest / drop. Never touches race rules. */
function weeklyReport() {
  var props = PropertiesService.getScriptProperties().getProperties(), arms = {};
  Object.keys(props).filter(function (k) { return k.indexOf('STATE_B') === 0; }).forEach(function (k) {
    var st = JSON.parse(props[k]);
    if (Date.now() - Date.parse(st.date) > 8 * 86400000) return;
    Object.keys(st.episodes).forEach(function (id) {
      var e = st.episodes[id], a = e.analytics && e.analytics.h24;
      if (!e.experiment || !a || typeof a.youtube !== 'object' || !a.youtube.totals || typeof a.youtube.totals === 'string') return;
      var key = e.experiment.variable + ':' + e.experiment.arm;
      var col = a.youtube.columns.indexOf('averageViewPercentage');
      (arms[key] = arms[key] || []).push(a.youtube.totals[col]);
    });
  });
  notify_('[WMC] Weekly improvement report', weeklyDecision_(arms));
}
function weeklyDecision_(arms) {
  var keys = Object.keys(arms); if (!keys.length) return 'No experiment data with 24 h YouTube analytics this week (missing data is labelled, not guessed).';
  var mean = function (a) { return a.reduce(function (x, y) { return x + y; }, 0) / a.length; };
  var lines = keys.map(function (k) { return k + ': n=' + arms[k].length + ', avg view % = ' + mean(arms[k]).toFixed(1); });
  if (keys.length === 2 && arms[keys[0]].length >= 6 && arms[keys[1]].length >= 6) {
    var a = mean(arms[keys[0]]), b = mean(arms[keys[1]]), rel = Math.abs(a - b) / Math.max(a, b);
    lines.push(rel >= 0.10 ? 'KEEP ' + (a > b ? keys[0] : keys[1]) : rel < 0.03 ? 'DROP (no meaningful difference)' : 'RETEST next week (difference ' + (rel * 100).toFixed(1) + '%)');
  } else lines.push('RETEST: fewer than 6 published episodes per arm.');
  lines.push('Posting times, approval rules and fair-simulation rules are unchanged.');
  return lines.join('\n');
}

/* ---------- setup helpers ---------- */
/** Read-only health check: GitHub release access, Facebook Page token, YouTube channel. Posts nothing. */
function checkConnections() {
  var c = cfg_(), out = [];
  try { var r = gh_('/releases?per_page=1'); out.push('GitHub: HTTP ' + r.getResponseCode()); } catch (e) { out.push('GitHub: ' + e); }
  try {
    var f = UrlFetchApp.fetch('https://graph.facebook.com/' + c.FB_GRAPH_VERSION + '/me?fields=id,name&access_token=' + encodeURIComponent(c.FB_PAGE_TOKEN || ''), {muteHttpExceptions: true});
    var j = JSON.parse(f.getContentText());
    out.push('Facebook: HTTP ' + f.getResponseCode() + ' ' + (j.name ? j.name + ' (' + j.id + ')' : JSON.stringify(j.error && {code: j.error.code, message: j.error.message})));
    if (j.id && j.id !== c.FB_PAGE_ID) { PropertiesService.getScriptProperties().setProperty('FB_PAGE_ID', j.id); out.push('FB_PAGE_ID corrected to ' + j.id); }
    var d = UrlFetchApp.fetch('https://graph.facebook.com/' + c.FB_GRAPH_VERSION + '/debug_token?input_token=' + encodeURIComponent(c.FB_PAGE_TOKEN || '') + '&access_token=' + encodeURIComponent(c.FB_PAGE_TOKEN || ''), {muteHttpExceptions: true});
    var dj = (JSON.parse(d.getContentText()).data) || {};
    out.push('FB token: type=' + dj.type + ' expires=' + (dj.expires_at === 0 ? 'never' : dj.expires_at) + ' scopes=' + (dj.scopes || []).join(','));
  } catch (e) { out.push('Facebook: ' + e); }
  try { var ch = yt_('get', 'channels', {part: 'snippet', mine: true}); out.push('YouTube: ' + (ch.items || []).map(function (x) { return x.snippet.title + ' ' + (x.snippet.customUrl || ''); }).join('; ')); } catch (e) { out.push('YouTube: ' + e); }
  Logger.log(out.join('\n'));
  return out;
}
/** One-off (owner-requested 2026-12-15): publish today's approved batch at 17:00 / 17:15 / 17:44 Bangkok and go live. */
function goLiveToday() {
  var times = ['17:00', '17:15', '17:44'], date = todayBkk_(), props = PropertiesService.getScriptProperties();
  var key = Object.keys(props.getProperties()).filter(function (k) { return k.indexOf('STATE_B' + date.replace(/-/g, '')) === 0; })[0];
  var st = JSON.parse(props.getProperty(key)), now = Date.now();
  Object.keys(st.episodes).sort().forEach(function (k, i) {
    var e = st.episodes[k];
    e.slotMs = Date.parse(date + 'T' + times[i] + ':00+07:00'); e.slotBkk = times[i]; e.cutoffMs = Math.min(e.cutoffMs, now);
  });
  st.log.push(new Date().toISOString() + ' slots moved to ' + times.join('/') + ' by owner request; DRY_RUN=false');
  props.setProperty(key, JSON.stringify(st));
  props.setProperty('DRY_RUN', 'false');
  ledger_([st.batchId, 'GO_LIVE', 'slots ' + times.join(' / ') + ' Bangkok', 'DRY_RUN=false']);
  Logger.log(JSON.stringify(Object.keys(st.episodes).map(function (k) { return [k, st.episodes[k].status, st.episodes[k].slotBkk]; })));
}
/** Owner asked in chat to post today's episodes now: every episode not yet uploaded is approved and slotted
 *  15 minutes apart starting 15 minutes from now. Run once, then run tick. */
function postNowToday() {
  var date = todayBkk_(), st = loadState_('B' + date.replace(/-/g, ''));
  var mv = postNow_(st, Date.now(), 'owner request in chat');
  saveState_(st); setActive_(st.batchId, true);
  PropertiesService.getScriptProperties().setProperty('DRY_RUN', 'false');
  ledger_([st.batchId, 'POST_NOW', mv.join(' / ') + ' Bangkok', 'owner request in chat']);
  Logger.log(JSON.stringify(mv));
}
/** Run ONCE after pasting the code: fills safe defaults, creates the ledger sheet, installs triggers. */
function setup() {
  var props = PropertiesService.getScriptProperties(), p = props.getProperties();
  var defaults = {APPROVER_EMAIL: 'karoonaiagent7@yahoo.com', PREP_MINUTES: '60', DRY_RUN: 'true', FB_SCHEDULING: 'fallback', FB_GRAPH_VERSION: 'v24.0'};
  Object.keys(defaults).forEach(function (k) { if (!p[k]) props.setProperty(k, defaults[k]); });
  if (!p.LEDGER_SHEET_ID) {
    var ss = SpreadsheetApp.create('WMC Ledger');
    ss.getSheets()[0].setName('ledger').appendRow(['time', 'batch / episode', 'event', 'detail', 'extra']);
    props.setProperty('LEDGER_SHEET_ID', ss.getId());
  }
  installTriggers();
  var c = cfg_(), missing = ['GITHUB_REPO', 'GITHUB_TOKEN', 'FB_PAGE_ID', 'FB_PAGE_TOKEN'].filter(function (k) { return !c[k]; });
  Logger.log('Setup done. DRY_RUN=' + c.DRY_RUN + '. Ledger: https://docs.google.com/spreadsheets/d/' + c.LEDGER_SHEET_ID +
    (missing.length ? '. Still missing: ' + missing.join(', ') : '. All properties present.'));
}
function installTriggers() {
  ScriptApp.getProjectTriggers().forEach(function (t) { ScriptApp.deleteTrigger(t); });
  ScriptApp.newTrigger('dailyBatchJob').timeBased().atHour(15).nearMinute(0).everyDays(1).inTimezone(TZ).create();
  ScriptApp.newTrigger('tick').timeBased().everyMinutes(5).create();
  ScriptApp.newTrigger('analyticsJob').timeBased().atHour(9).everyDays(1).inTimezone(TZ).create();
  ScriptApp.newTrigger('weeklyReport').timeBased().onWeekDay(ScriptApp.WeekDay.MONDAY).atHour(10).inTimezone(TZ).create();
}
function esc_(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }
function htmlToText_(h) { return h.replace(/<br>|<\/tr>|<\/p>/g, '\n').replace(/<[^>]+>/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&'); }

if (typeof module !== 'undefined') module.exports = {postNow_: postNow_, senderAddress_: senderAddress_, freshText_: freshText_, isAutoOrForward_: isAutoOrForward_,
  authPassed_: authPassed_, parseCommands_: parseCommands_, applyReply_: applyReply_, planActions_: planActions_, newBatchState_: newBatchState_,
  act_: act_, SLOTS: SLOTS};
