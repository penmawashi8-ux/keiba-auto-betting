// 購入まわりの安全確認: node test_web.js
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const ID = '202606010101', OTHER = '202606010102';
const body = id => ({race_id: id, status: 'middle', data: {odds: {1: {'01': ['2.0', '', '1'], '02': ['4.0', '', '2'], '03': ['9.0', '', '3'], '04': ['-1.0', '', '9']}}}});

function page(oddsReply) {
  const els = {}, alerts = [], puts = [];
  const el = id => els[id] = els[id] || {style: {}, value: '', innerHTML: '', textContent: ''};
  Object.assign(el('raceDate'), {value: '2026-01-04'}); el('raceVenue').value = '06'; el('raceNum').value = '01';
  const c = {console: {log() {}, warn() {}}, URLSearchParams, Date, setTimeout, VENUE_CODES: {}, cachedPortfolio: null,
    currentMode: 'direct', alert: m => alerts.push(m), prompt: () => null, btoa,
    localStorage: {getItem: () => null, setItem() {}}, document: {getElementById: el, addEventListener() {}},
    fetch: async (url, o) => {
      if (url.includes('kaisai.json')) return {json: async () => ({20260104: {'06': {sample_race_id: ID}}})};
      if (url.includes('api_get_jra_odds')) return oddsReply();
      if (url.includes('bets.json')) { puts.push(o); return {status: 200, json: async () => ({})}; }
      throw new Error('unexpected ' + url);
    }};
  c.window = c; c.location = {search: ''};
  vm.createContext(c);
  for (const f of ['script2a.js', 'script2b.js']) vm.runInContext(fs.readFileSync(f, 'utf8'), c);
  return {c, el, alerts, puts};
}

async function scriptable(info) {
  let opened = false, warned = false;
  class WebView { async loadURL() { opened = true; throw new Error('stop'); } }
  class Alert { async present() { warned = true; } }
  class Request { async loadJSON() { return info; } }
  const c = {WebView, Alert, Request, Keychain: {get: () => 'x'}, log() {}, Date, Timer: {}};
  await vm.runInNewContext('(async()=>{' + fs.readFileSync('umaca_auto.js', 'utf8') + '})()', c).catch(e => assert.equal(e.message, 'stop'));
  return {opened, warned};
}
const jst = (min) => new Date(Date.now() + 9 * 3600e3 + min * 60e3).toISOString().slice(0, 16).replace('T', ' ');

(async () => {
  let p = page(async () => ({ok: true, json: async () => body(ID)}));
  await p.c.handleFetchOdds();
  assert.equal(p.c.cachedPortfolio.raceId, ID, '選んだレースの買い目になる');
  p.el('raceIdDirect').value = OTHER; p.c.goToUmaca();
  assert.equal(p.puts.length, 0); assert.match(p.alerts[0], /違います/);

  p = page(async () => ({ok: false, status: 500}));
  p.c.cachedPortfolio = {found: true};
  await p.c.handleFetchOdds();
  assert.equal(p.c.cachedPortfolio, null, '取得失敗なら買い目を残さない');

  p = page(async () => ({ok: true, json: async () => ({status: 'middle', data: {odds: {}}})}));
  await p.c.handleFetchOdds();
  assert.equal(p.c.cachedPortfolio, null, 'オッズが空なら買い目を作らない');
  assert.throws(() => p.c.parseOdds(body(OTHER), ID), /別レース/);

  const base = {venue: '中山', race_num: 1, top1_horse_num: 3};
  assert.deepEqual(await scriptable({...base, updated_at: '2026-04-05 13:20', start_time: '13:25'}), {opened: false, warned: true});
  assert.deepEqual(await scriptable({...base, updated_at: jst(-1), start_time: jst(-1).slice(11)}), {opened: false, warned: true});
  const soon = jst(8);
  if (soon.slice(0, 10) === jst(0).slice(0, 10)) // 日付をまたぐ時間帯は対象外
    assert.deepEqual(await scriptable({...base, updated_at: jst(0), start_time: soon.slice(11)}), {opened: true, warned: false});
  console.log('OK');
})().catch(e => { console.error(e); process.exit(1); });
