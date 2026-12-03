{
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pct = (p, d = 0) => p == null ? '–' : (p * 100).toFixed(d) + '%';
const odd = v => v == null ? '–' : Number(v).toFixed(2);
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
};

const S = {
  leagues: [], loaded: new Map(), order: [], open: new Set(), tableKey: null,
  crit: Object.assign({market: true, goals: true, table: true, form: true, injuries: false, auto: true, fs: 1, ts: 1, is: 1}, store.get('crit2', {})),
  my: store.get('myOdds', {}), src: store.get('src', 'yabanci'),
  extra: new Map(), daily: null, hist: null, seenValue: new Set(store.get('seen', [])),
  w: store.get('w', 0.6), favs: new Set(store.get('favs', [])), coupons: [], csum: null, cid: store.get('cid', null), openCp: new Set(),
  presets: store.get('presets', {}), status: null,
};

const MARKETS = [['1X2', 'Maç sonucu', 1], ['Alt/Üst', 'Alt/Üst', 1], ['KG', 'Karşılıklı gol', 1], ['Çifte şans', 'Çifte şans', 1],
  ['İlk yarı', 'İlk yarı gol', 0], ['İY/MS', 'İY/MS', 0], ['Kesin skor', 'Kesin skor', 0]];
const MAIN_MARKETS = new Set(['1X2', 'Alt/Üst', 'KG', 'Çifte şans', 'İlk yarı']);

// ------------------------------------------------------------ yardımcılar
function toast(msg, action, kind) {
  const t = $('#toast');
  t.className = 'toast on' + (kind ? ' ' + kind : '');
  t.innerHTML = `<span>${esc(msg)}</span>` + (action ? `<button id="toastAct">${esc(action.label)}</button>` : '');
  toast.act = action?.fn || null;
  clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.remove('on'), action ? 5000 : 3200);
}
function markAdded() {
  const cur = S.coupons.find(c => c.id === S.cid), keys = new Set((cur?.items || []).map(i => i.event_id + '|' + i.code));
  const mids = new Set((cur?.items || []).map(i => i.event_id));
  for (const b of document.querySelectorAll('[data-add],[data-daily]')) {
    let k = b.dataset.add;
    if (!k && b.dataset.daily && S.daily) { const [i, j] = b.dataset.daily.split('|').map(Number); const it = S.daily.tiers[Object.keys(S.daily.tiers)[i]]?.items[j]; k = it ? it.match.id + '|' + it.pick.code : ''; }
    const on = keys.has(k), other = !on && k && mids.has(k.split('|')[0]);
    b.classList.toggle('added', on);
    b.title = on ? 'Bu seçim kuponda' : other ? 'Bu maçtan kuponda başka bir seçim var' : 'Kupona ekle';
  }
}
let markQ = false;
new MutationObserver(() => { if (!markQ) { markQ = true; requestAnimationFrame(() => { markQ = false; markAdded(); }); } })
  .observe(document.body, {childList: true, subtree: true});
function openSlip() { S.pmode = 'slip'; renderPanel(); openPanel(); $('#toast').classList.remove('on'); }
function bumpSlip() { const b = $('#slipBtn'); b.classList.remove('bump'); void b.offsetWidth; b.classList.add('bump'); }
async function api(url, opt) {
  const r = await fetch(url, opt);
  let js = null; try { js = await r.json(); } catch {}
  if (!r.ok) throw new Error(js?.detail || `Sunucu hatası (${r.status})`);
  return js;
}
function fmtTime(iso) {
  const d = new Date(iso), now = new Date();
  const day = new Date(d.getFullYear(), d.getMonth(), d.getDate()), today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diff = Math.round((day - today) / 864e5);
  const hm = d.toLocaleTimeString('tr-TR', {hour: '2-digit', minute: '2-digit'});
  const lab = diff === 0 ? 'Bugün' : diff === 1 ? 'Yarın' : d.toLocaleDateString('tr-TR', {day: 'numeric', month: 'short', weekday: 'short'});
  return [hm, lab];
}
function ago(t) {
  const m = Math.round((Date.now() / 1000 - t) / 60);
  return m < 1 ? 'az önce' : m < 60 ? `${m} dk önce` : `${Math.round(m / 60)} sa önce`;
}

// ------------------------------------------------------------ model (istemci tarafında yeniden harmanlama)
function compute(m, w) {
  if (m.error) return null;
  const mk = m.market, pm = m.poisson;
  const we = !S.crit.market ? 0 : (pm.source !== 'oran' || m.adjusted) ? w : 1;
  const bl = (a, b) => a == null ? b : b == null ? a : we * a + (1 - we) * b;
  const mh = mk.h2h?.fair, h2h = [0, 1, 2].map(i => bl(mh?.[i], pm.h2h[i]));
  const mo = mk.totals?.fair?.[0], over = bl(mo, pm.over);
  const line = m.line, picks = [];
  const add = (market, code, label, prob, best, mp, pp) => {
    const mine = S.my[m.id + '|' + code];
    const price = mine || (S.src === 'iddaa' ? null : best?.price ?? null), edge = price ? price * prob - 1 : null;
    picks.push({market, code, label, prob, mp, pp, fair: prob > 0 ? 1 / prob : null, price, mine: !!mine,
      foreign: best?.price ?? null, bookmaker: mine ? 'iddaa (sizin)' : price ? best?.bookmaker ?? null : null,
      edge, kelly: edge > 0 ? edge / (price - 1) : 0});
  };
  const hb = mk.h2h?.best || [], tb = mk.totals?.best || [];
  add('1X2', '1', 'Ev sahibi', h2h[0], hb[0], mh?.[0], pm.h2h[0]);
  add('1X2', 'X', 'Beraberlik', h2h[1], hb[1], mh?.[1], pm.h2h[1]);
  add('1X2', '2', 'Deplasman', h2h[2], hb[2], mh?.[2], pm.h2h[2]);
  add('Alt/Üst', 'Ü' + line, `${line} Üst`, over, tb[0], mo, pm.over);
  add('Alt/Üst', 'A' + line, `${line} Alt`, 1 - over, tb[1], mo == null ? null : 1 - mo, 1 - pm.over);
  add('KG', 'KG+', 'Karşılıklı gol var', pm.btts, null, null, pm.btts);
  add('KG', 'KG-', 'Karşılıklı gol yok', 1 - pm.btts, null, null, 1 - pm.btts);
  add('Çifte şans', '1X', '1X', h2h[0] + h2h[1], null);
  add('Çifte şans', 'X2', 'X2', h2h[1] + h2h[2], null);
  add('Çifte şans', '12', '12', h2h[0] + h2h[2], null);
  if (pm.htft) {
    add('İlk yarı', 'İY0.5Ü', 'İlk yarı 0.5 üst', pm.ht_over05, null, null, pm.ht_over05);
    add('İlk yarı', 'İY1.5Ü', 'İlk yarı 1.5 üst', pm.ht_over15, null, null, pm.ht_over15);
    for (const [k, v] of Object.entries(pm.htft)) add('İY/MS', 'İYMS:' + k, 'İY/MS ' + k, v, null, null, v);
    for (const s of pm.top_scores.slice(0, 3)) add('Kesin skor', 'KS:' + s.score, 'Kesin skor ' + s.score, s.p, null, null, s.p);
  }
  const val = picks.filter(p => p.edge != null && p.edge > 0);
  const sugg = val.length ? val.reduce((a, b) => b.edge > a.edge ? b : a)
    : picks.filter(p => p.price).reduce((a, b) => b.prob > a.prob ? b : a, picks[0]);
  return {h2h, over, picks, sugg, we};
}
function allMatches() {
  const out = [];
  for (const k of S.order) {
    const L = S.loaded.get(k); if (!L || L.error) continue;
    for (const m of L.matches) { const c = compute(m, S.w); if (c) out.push({L, m, c}); }
  }
  return out;
}

// ------------------------------------------------------------ durum
async function loadStatus() {
  try { S.status = await api('/api/status'); } catch (e) { toast(e.message); return; }
  renderMode(); renderChips();
}
function quotaPill(name, short, q, total, note) {
  const rem = q ? parseInt(q.remaining, 10) : NaN;
  const tot = total || (q && q.used != null ? rem + parseInt(q.used, 10) : NaN);
  if (!q || isNaN(rem)) return `<span class="qpill" title="${esc(note)}"><span class="ql">${esc(name)}</span><b>?</b></span>`;
  const r = isFinite(tot) && tot > 0 ? rem / tot : 1, lvl = r < .2 ? 'low' : r < .5 ? 'mid' : 'ok';
  return `<span class="qpill ${lvl}" title="${esc(note)} Kalan ${rem}${isFinite(tot) ? ' / ' + tot : ''}.">
    <span class="ql"><span class="long">${esc(name)}</span><span class="short">${esc(short)}</span></span>
    <b>${rem}</b>${isFinite(tot) ? `<small>/${tot}</small>` : ''}
    <i class="qbar"><i style="width:${Math.max(3, Math.min(100, r * 100)).toFixed(0)}%"></i></i></span>`;
}
function renderChips(q) {
  const s = S.status; if (!s) return;
  if (q) S.quota = q;
  q = S.quota || s.quota || {};
  let html;
  if (s.demo && !s.has_key) html = '<span class="qpill demo" title="API anahtarı girilmedi; örnek veriler gösteriliyor, istek harcanmıyor.">Demo verisi · istek harcanmıyor</span>';
  else {
    const fl = q.football && q.football.limit ? parseInt(q.football.limit, 10) : NaN;
    html = quotaPill('Oran API', 'Oran', q.odds, NaN, 'The Odds API: ücretsiz planda ayda 500 kredi, her ay yenilenir. Bir lig yüklemek bölge başına 2 kredi.')
      + quotaPill('API-Football', 'İst.', q.football, fl, 'API-Football: ücretsiz planda günde 100 istek, her gün yenilenir.');
  }
  renderModeChip();
  $('#chips').innerHTML = `<button class="quota" id="quotaBtn" title="Kalan istek haklarını yenile (istek harcamaz)">${html}</button>`;
  $('#quotaHint').textContent = !s.has_key ? 'Demo modundasınız. Gerçek oranlar için Ayarlar\'dan API anahtarlarını girin.'
    : s.mode === 'demo' ? 'Demo modu: örnek veri, kredi harcanmaz.'
    : s.mode === 'kayitli' ? 'Kayıtlı mod: kayıtlı gerçek veri kullanılır, kredi harcanmaz. Verisi olmayan ligi bir kez canlı çekebilirsiniz.'
    : `Canlı mod: her lig yüklemesi yaklaşık ${credits()} kredi harcar; ${s.odds_ttl} dk önbellekte tutulur.`;
}
function credits() { return 2 * (S.status?.regions || 'eu').split(',').length; }
const MODE_INFO = {
  demo: 'Örnek veri. Hiç kredi harcamaz.',
  kayitli: 'Daha önce çekilmiş gerçek veri. Hiç kredi harcamaz; verisi olmayan ligi bir kez canlı çekebilirsiniz.',
  canli: 'Servisten güncel veri. Önbellek süresi dolunca kredi harcar.',
};
function renderModeChip() {
  const q = S.quota || S.status?.quota || {}, m = S.mode || 'demo';
  const lab = {demo: 'Demo', kayitli: 'Kayıtlı', canli: 'Canlı'}[m];
  const parts = [`<i class="mdot m-${m}"></i><b>${lab}</b>`];
  if (m !== 'demo' || S.status?.has_key) {
    if (q.odds?.remaining != null) parts.push(`<span>Oran ${esc(q.odds.remaining)}</span>`);
    if (q.football?.remaining != null) parts.push(`<span>İst. ${esc(q.football.remaining)}</span>`);
  }
  $('#modeChip').innerHTML = parts.join('');
  const hint = $('#modeHint'); if (hint) hint.textContent = MODE_INFO[m] || '';
}
function renderMode() {
  S.mode = S.status?.mode || 'demo';
  renderModeChip();
  $('#modeSel').innerHTML = [['demo', 'Demo'], ['kayitli', 'Kayıtlı'], ['canli', 'Canlı']].map(([k, l]) =>
    `<button data-mode="${k}" class="${S.mode === k ? 'on' : ''} m-${k}" title="${esc(MODE_INFO[k])}" aria-pressed="${S.mode === k}">${l}</button>`).join('');
}
async function setMode(mode) {
  if (mode === S.mode) return;
  if (mode !== 'demo' && !S.status?.has_key) { toast('Kayıtlı ve canlı mod için önce Ayarlar\'dan The Odds API anahtarını girin.'); $('#setBtn').click(); return; }
  try {
    S.status = await api('/api/settings', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({data_mode: mode})});
  } catch (e) { toast(e.message); return; }
  renderMode(); renderChips();
  toast({demo: 'Demo modu: örnek veri, kredi harcanmaz', kayitli: 'Kayıtlı mod: kayıtlı gerçek veri, kredi harcanmaz', canli: 'Canlı mod: güncel veri, kredi harcar'}[mode]);
  S.loaded.clear(); S.order = []; S.tableKey = null; S.sel = null; S.daily = null; S.hist = null; S.focus = null;
  await loadLeagues(); renderAll(); loadCoupons();
}
async function refreshQuota(showToast) {
  try {
    const js = await api('/api/quota?refresh=true');
    renderChips(js.quota);
    const errs = Object.values(js.errors || {});
    if (showToast) toast(errs.length ? errs[0] : 'Kalan istek hakları güncellendi');
  } catch (e) { if (showToast) toast(e.message); }
}

// ------------------------------------------------------------ lig listesi
async function loadLeagues(refresh = false) {
  try {
    const js = await api('/api/leagues' + (refresh ? '?refresh=true' : ''));
    S.leagues = js.leagues; renderLeagues();
    if (!S.order.length) {
      const first = [...S.favs].filter(k => S.leagues.some(l => l.key === k));
      const start = first.length ? first.slice(0, 3) : (js.demo ? S.leagues.slice(0, 2).map(l => l.key) : []);
      for (const k of start) await loadLeague(k);
      if (!start.length) renderMatches();
    }
  } catch (e) {
    $('#leagueList').innerHTML = `<p class="warn err">${esc(e.message)}</p>`;
    renderMatches();
  }
}
function renderLeagues() {
  const q = $('#leagueSearch').value.trim().toLocaleLowerCase('tr');
  const list = S.leagues.filter(l => !q || `${l.name} ${l.country} ${l.title}`.toLocaleLowerCase('tr').includes(q));
  const favs = list.filter(l => S.favs.has(l.key));
  const groups = [];
  if (favs.length) groups.push(['Favoriler', favs]);
  const by = new Map();
  for (const l of list) { if (!by.has(l.country)) by.set(l.country, []); by.get(l.country).push(l); }
  groups.push(...by);
  const n = S.order.length;
  const all = n ? `<div class="lg all ${S.focus ? '' : 'on'}"><button class="name" data-league="*"><span>Tüm yüklü ligler</span><span class="tag">${n}</span></button></div>` : '';
  $('#leagueList').innerHTML = all + (groups.length ? groups.map(([c, ls]) => `<div class="country">${esc(c)}</div>` + ls.map(l => `
    <div class="lg ${S.focus === l.key ? 'on' : ''} ${S.loaded.has(l.key) ? 'loaded' : ''}">
      <button class="star ${S.favs.has(l.key) ? 'on' : ''}" data-fav="${esc(l.key)}" aria-label="Favori">★</button>
      <button class="name" data-league="${esc(l.key)}"><span>${esc(l.name)}</span>${l.af_id ? '' : '<span class="tag" title="İstatistik eşlemesi yok; oran modeli kullanılır">oran</span>'}</button>
    </div>`).join('')).join('') : '<p class="muted pad">Eşleşen lig yok.</p>');
}

async function loadLeague(key, refresh = false, live = false) {
  const meta = S.leagues.find(l => l.key === key) || {key, name: key, country: ''};
  if (!S.order.includes(key)) S.order.unshift(key);
  S.loaded.set(key, {loading: true, league: meta});
  if (!S.tableKey) S.tableKey = key;
  renderLeagues(); renderMatches();
  try {
    const js = await api(`/api/league/${encodeURIComponent(key)}?${critQS()}${refresh ? '&refresh=true' : ''}${live ? '&live=true' : ''}`);
    S.loaded.set(key, js);
    renderChips(js.quota);
    if (live) { toast(`${meta.name} canlı çekildi ve kaydedildi; artık kredi harcamadan kullanılabilir.`); refreshQuota(false); }
  } catch (e) {
    S.loaded.set(key, {error: e.message, league: meta, nosnap: /kayıtlı veri yok/i.test(e.message)});
  }
  renderAll();
}
function unloadLeague(key) {
  S.loaded.delete(key); S.order = S.order.filter(k => k !== key);
  if (S.focus === key) S.focus = null;
  if (S.tableKey === key) S.tableKey = S.order[0] || null;
  renderAll();
}

// ------------------------------------------------------------ maçlar
function cell(p, cls = '') {
  if (!p) return `<div class="cell na ${cls}"><b>–</b></div>`;
  const v = p.edge != null && p.edge > 0.03;
  return `<div class="cell ${v ? 'val' : ''} ${p.price ? '' : 'na'} ${cls}" title="${esc(p.label)} · olasılık ${pct(p.prob, 1)} · adil oran ${odd(p.fair)}${p.edge != null ? ' · değer ' + pct(p.edge, 1) : ''}">
    <b>${odd(p.price)}</b><small>${pct(p.prob)}</small><span class="bar" style="width:${(p.prob * 100).toFixed(1)}%"></span></div>`;
}
function dots(form) {
  if (!form) return '';
  return `<span class="dots" title="Son maçlar: ${esc(form)}">${[...form.slice(-5)].map(c => `<i class="${'WDL'.includes(c) ? c : ''}"></i>`).join('')}</span>`;
}
function matchRow(L, m) {
  if (m.error) return `<div class="match"><div class="time">–</div><div class="teams"><div>${esc(m.home)}</div><div>${esc(m.away)}</div></div><div class="muted" style="grid-column:3/-1">${esc(m.error)}</div></div>`;
  const c = compute(m, S.w), [hm, day] = fmtTime(m.time), th = m.teams?.home, ta = m.teams?.away;
  const s = c.sugg;
  return `<div class="match ${S.sel === m.id ? 'sel' : ''}" data-open="${esc(m.id)}" tabindex="0">
    <div class="time">${esc(hm)}<small>${esc(day)}</small></div>
    <div class="teams">
      <div><span class="rk">${th?.rank ?? ''}</span><span class="nm">${esc(m.home)}</span>${dots(th?.form)}</div>
      <div><span class="rk">${ta?.rank ?? ''}</span><span class="nm">${esc(m.away)}</span>${dots(ta?.form)}</div>
    </div>
    ${cell(c.picks[0])}${cell(c.picks[1])}${cell(c.picks[2])}
    <span class="sep"></span>
    ${cell(c.picks[3], 'ou')}${cell(c.picks[4], 'ou')}
    <div class="sugg"><b class="${s.edge > 0 ? 'pos' : ''}">${esc(s.label)}</b>
      <span class="${s.edge > 0 ? 'pos' : 'neg'}">${s.edge > 0 ? 'Değer ' + pct(s.edge, 1) : 'En olası · ' + pct(s.prob)}</span></div>
  </div>`;
}
function detail(L, m, c) {
  const pm = m.poisson, mk = m.market;
  const rows = c.picks.filter(p => MAIN_MARKETS.has(p.market)).map(p => `<tr>
    <td>${esc(p.label)}<small>${p.mp != null ? 'piyasa ' + pct(p.mp) + ' · ' : ''}${p.pp != null ? 'model ' + pct(p.pp) : ''}</small></td><td><b>${pct(p.prob, 1)}</b></td>
    <td>${odd(p.fair)}</td><td>${p.foreign ? odd(p.foreign) + '<span class="bk">' + esc(m.market.h2h || m.market.totals ? (bestName(m, p.code) || '') : '') + '</span>' : '–'}</td>
    <td><input class="myodd" type="number" step="0.01" min="1.01" inputmode="decimal" placeholder="–" aria-label="${esc(p.label)} iddaa oranı" data-my="${esc(m.id)}|${esc(p.code)}" value="${S.my[m.id + '|' + p.code] ?? ''}"></td>
    <td class="${p.edge > 0 ? 'pos' : 'neg'}">${p.edge == null ? '–' : (p.edge > 0 ? '+' : '') + pct(p.edge, 1)}</td>
    <td><button class="add" data-add="${esc(m.id)}|${esc(p.code)}" title="Kupona ekle" aria-label="${esc(p.label)} kupona ekle">+</button></td></tr>`).join('');
  const max = Math.max(...pm.grid.flat());
  const heat = `<div class="heat"><span class="ax"></span>${[0,1,2,3,4,5].map(j => `<span class="ax">${j}</span>`).join('')}
    ${pm.grid.map((r, i) => `<span class="ax">${i}</span>` + r.map((v, j) => `<span style="background:rgba(45,91,255,${(0.05 + 0.75 * v / max).toFixed(2)});color:${v / max > .55 ? '#fff' : 'inherit'}" title="${i}-${j}: ${pct(v, 1)}">${(v * 100).toFixed(0)}</span>`).join('')).join('')}</div>`;
  const books = mk.bookmakers.map(b => `<tr><td>${esc(b.bookmaker)}</td><td>${odd(b.h2h?.[0])}</td><td>${odd(b.h2h?.[1])}</td><td>${odd(b.h2h?.[2])}</td>
    <td>${b.margin != null ? b.margin.toFixed(1) + '%' : '–'}</td><td>${b.totals?.[String(m.line)] ? odd(b.totals[String(m.line)][0]) + ' / ' + odd(b.totals[String(m.line)][1]) : '–'}</td></tr>`).join('');
  return `<div class="detail">
    <div class="psec">
      <h3>Olasılıklar ve değer</h3>
      <div class="scroll"><table class="ptab"><thead><tr><th>Seçim</th><th>Olasılık</th><th>Adil</th><th>Yabancı</th><th>iddaa</th><th>Değer</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>
      <p class="hint">${pm.source !== 'oran' ? `Birleşik olasılık = %${Math.round(c.we * 100)} piyasa + %${Math.round((1 - c.we) * 100)} ${pm.source === 'dixon-coles' ? 'Dixon-Coles modeli (son bir yılın sonuçları, yeni maçlar daha ağır).' : 'Poisson modeli (ev/deplasman gol ortalamaları).'}` : 'Bu maç için takım istatistiği yok; model, oranlarla örtüşen gol beklentisinden türetildi.'} Değer = oran × olasılık − 1. iddaa oranını yazarsanız değer o orana göre hesaplanır.${S.src === 'iddaa' ? ' iddaa modundasınız: yabancı oranlar değer hesabında kullanılmıyor.' : ''}</p>
    </div><div class="psec">
      <h3>Bahis siteleri (${mk.count})</h3>
      <div class="scroll"><table><thead><tr><th>Site</th><th>1</th><th>X</th><th>2</th><th>Marj</th><th>${esc(m.line)} Ü / A</th></tr></thead><tbody>${books || '<tr><td colspan="6" class="muted">Oran yok</td></tr>'}</tbody></table></div>
    </div>
    <div class="psec">
      <h3>Skor olasılıkları (%)</h3>
      <p class="hint">Satırlar ${esc(m.home)}, sütunlar ${esc(m.away)} golleri.</p>
      ${heat}
      <div class="xg"><span><b>${pm.lambda[0]}</b>ev gol beklentisi</span><span><b>${pm.lambda[1]}</b>deplasman</span><span><b>${pct(pm.btts)}</b>KG var</span></div>
      <p class="hint">En olası skorlar: ${pm.top_scores.slice(0, 3).map(s => `<button class="add" data-add="${esc(m.id)}|KS:${esc(s.score)}" title="Kupona ekle">${esc(s.score)} · ${pct(s.p, 1)}</button>`).join(' ')}</p>
      ${pm.htft ? htftGrid(m, pm) : ''}
      <h3 class="psec">Sakatlık, kadro ve API-Football tahmini</h3>
      <div class="extra" id="extra-${esc(m.id)}">${S.extra.has(m.id) ? extraHtml(S.extra.get(m.id)) : `<button class="btn small ghost" data-extra="${esc(L.league.key)}|${esc(m.id)}">Bilgileri getir</button>
        <p class="hint">API-Football'dan maç başına 2 istek harcar (maça 2 saatten az kaldıysa ilk 11'ler için 1 istek daha).</p>`}</div>
    </div>
  </div>`;
}
function bestName(m, code) {
  const i = {'1': 0, 'X': 1, '2': 2}[code];
  if (i != null) return m.market.h2h?.best?.[i]?.bookmaker;
  if (code[0] === 'Ü') return m.market.totals?.best?.[0]?.bookmaker;
  if (code[0] === 'A') return m.market.totals?.best?.[1]?.bookmaker;
  return null;
}
function setMy(key, v) {
  const n = parseFloat(String(v).replace(',', '.'));
  if (n > 1) S.my[key] = Math.round(n * 100) / 100; else delete S.my[key];
  store.set('myOdds', S.my);
}
function findMatch(id) {
  for (const k of S.order) { const L = S.loaded.get(k), m = L?.matches?.find(x => x.id === id); if (m) return {L, m}; }
  return null;
}
function openPanel() { document.body.classList.add('panel-open'); }
function closePanel() { document.body.classList.remove('panel-open'); }
function renderPanel() {
  const panel = $('#panel'); panel.classList.toggle('slipmode', S.pmode === 'slip');
  $$('.panel-tabs [data-pmode]').forEach(b => b.classList.toggle('on', b.dataset.pmode === (S.pmode || 'match')));
  const f = S.sel && findMatch(S.sel), el = $('#matchPanel');
  if (!f) { el.innerHTML = '<div class="pempty"><div><b>Bir maç seçin</b>Listeden bir maça tıkladığınızda olasılıklar, skor tahmini, İY/MS ve sakatlık bilgisi burada açılır.</div></div>'; return; }
  const {L, m} = f, c = compute(m, S.w);
  if (!c) { el.innerHTML = `<p class="warn">${esc(m.error || 'Bu maç için veri yok')}</p>`; return; }
  const [hm, day] = fmtTime(m.time), th = m.teams?.home, ta = m.teams?.away, s = c.sugg;
  el.innerHTML = `<div class="phead"><span class="lg-name">${esc(L.league.name)} · ${esc(L.league.country)}</span>
    <div class="vs"><div class="tm">${esc(m.home)}${th?.rank ? `<small>${th.rank}. sıra ${dots(th.form)}</small>` : ''}</div>
      <div class="kick">${esc(hm)}<small>${esc(day)}</small></div>
      <div class="tm">${esc(m.away)}${ta?.rank ? `<small>${ta.rank}. sıra ${dots(ta.form)}</small>` : ''}</div></div>
    <div class="tipbox"><div><span>${s.edge > 0 ? 'Değerli seçim' : 'En olası seçim'}</span><b>${esc(s.label)}</b><span>olasılık ${pct(s.prob)}${s.edge > 0 ? ' · değer +' + pct(s.edge, 1) : ''}</span></div>
      <div style="text-align:right"><div class="big">${odd(s.price || s.fair)}</div><button class="add" data-add="${esc(m.id)}|${esc(s.code)}">Kupona ekle</button></div></div></div>
    ${whyHtml(m, c)}
    ${detail(L, m, c)}`;
}
function whyHtml(m, c) {
  const why = m.why || [], s = c.sugg, p = c.h2h;
  const blend = c.we > 0 && c.we < 1
    ? `Son olasılık = %${Math.round(c.we * 100)} piyasa + %${Math.round((1 - c.we) * 100)} model (Hesaplama kriterleri ekranından değişir): ev ${pct(p[0])}, beraberlik ${pct(p[1])}, deplasman ${pct(p[2])}.`
    : c.we === 0 ? `Son olasılık yalnızca modelden (piyasa kriteri kapalı): ev ${pct(p[0])}, beraberlik ${pct(p[1])}, deplasman ${pct(p[2])}.`
    : `Son olasılık oranlardan: ev ${pct(p[0])}, beraberlik ${pct(p[1])}, deplasman ${pct(p[2])}.`;
  const reason = s.price
    ? `${esc(s.label)} seçildi: olasılık ${pct(s.prob, 1)} × oran ${odd(s.price)} = ${s.edge > 0 ? 'değer +' + pct(s.edge, 1) + ' (oran, olasılığın gerektirdiğinden yüksek)' : 'değer ' + pct(s.edge, 1)}.`
    : `${esc(s.label)} seçildi: en yüksek olasılık (${pct(s.prob, 1)}), adil oran ${odd(s.fair)}.`;
  return `<div class="psec why"><h3>Neden bu tahmin?</h3><ul>
    ${why.map(w => `<li><b>${esc(w.k)}</b><span>${esc(w.t)}</span></li>`).join('')}
    <li><b>Birleşim</b><span>${esc(blend)}</span></li>
    <li class="key"><b>Öneri</b><span>${reason}</span></li></ul></div>`;
}
const CRITS = [
  {k: 'market', t: 'Piyasa (bahis oranları)', d: 'Bahis sitelerinin oranlarından kâr payı ayıklanarak bulunan olasılık. Sakatlık, kadro ve haberler oranlara zaten yansır.', cost: 'Ek istek yok', w: true},
  {k: 'goals', t: 'Sezon gol ortalamaları', d: 'Ev sahibinin evde, deplasman takımının deplasmanda maç başına attığı ve yediği goller, lig ortalamasıyla karşılaştırılır. Kapalıysa gol beklentisi oranlardan türetilir.', cost: 'Ek istek yok'},
  {k: 'table', t: 'Puan durumu', d: 'Maç başına alınan puan farkı. Puanı yüksek takımın gol beklentisi artar.', cost: 'Ek istek yok', s: 'ts'},
  {k: 'form', t: 'Form (son 5 maç)', d: 'Son 5 maçta alınan puanlar. İyi formdaki takımın gol beklentisi artar, kötü formdakinin azalır.', cost: 'Ek istek yok', s: 'fs'},
  {k: 'auto', t: 'Lig ayarlarını otomatik öğren', d: 'Her lig için son bir yılın sonuçlarıyla ileriye dönük test yapılır; eski maçların ağırlığı, form ve puan durumu etkisi o ligde en iyi sonucu veren değerlere ayarlanır. Ayarı olan ligde yukarıdaki form ve puan durumu etkileri yerine öğrenilen değerler kullanılır.', cost: 'Ek istek yok', tune: true},
  {k: 'injuries', t: 'Sakatlık ve cezalar', d: 'Oynamayacak ve şüpheli oyuncular. Oyuncunun önemi dikkate alınmaz; her eksik oyuncu hücumu yaklaşık %2,5 zayıflatır.', cost: 'Lig başına günde en fazla 2 API-Football isteği', paid: true, s: 'is'},
];
function critQS() {
  const c = S.crit;
  return new URLSearchParams({goals: c.goals, table: c.table, form: c.form, injuries: c.injuries, fs: c.fs, ts: c.ts, inj_s: c.is, auto: c.auto !== false, weight: effW()}).toString();
}
function effW() { return S.crit.market ? S.w : 0; }
function renderCritSum() {
  const c = S.crit, on = [];
  if (c.market) on.push(c.goals || c.table || c.form || c.injuries ? `Piyasa %${Math.round(S.w * 100)}` : 'Piyasa');
  if (c.goals) on.push('Sezon golleri');
  if (c.table) on.push('Puan durumu');
  if (c.form) on.push('Form');
  if (c.injuries) on.push('Sakatlık');
  $('#critSum').innerHTML = on.map(x => `<span class="ctag">${esc(x)}</span>`).join('');
}
function renderCrit() {
  const c = S.crit;
  $('#critList').innerHTML = CRITS.map(x => `<div class="card crit-item ${c[x.k] ? 'on' : ''}">
    <label class="switch"><input type="checkbox" data-crit="${x.k}" ${c[x.k] ? 'checked' : ''}><span></span></label>
    <div class="ci-body"><div class="ci-top"><b>${esc(x.t)}</b><span class="cost ${x.paid ? 'paid' : ''}">${esc(x.cost)}</span></div>
      <p>${esc(x.d)}</p>
      ${x.w ? `<label class="tool ${c.market ? '' : 'dis'}">Piyasanın payı <span class="range"><input type="range" min="0" max="100" step="5" data-critw value="${Math.round(S.w * 100)}"><output>%${Math.round(S.w * 100)}</output></span>
        <span class="hint">Kalan %${100 - Math.round(S.w * 100)} istatistik modeline gider.</span></label>` : ''}
      ${x.s ? `<label class="tool ${c[x.k] ? '' : 'dis'}">Etkisi <span class="range"><input type="range" min="0" max="200" step="25" data-crits="${x.s}" value="${Math.round(c[x.s] * 100)}"><output>%${Math.round(c[x.s] * 100)}</output></span>
        <span class="hint">%100 önerilen etki, %200 iki katı.</span></label>` : ''}
      ${x.tune ? `<div class="tool ${c.auto ? '' : 'dis'}"><div class="bar"><button class="btn soft" id="tuneRun" type="button">Yüklü ligleri şimdi ayarla</button>
        <span class="hint" id="tuneNote">İlk seferde lig başına 10-30 saniye sürebilir.</span></div><div id="tuneBox"></div></div>` : ''}
    </div></div>`).join('');
  renderTune();
  const ok = c.market || c.goals;
  $('#critNote').textContent = ok ? (c.injuries ? 'Sakatlık açık: lig başına günde en fazla 2 API-Football isteği harcanır.' : 'Seçili kriterler fazladan API isteği harcamaz.')
    : 'Piyasa ya da sezon gol ortalamalarından en az biri açık olmalı.';
  $('#critApply').disabled = !ok;
}
function renderTune() {
  const box = $('#tuneBox'); if (!box) return;
  const saved = S.tuning || {}, keys = Object.keys(saved);
  if (!keys.length) { box.innerHTML = '<p class="hint">Henüz ayarlanmış lig yok.</p>'; return; }
  const name = k => S.leagues?.find(l => l.key === k)?.name || k;
  const p = v => v == null ? '–' : '%' + (v * 100).toFixed(1);
  box.innerHTML = `<table class="tbl tune"><thead><tr><th>Lig</th><th>Maç</th><th>Eski maç ağırlığı</th><th>Form</th><th>Puan d.</th><th>MS isabet</th><th>2.5 isabet</th></tr></thead><tbody>
    ${keys.map(k => { const t = saved[k], d = t.default || {};
      const half = t.xi > 0 ? `${Math.round(Math.log(2) / t.xi / 30)} ayda yarıya` : 'hepsi eşit';
      return `<tr><td>${esc(name(k))}</td><td>${t.n}</td><td>${half}</td><td>%${Math.round(t.fs * 100)}</td><td>%${Math.round(t.ts * 100)}</td>
        <td>${p(t.best.acc)} <span class="muted">(önce ${p(d.acc)})</span></td><td>${p(t.best.acc_ou)} <span class="muted">(önce ${p(d.acc_ou)})</span></td></tr>`; }).join('')}
  </tbody></table>`;
}
async function loadTune() { try { S.tuning = (await api('/api/tune')).saved; } catch { S.tuning = {}; } renderTune(); }
async function runTune() {
  const keys = [...S.order];
  if (!keys.length) { toast('Önce Maçlar bölümünde lig yükleyin', null, 'err'); return; }
  const btn = $('#tuneRun'); btn.disabled = true; $('#tuneNote').textContent = 'Ayarlanıyor…';
  try {
    const r = await api(`/api/tune?keys=${encodeURIComponent(keys.join(','))}`, {method: 'POST'});
    const errs = Object.entries(r.results).filter(([, v]) => v.error || !v.enough);
    await loadTune();
    $('#tuneNote').textContent = errs.length ? errs.map(([k, v]) => `${S.leagues?.find(l => l.key === k)?.name || k}: ${v.error || 'yeterli maç yok'}`).join(' · ') : 'Bitti. Tahminleri yenilemek için "Uygula"ya basın.';
  } catch (e) { $('#tuneNote').textContent = e.message; }
  btn.disabled = false;
}
async function applyCrit() {
  store.set('crit2', S.crit); store.set('w', S.w);
  renderCritSum();
  const keys = [...S.order];
  for (const k of keys) {
    try { const js = await api(`/api/league/${encodeURIComponent(k)}?${critQS()}`); S.loaded.set(k, js); renderChips(js.quota); }
    catch (e) { S.loaded.set(k, {error: e.message, league: S.loaded.get(k)?.league || {key: k, name: k}}); }
  }
  S.daily = null; renderAll();
  toast(keys.length ? 'Kriterler uygulandı, tahminler yeniden hesaplandı' : 'Kriterler kaydedildi');
  switchTab('matches');
}
function htftGrid(m, pm) {
  const lab = {'1': 'Ev', 'X': 'Ber.', '2': 'Dep.'}, max = Math.max(...Object.values(pm.htft));
  return `<h3 class="psec">İlk yarı / maç sonucu</h3><p class="hint">Satır ilk yarı, sütun maç sonucu. İlk yarı 0.5 üst ${pct(pm.ht_over05)}, 1.5 üst ${pct(pm.ht_over15)}.</p>
    <div class="htft"><span></span>${'1X2'.split('').map(r => `<span class="ax">MS ${lab[r]}</span>`).join('')}
    ${'1X2'.split('').map(a => `<span class="ax">İY ${lab[a]}</span>` + '1X2'.split('').map(b => { const v = pm.htft[a + '/' + b] || 0;
      return `<button data-add="${esc(m.id)}|İYMS:${a}/${b}" title="${a}/${b} kupona ekle · adil oran ${odd(1 / v)}" style="background:rgba(111,182,255,${(0.08 + 0.7 * v / max).toFixed(2)})">${a}/${b}<b>${pct(v, 1)}</b></button>`; }).join('')).join('')}</div>`;
}
function extraHtml(x) {
  if (x.error) return `<p class="warn err">${esc(x.error)}</p>`;
  const pr = x.prediction?.[0]?.predictions, inj = x.injuries || [], lu = x.lineups || [];
  const byTeam = {};
  for (const i of inj) (byTeam[i.team?.name] ||= []).push(i);
  const typ = t => t === 'Missing Fixture' ? 'oynamayacak' : t === 'Questionable' ? 'şüpheli' : (t || '');
  return (x.demo ? '<p class="hint">Demo verisi: oyuncu adları örnektir.</p>' : '')
    + (pr ? `<div class="afpred"><b>${esc(pr.advice || '')}</b><span>Ev ${esc(pr.percent?.home)} · Beraberlik ${esc(pr.percent?.draw)} · Deplasman ${esc(pr.percent?.away)}</span></div>` : (x.prediction_error ? `<p class="hint">${esc(x.prediction_error)}</p>` : ''))
    + (Object.keys(byTeam).length ? Object.entries(byTeam).map(([t, ls]) => `<p class="injt">${esc(t)}</p><ul class="inj">${ls.map(i => `<li><b>${esc(i.player?.name)}</b> <span class="muted">${esc(i.player?.reason)} · ${esc(typ(i.player?.type))}</span></li>`).join('')}</ul>`).join('')
      : '<p class="hint">Bildirilmiş sakatlık ya da ceza yok.</p>')
    + (lu.length ? `<p class="injt">İlk 11'ler</p>` + lu.map(l => `<p class="hint"><b>${esc(l.team?.name)}</b> (${esc(l.formation)}): ${(l.startXI || []).map(p => esc(p.player?.name)).join(', ')}</p>`).join('') : '');
}
function renderMatches() {
  const el = $('#tab-matches');
  if (!S.order.length) {
    el.innerHTML = `<div class="empty card"><b>Bir lig seçin</b>Soldaki listeden lig seçtiğinizde maçlar, oranlar ve tahminler burada listelenir. Yıldızladığınız ligler her açılışta otomatik yüklenir.</div>`;
    return;
  }
  el.innerHTML = (S.focus && S.loaded.has(S.focus) ? [S.focus] : S.order).map(k => {
    const L = S.loaded.get(k), lg = L.league || {};
    const head = `<div class="lhead"><h2>${esc(lg.name)}</h2><span class="meta">${esc(lg.country)}${L.season && L.season !== 'demo' ? ' · ' + esc(L.season) + ' sezonu' : ''}${L.fetched ? (L.offline ? ' · kayıtlı veri, ' : ' · oranlar ') + ago(L.fetched) : ''}${L.matches ? ' · ' + L.matches.length + ' maç' : ''}${L.stats_source === 'espn' ? ' · sonuçlar: ESPN' + (L.dc_matches ? ', ' + L.dc_matches + ' maçta Dixon-Coles' : '') : ''}${L.tuning ? ' · lig ayarı öğrenildi' : ''}</span>
      <button class="btn small ghost" data-refresh="${esc(k)}" title="${S.mode === 'kayitli' ? 'Bu ligi bir kez canlı çeker (kredi harcar)' : 'Önbelleği atlar (kredi harcar)'}">${S.mode === 'kayitli' ? 'Canlı güncelle' : 'Yenile'}</button><button class="btn small ghost" data-unload="${esc(k)}">Kaldır</button></div>`;
    if (L.loading) return `<section class="league card">${head}<p class="muted pad"><span class="spin"></span>Oranlar ve istatistikler yükleniyor…</p></section>`;
    if (L.error) return `<section class="league card">${head}<p class="warn ${L.nosnap ? '' : 'err'}">${esc(L.error)}</p>${L.nosnap ? `<div class="pad"><button class="btn" data-live="${esc(k)}">Bir kez canlı çek (≈${credits()} kredi)</button></div>` : ''}</section>`;
    const body = L.matches.length ? `<div class="mhead"><span>Saat</span><span>Maç</span><span>1</span><span>X</span><span>2</span><span></span><span>${esc(L.matches[0]?.line ?? 2.5)} Ü</span><span>${esc(L.matches[0]?.line ?? 2.5)} A</span><span>Öneri</span></div>`
      + L.matches.map(m => matchRow(L, m)).join('') : '<p class="muted">Bu ligde yakında oynanacak ve oranı açıklanmış maç yok.</p>';
    return `<section class="league card">${head}${L.warning ? `<p class="warn">${esc(L.warning)}</p>` : ''}${body}</section>`;
  }).join('');
}

// ------------------------------------------------------------ seçim tablosu
function pickTable(rows, empty) {
  if (!rows.length) return `<div class="empty card"><b>Sonuç yok</b>${empty}</div>`;
  return `<div class="card tablecard scroll"><table class="picks"><thead><tr><th>Saat</th><th>Maç</th><th>Seçim</th><th>Olasılık</th><th>Adil oran</th><th>En iyi oran</th><th>Değer</th><th>¼ Kelly</th><th></th></tr></thead><tbody>
  ${rows.map(({L, m, p}) => { const [hm, d] = fmtTime(m.time); return `<tr>
    <td>${esc(d)} ${esc(hm)}</td><td>${esc(m.home)} – ${esc(m.away)}<br><span class="muted">${esc(L.league.name)}</span></td>
    <td>${esc(p.label)}</td><td><b>${pct(p.prob, 1)}</b></td><td>${odd(p.fair)}</td>
    <td>${p.price ? odd(p.price) + ' <span class="muted">' + esc(p.bookmaker) + '</span>' : '–'}</td>
    <td class="${p.edge > 0 ? 'pos' : 'neg'}">${p.edge == null ? '–' : (p.edge > 0 ? '+' : '') + pct(p.edge, 1)}</td>
    <td>${p.kelly > 0 ? pct(p.kelly / 4, 1) : '–'}</td>
    <td><button class="add" data-add="${esc(m.id)}|${esc(p.code)}">Ekle</button></td></tr>`; }).join('')}
  </tbody></table></div>`;
}
function renderValue() {
  const rows = [];
  for (const {L, m, c} of allMatches()) for (const p of c.picks) if (p.edge != null && p.edge > 0) rows.push({L, m, p});
  rows.sort((a, b) => b.p.edge - a.p.edge);
  $('#tab-value').innerHTML = `<p class="hint">Yüklü liglerde, birleşik olasılığa göre en iyi oranın beklenen getirisi pozitif olan seçimler. Değer yüzdesi, uzun vadede 1 birimlik bahis başına beklenen kazançtır; tek maçta sonuç garanti değildir.</p>`
    + pickTable(rows, 'Şu an yüklü liglerde pozitif değerli oran yok. Daha fazla lig yükleyin ya da piyasa ağırlığını düşürün.');
}

// ------------------------------------------------------------ tahmin oluştur
function readCrit() {
  const f = $('#crit'), g = n => f.elements[n];
  return {
    markets: $$('#mkChecks input:checked').map(i => i.value),
    minOdds: +g('minOdds').value || 1, maxOdds: +g('maxOdds').value || 1000, minProb: (+g('minProb').value || 0) / 100,
    minEdge: (+g('minEdge').value) / 100, days: +g('days').value, sort: g('sort').value, homeForm: (+g('homeForm').value || 0) / 100,
    rankGap: +g('rankGap').value || 0, minXg: +g('minXg').value || 0, limit: +g('limit').value || 20,
    onePerMatch: g('onePerMatch').checked, needPrice: g('needPrice').checked,
  };
}
function writeCrit(c) {
  const f = $('#crit');
  $$('#mkChecks input').forEach(i => i.checked = c.markets.includes(i.value));
  const set = (n, v) => { if (f.elements[n]) f.elements[n].value = v; };
  set('minOdds', c.minOdds); set('maxOdds', c.maxOdds); set('minProb', Math.round(c.minProb * 100)); set('minEdge', c.minEdge * 100);
  set('days', c.days); set('sort', c.sort); set('homeForm', Math.round(c.homeForm * 100)); set('rankGap', c.rankGap);
  set('minXg', c.minXg); set('limit', c.limit);
  f.elements.onePerMatch.checked = c.onePerMatch; f.elements.needPrice.checked = c.needPrice;
}
function runBuilder() {
  const c = readCrit(); store.set('crit', c);
  const until = Date.now() + c.days * 864e5, rows = [];
  for (const {L, m, c: mc} of allMatches()) {
    const t = new Date(m.time).getTime(); if (t > until) continue;
    const th = m.teams?.home, ta = m.teams?.away;
    if (c.homeForm > 0 && !(th?.form_score >= c.homeForm)) continue;
    if (c.rankGap > 0 && !(th?.rank && ta?.rank && Math.abs(th.rank - ta.rank) >= c.rankGap)) continue;
    if (c.minXg > 0 && m.poisson.lambda[0] + m.poisson.lambda[1] < c.minXg) continue;
    let ps = mc.picks.filter(p => c.markets.includes(p.market) && p.prob >= c.minProb
      && (!c.needPrice || p.price) && (!p.price || (p.price >= c.minOdds && p.price <= c.maxOdds))
      && (p.edge == null ? c.minEdge <= -1 : p.edge >= c.minEdge));
    if (!c.needPrice) ps = ps.filter(p => p.price || (p.fair >= c.minOdds && p.fair <= c.maxOdds));
    if (c.onePerMatch && ps.length) ps = [ps.reduce((a, b) => key(b) > key(a) ? b : a)];
    for (const p of ps) rows.push({L, m, p});
  }
  function key(p) { return c.sort === 'edge' ? (p.edge ?? -9) : c.sort === 'price' ? (p.price ?? p.fair) : p.prob; }
  rows.sort((a, b) => c.sort === 'time' ? new Date(a.m.time) - new Date(b.m.time) : key(b.p) - key(a.p));
  const top = rows.slice(0, c.limit);
  const combo = top.reduce((a, r) => ({o: a.o * (r.p.price || r.p.fair), p: a.p * r.p.prob}), {o: 1, p: 1});
  $('#builderOut').innerHTML = (S.order.length ? '' : '<p class="warn">Önce soldan en az bir lig yükleyin.</p>')
    + (top.length ? `<div class="row gap wrap" style="margin-bottom:10px"><span class="muted">${rows.length} seçim bulundu, ilk ${top.length} gösteriliyor.</span>
      <span class="muted">Hepsi tek kuponda: oran <b>${combo.o.toFixed(2)}</b>, tutma olasılığı <b>${pct(combo.p, 2)}</b></span>
      <button class="btn small" id="addTop">İlk ${Math.min(top.length, 5)} seçimi kupona ekle</button></div>` : '')
    + pickTable(top, 'Bu kriterlere uyan seçim yok. Olasılık ya da oran aralığını genişletin.');
  S.lastTop = top;
}
function renderPresets() {
  $('#presetSel').innerHTML = '<option value="">Kayıtlı kriterler</option>' + Object.keys(S.presets).map(n => `<option>${esc(n)}</option>`).join('');
}

// ------------------------------------------------------------ puan durumu
function renderTable() {
  const el = $('#tab-table'), keys = S.order.filter(k => S.loaded.get(k)?.standings);
  if (!keys.length) { el.innerHTML = '<div class="empty card"><b>Puan durumu yok</b>Bir lig yükleyin. İstatistik servisine eşlenmemiş liglerde puan durumu gösterilemez.</div>'; return; }
  if (!keys.includes(S.tableKey)) S.tableKey = keys[0];
  const L = S.loaded.get(S.tableKey);
  el.innerHTML = `<div class="bar"><select id="tableSel" style="max-width:320px">${keys.map(k => `<option value="${esc(k)}" ${k === S.tableKey ? 'selected' : ''}>${esc(S.loaded.get(k).league.name)}</option>`).join('')}</select>
    ${L.profile ? `<span class="muted">Lig ortalaması: ev ${L.profile.home_avg.toFixed(2)}, deplasman ${L.profile.away_avg.toFixed(2)} gol</span>` : ''}</div>`
    + (L.standings.length ? `<div class="card tablecard scroll"><table><thead><tr><th>#</th><th style="text-align:left">Takım</th><th>O</th><th>A</th><th>Y</th><th>Av</th><th>P</th><th>Form</th></tr></thead><tbody>
    ${L.standings.map(t => `<tr><td>${t.rank ?? ''}</td><td style="text-align:left">${esc(t.team)}</td><td>${t.played}</td><td>${t.gf}</td><td>${t.ga}</td><td>${t.gf - t.ga}</td><td><b>${t.points ?? ''}</b></td><td>${dots(t.form)}</td></tr>`).join('')}
    </tbody></table></div>` : `<p class="warn">${esc(L.warning || 'Bu lig için puan durumu yok.')}</p>`);
}

// ------------------------------------------------------------ kupon
function findPick(id, code) {
  for (const k of S.order) {
    const L = S.loaded.get(k), m = L?.matches?.find(x => x.id === id);
    if (m) { const c = compute(m, S.w); return {L, m, p: c.picks.find(p => p.code === code)}; }
  }
  return null;
}
const JSONH = {'Content-Type': 'application/json'};
async function loadCoupons() {
  try { setCoupons(await api('/api/coupons')); } catch (e) { $('#slipBody').innerHTML = `<p class="warn err">${esc(e.message)}</p>`; }
}
function setCoupons(js) {
  S.coupons = js.coupons; S.csum = js.summary;
  const drafts = S.coupons.filter(c => c.status === 'taslak');
  if (!drafts.some(c => c.id === S.cid)) S.cid = drafts[0]?.id ?? null;
  store.set('cid', S.cid);
  renderSlip();
}
async function cpCall(url, method = 'POST', body) {
  try { const js = await api(url, {method, headers: JSONH, body: body ? JSON.stringify(body) : undefined}); setCoupons(js); return js; }
  catch (e) { toast(e.message, null, 'bad'); return null; }
}
async function newCoupon(name) {
  const js = await cpCall('/api/coupons', 'POST', {name: name || ''});
  if (js) { S.cid = js.created; store.set('cid', S.cid); renderSlip(); }
  return js?.created;
}
async function addSlip(id, code) {
  const f = findPick(id, code);
  if (!f?.p) { toast('Bu seçim artık listede yok; ligi yeniden yükleyip tekrar deneyin.', null, 'bad'); return; }
  let cid = S.cid;
  if (!cid) cid = await newCoupon();
  if (!cid) return;
  const p = f.p, mine = S.my[f.m.id + '|' + p.code];
  const js = await cpCall(`/api/coupons/${cid}/items`, 'POST', {
    event_id: f.m.id, sport_key: f.L.league.key, league: f.L.league.name, home: f.m.home, away: f.m.away, kickoff: f.m.time,
    market: p.market, code: p.code, label: p.label, prob: p.prob, price: mine || null, fair: p.fair});
  if (js) {
    const cp = S.coupons.find(c => c.id === cid);
    bumpSlip();
    const visible = S.pmode === 'slip' && (innerWidth > 1280 || document.body.classList.contains('panel-open'));
    toast(`${p.label} "${cp?.name}" kuponuna eklendi (${cp?.items.length || 1} maç)`, visible ? null : {label: 'Kuponu aç', fn: openSlip}, 'good');
    track(f, 'kupon');
  }
}
async function track(f, source) {
  const p = f.p;
  try {
    await api('/api/track', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify([{
      event_id: f.m.id, sport_key: f.L.league.key, league: f.L.league.name, home: f.m.home, away: f.m.away, kickoff: f.m.time,
      market: p.market, code: p.code, label: p.label, prob: p.prob, price: p.price, fair: p.fair, bookmaker: p.bookmaker,
      edge: p.edge, source}])});
  } catch {}
}
const CP_ST = {taslak: 'Taslak', oynandi: 'Oynandı · sonuç bekleniyor', kazandi: 'Kazandı', kaybetti: 'Kaybetti', iptal: 'İptal'};
const IT_ST = {bekliyor: 'Bekliyor', 'kazandı': 'Tuttu', kaybetti: 'Tutmadı', iade: 'İade', 'sonuçsuz': 'Sonuçsuz'};
function cpCalc(cp) {
  const its = cp.items;
  const odds = its.reduce((a, i) => a * (i.price || i.fair || 1), 1), prob = its.reduce((a, i) => a * (i.prob || 0), 1);
  const mbs = Math.max(0, ...its.map(i => i.mbs || 0));
  return {odds, prob, ev: odds * prob - 1, missing: its.filter(i => !i.price).length, mbs, mbsBad: mbs > its.length};
}
function renderSlip() {
  const drafts = S.coupons.filter(c => c.status === 'taslak'), played = S.coupons.filter(c => c.status !== 'taslak');
  const cur = drafts.find(c => c.id === S.cid), n = cur ? cur.items.length : 0;
  $('#slipCount').textContent = n; $('#slipCount2').textContent = n;
  const tabs = `<div class="cptabs">${drafts.map(c => `<button data-cid="${c.id}" class="${c.id === S.cid ? 'on' : ''}">${esc(c.name)} <span>${c.items.length}</span></button>`).join('')}
    <button class="cpnew" id="cpNew" title="Yeni kupon">+ Yeni kupon</button></div>`;
  let body;
  if (!cur) body = '<p class="muted pad">Taslak kupon yok. "+ Yeni kupon" ile başlayın ya da bir seçime "Ekle" deyin.</p>';
  else {
    const k = cpCalc(cur), stake = cur.stake ?? store.get('stake', 100);
    body = `<div class="cphead"><input class="cpname" data-cpname="${cur.id}" value="${esc(cur.name)}" aria-label="Kupon adı">
        <button class="btn small soft" data-cpdel="${cur.id}">Sil</button></div>
      ${cur.items.length ? cur.items.map(i => `<div class="sitem">
        <div><b>${esc(i.label)}</b><div class="m">${esc(i.home)} – ${esc(i.away)} · ${esc(fmtTime(i.kickoff).reverse().join(' '))}</div>
          <div class="m">Olasılık ${pct(i.prob, 1)} · adil oran ${odd(i.fair)}</div></div>
        <div class="o">${odd(i.price || i.fair)}${i.price ? '' : '<small>adil</small>'}</div>
        <div class="itf">
          <label>iddaa oranı<input type="number" step="0.01" min="1.01" inputmode="decimal" data-itprice="${i.id}" value="${i.price ?? ''}" placeholder="yazın"></label>
          <label>Maç kodu<input inputmode="numeric" data-itcode="${i.id}" value="${esc(i.mac_kodu ?? '')}" placeholder="bültenden"></label>
          <label>MBS<select data-itmbs="${i.id}"><option value="">–</option>${[1, 2, 3, 4, 5].map(v => `<option ${i.mbs === v ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
        </div>
        <button data-itdel="${i.id}">Çıkar</button></div>`).join('') : '<p class="muted">Kupon boş. Maç ayrıntılarından ya da tahmin listelerinden "Ekle" ile seçim ekleyin.</p>'}
      ${cur.items.length ? `<div class="totals"><span>Toplam oran</span><b>${k.odds.toFixed(2)}</b><span>Tutma olasılığı</span><b>${pct(k.prob, 2)}</b>
        <span>Beklenen getiri</span><b class="${k.ev > 0 ? 'pos' : 'neg2'}">${k.ev > 0 ? '+' : ''}${pct(k.ev, 1)}</b>
        <label style="grid-column:1/-1">Tutar (TL)<input type="number" min="0" step="1" data-cpstake="${cur.id}" value="${stake}"></label>
        <span>Olası kazanç</span><b>${(stake * k.odds).toFixed(2)} TL</b>
        <label style="grid-column:1/-1">iddaa kupon no / kısa kod (isteğe bağlı)<input data-cpno="${cur.id}" value="${esc(cur.iddaa_no ?? '')}" placeholder="iddaa'daki kupon numarası"></label></div>
        ${k.missing ? `<p class="hint">${k.missing} seçimde iddaa oranı girilmedi, adil oran kullanıldı. Gerçek kazancın doğru hesaplanması için iddaa'daki oranları yazın.</p>` : ''}
        ${k.mbsBad ? `<p class="warn">Bu kuponda MBS ${k.mbs} olan maç var: iddaa en az ${k.mbs} maçlık kupon ister (şu an ${cur.items.length}).</p>` : ''}
        ${cur.items.length > 3 ? `<p class="hint">Uyarı: ${cur.items.length} maçlık kuponun tutma olasılığı %${(k.prob * 100).toFixed(1)}. Maç sayısı arttıkça kaybetme ihtimali hızla büyür.</p>` : ''}
        <div class="row gap wrap"><button class="btn small" data-cpplay="${cur.id}">Oynadım olarak kaydet</button>
          <button class="btn small soft" data-cpcopy="${cur.id}">Kopyala</button></div>` : ''}`;
  }
  const sm = S.csum;
  const hist = played.length ? `<div class="cphist"><div class="row gap wrap" style="justify-content:space-between"><h3>Oynanan kuponlar</h3>
      <button class="btn small soft" id="cpSettle">Sonuçları kontrol et</button></div>
      ${sm ? `<div class="cpsum"><span>Yatırılan <b>${sm.staked.toFixed(2)}</b></span><span>Dönen <b>${sm.returned.toFixed(2)}</b></span>
        <span>Kâr <b class="${sm.profit >= 0 ? 'pos' : 'neg2'}">${sm.profit >= 0 ? '+' : ''}${sm.profit.toFixed(2)}</b></span>
        <span>${sm.won} kazandı · ${sm.lost} kaybetti${sm.open ? ` · ${sm.open} bekliyor (${sm.pending_stake.toFixed(0)} TL)` : ''}</span></div>` : ''}
      ${played.map(c => { const k = cpCalc(c), open = S.openCp.has(c.id), odds = c.odds || k.odds; return `<div class="cprow">
        <button class="cpline" data-cpopen="${c.id}"><span><b>${esc(c.name)}</b><small>${c.items.length} maç · ${c.played ? new Date(c.played * 1000).toLocaleDateString('tr-TR', {day: 'numeric', month: 'short'}) : ''}${c.iddaa_no ? ' · ' + esc(c.iddaa_no) : ''}</small></span>
          <span class="r"><span class="st s-${c.status === 'kazandi' ? 'kazandı' : c.status === 'kaybetti' ? 'kaybetti' : c.status === 'oynandi' ? 'bekliyor' : ''}">${esc(CP_ST[c.status])}</span>
          <small>${(c.stake || 0).toFixed(0)} TL × ${odds.toFixed(2)}${c.status === 'kazandi' ? ` = <b class="pos">${c.payout.toFixed(2)}</b>` : ''}</small></span></button>
        ${open ? `<div class="cpitems">${c.items.map(i => `<div><span>${i.mac_kodu ? `<code>${esc(i.mac_kodu)}</code> ` : ''}${esc(i.home)} – ${esc(i.away)}: <b>${esc(i.label)}</b> @ ${odd(i.price || i.fair)}</span>
          <span class="st s-${esc(i.status)}">${esc(IT_ST[i.status] || i.status)}${i.score ? ' ' + esc(i.score) : ''}</span></div>`).join('')}
          <div class="row gap"><button class="btn small soft" data-cpdel="${c.id}">Sil</button>${c.status === 'oynandi' ? `<button class="btn small soft" data-cpcancel="${c.id}">İptal et</button>` : ''}</div></div>` : ''}
      </div>`; }).join('')}</div>` : '';
  $('#slipBody').innerHTML = tabs + body + hist;
}
function cpText(cp) {
  const k = cpCalc(cp);
  return `${cp.name}\n` + cp.items.map(i => `${i.mac_kodu ? '[' + i.mac_kodu + '] ' : ''}${i.home} – ${i.away}: ${i.label} @ ${odd(i.price || i.fair)}`).join('\n')
    + `\nToplam oran: ${k.odds.toFixed(2)}${cp.stake ? ` · Tutar: ${cp.stake} TL` : ''}`;
}

// ------------------------------------------------------------ sakatlık / kadro
async function loadExtra(key, id) {
  const L = S.loaded.get(key), m = L?.matches.find(x => x.id === id); if (!m) return;
  const box = document.getElementById('extra-' + id); if (box) box.innerHTML = '<p class="muted"><span class="spin"></span>Getiriliyor…</p>';
  try {
    const q = new URLSearchParams({home: m.home, away: m.away, kickoff: m.time});
    S.extra.set(id, await api(`/api/extra/${encodeURIComponent(key)}/${encodeURIComponent(id)}?${q}`));
  } catch (e) { S.extra.set(id, {error: e.message}); }
  const b = document.getElementById('extra-' + id); if (b) b.innerHTML = extraHtml(S.extra.get(id));
}

// ------------------------------------------------------------ günün tahminleri
const TIER_NAMES = {'güvenli': 'Güvenli', 'orta': 'Orta risk', 'yüksek': 'Yüksek oran'};
async function runDaily(favs) {
  if (favs) {
    const ks = [...S.favs].filter(k => !S.loaded.has(k));
    if (!S.favs.size) { toast('Önce lig adının yanındaki yıldızla favori ekleyin.'); return; }
    for (const k of ks) await loadLeague(k);
  }
  const keys = S.order.filter(k => S.loaded.get(k)?.matches);
  const el = $('#dailyOut');
  if (!keys.length) { el.innerHTML = '<div class="empty card"><b>Önce lig yükleyin</b>Günün tahminleri yüklü liglerdeki maçlardan seçilir.</div>'; return; }
  el.innerHTML = '<p class="muted"><span class="spin"></span>Tahminler hazırlanıyor…</p>';
  const rec = $('#dailyRecord').checked; store.set('dailyRecord', rec);
  const strict = $('#dailyStrict').checked; store.set('dailyStrict', strict);
  try {
    S.daily = await api(`/api/daily?keys=${encodeURIComponent(keys.join(','))}&weight=${effW()}&record=${rec}&foreign=${S.src !== 'iddaa'}&strict=${strict}&${critQS()}`);
    renderDaily();
    if (S.daily.saved) { toast(`${S.daily.saved} yeni tahmin başarı takibine kaydedildi`); S.hist = null; }
  } catch (e) { el.innerHTML = `<p class="warn err">${esc(e.message)}</p>`; }
}
function renderDaily() {
  const d = S.daily, el = $('#dailyOut'); if (!d) return;
  const tiers = Object.entries(d.tiers);
  el.innerHTML = `<p class="hint">Önümüzdeki ${d.window_hours} saatteki ${d.matches} maçtan seçildi. Her maçtan en fazla bir seçim alınır.${d.strict ? ' Yalnızca emin olunanlar: model ile piyasanın uyuştuğu seçimler.' : ''}${d.errors.length ? ' Yüklenemeyen: ' + esc(d.errors.join('; ')) : ''}</p>
  <div class="tiers">${tiers.map(([k, t], i) => `<section class="tier t-${esc(k)}"><header><h3>${esc(TIER_NAMES[k] || k)}</h3><span>${esc(t.desc)} · oran ${t.range[0].toFixed(2)}–${t.range[1].toFixed(2)}</span></header>
    ${t.items.length ? t.items.map((it, j) => { const p = it.pick, [hm, day] = fmtTime(it.match.time); return `<article class="tip">
      <div class="tm">${esc(day)} ${esc(hm)} · ${esc(it.league.name)}</div>
      <div class="mt">${esc(it.match.home)} – ${esc(it.match.away)}</div>
      <div class="pk"><b>${esc(p.label)}</b><span class="od">${odd(p.price || p.fair)}${p.price ? '' : '<small> adil</small>'}</span></div>
      <div class="meta"><span>Olasılık ${pct(p.prob)}</span>${p.edge != null ? `<span class="${p.edge > 0 ? 'pos' : ''}">Değer ${p.edge > 0 ? '+' : ''}${pct(p.edge, 1)}</span>` : ''}${p.bookmaker ? `<span>${esc(p.bookmaker)}</span>` : ''}${p.agree ? `<span class="agree" title="Model ${pct(p.model_p)}, piyasa ${pct(p.market_p)}">✓ model ve piyasa uyumlu</span>` : ''}</div>
      <button class="add" data-daily="${i}|${j}">Kupona ekle</button></article>`; }).join('') : '<p class="muted pad">Bu seviyeye uyan seçim yok.</p>'}
  </section>`).join('')}</div>`;
}

// ------------------------------------------------------------ başarı geçmişi
async function loadHistory(settle) {
  const el = $('#histOut');
  el.innerHTML = '<p class="muted"><span class="spin"></span>' + (settle ? 'Biten maçların sonuçları kontrol ediliyor…' : 'Yükleniyor…') + '</p>';
  try {
    if (settle) { const r = await api('/api/settle', {method: 'POST'}); if (r.errors?.length) toast(r.errors[0]); if (r.quota) renderChips(r.quota); }
    S.hist = await api('/api/history?days=' + ($('#histDays')?.value || 90));
    renderHistory();
  } catch (e) { el.innerHTML = `<p class="warn err">${esc(e.message)}</p>`; }
}
function sumRow(name, v) {
  return `<tr><td>${esc(name)}</td><td>${v.n}</td><td>${v.won}</td><td>${pct(v.hit, 1)}</td><td>${pct(v.expected_hit, 1)}</td>
    <td class="${v.profit > 0 ? 'pos' : 'neg'}">${v.profit > 0 ? '+' : ''}${v.profit.toFixed(2)}</td><td>${v.roi == null ? '–' : (v.roi > 0 ? '+' : '') + pct(v.roi, 1)}</td></tr>`;
}
function renderHistory() {
  const h = S.hist, el = $('#histOut'), t = h.total;
  const stTxt = {'kazandı': 'Kazandı', 'kaybetti': 'Kaybetti', 'iade': 'İade', 'bekliyor': 'Bekliyor', 'sonuçsuz': 'Sonuçsuz'};
  const head = '<thead><tr><th>Grup</th><th>Seçim</th><th>Tutan</th><th>İsabet</th><th>Beklenen</th><th>Kâr (birim)</th><th>ROI</th></tr></thead>';
  el.innerHTML = (h.demo ? '<p class="warn">Demo modu: geçmiş, örnek maçlar ve rastgele üretilmiş skorlarla oluşturuldu. Gerçek anahtarlarla yalnızca gerçek kayıtlar gösterilir.</p>' : '')
  + `<div class="kpis">
      <div><span>Sonuçlanan</span><b>${t.n}</b><small>${h.pending} bekliyor</small></div>
      <div><span>İsabet</span><b>${pct(t.hit, 1)}</b><small>model beklentisi ${pct(t.expected_hit, 1)}</small></div>
      <div><span>Kâr</span><b class="${t.profit >= 0 ? 'pos' : 'neg2'}">${t.profit >= 0 ? '+' : ''}${t.profit.toFixed(2)}</b><small>her seçime 1 birim</small></div>
      <div><span>ROI</span><b class="${(t.roi || 0) >= 0 ? 'pos' : 'neg2'}">${t.roi == null ? '–' : (t.roi > 0 ? '+' : '') + pct(t.roi, 1)}</b><small>yatırılan başına getiri</small></div>
    </div>
    <div class="fig" id="curve"><svg></svg></div>
    <div class="two">
      <div class="card tablecard"><h3>Seviyeye göre</h3><div class="scroll"><table>${head}<tbody>${Object.entries(h.by_tier).map(([k, v]) => sumRow(TIER_NAMES[k] || (k === '—' ? 'Kupon / elle' : k), v)).join('') || '<tr><td colspan="7" class="muted">Kayıt yok</td></tr>'}</tbody></table></div></div>
      <div class="card tablecard"><h3>Pazara göre</h3><div class="scroll"><table>${head}<tbody>${Object.entries(h.by_market).map(([k, v]) => sumRow(k, v)).join('') || '<tr><td colspan="7" class="muted">Kayıt yok</td></tr>'}</tbody></table></div></div>
    </div>
    <div class="card tablecard"><h3>Kayıtlar</h3>
    <div class="scroll"><table class="recs"><thead><tr><th>Maç saati</th><th>Maç</th><th>Seçim</th><th>Oran</th><th>Olasılık</th><th>Kaynak</th><th>Skor</th><th>Durum</th><th></th></tr></thead><tbody>
    ${h.rows.slice(0, S.histShow || 40).map(r => { const [hm, d] = fmtTime(r.kickoff); return `<tr><td>${esc(d)} ${esc(hm)}</td><td>${esc(r.home)} – ${esc(r.away)}<br><span class="muted">${esc(r.league)}</span></td>
      <td>${esc(r.label)}</td><td>${odd(r.price || r.fair)}</td><td>${pct(r.prob)}</td><td>${esc(r.source)}${r.tier ? ' · ' + esc(TIER_NAMES[r.tier] || r.tier) : ''}</td>
      <td>${esc(r.score || '')}${r.ht_score ? ` <span class="muted">(İY ${esc(r.ht_score)})</span>` : ''}</td><td><span class="st s-${esc(r.status)}">${esc(stTxt[r.status] || r.status)}</span></td>
      <td>${r.status === 'bekliyor' ? `<button class="add" data-untrack="${esc(r.pid)}">Sil</button>` : ''}</td></tr>`; }).join('') || '<tr><td colspan="9" class="muted">Henüz kayıt yok. Günün tahminleri ve kupona eklenen seçimler buraya kaydedilir.</td></tr>'}
    </tbody></table></div></div>${h.rows.length > (S.histShow || 40) ? `<button class="btn ghost small" id="histMore" style="margin-top:10px">Daha fazla göster (${h.rows.length - (S.histShow || 40)} kayıt daha)</button>` : ''}`;
  drawCurve();
}
function drawCurve() {
  const box = $('#curve'); if (!box || !S.hist) return;
  const svg = box.querySelector('svg'), pts = S.hist.curve, W = box.clientWidth, H = box.clientHeight;
  const cs = getComputedStyle(box), cv = n => cs.getPropertyValue(n).trim();
  const MU = cv('--muted'), LN = cv('--line'), GR = cv('--green'), RD = cv('--red');
  if (!pts.length) { svg.innerHTML = `<text x="${W / 2}" y="${H / 2}" text-anchor="middle" fill="${MU}">Sonuçlanan tahmin olunca kâr eğrisi burada çizilir</text>`; return; }
  const P = {l: 44, r: 12, t: 16, b: 26}, vs = pts.map(p => p.v), lo = Math.min(0, ...vs), hi = Math.max(0, ...vs), span = (hi - lo) || 1;
  const x = i => P.l + (W - P.l - P.r) * (pts.length === 1 ? 1 : i / (pts.length - 1)), y = v => P.t + (H - P.t - P.b) * (1 - (v - lo) / span);
  const line = pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.v).toFixed(1)}`).join(''), last = pts[pts.length - 1];
  const ticks = [lo, 0, hi].filter((v, i, a) => a.indexOf(v) === i);
  svg.innerHTML = `${ticks.map(v => `<line x1="${P.l}" x2="${W - P.r}" y1="${y(v)}" y2="${y(v)}" stroke="${v === 0 ? MU : LN}"/><text x="${P.l - 6}" y="${y(v) + 4}" text-anchor="end" font-size="12" fill="${MU}">${v.toFixed(1)}</text>`).join('')}
    <path d="${line}" fill="none" stroke="${last.v >= 0 ? GR : RD}" stroke-width="2.5" stroke-linejoin="round"/>
    <circle cx="${x(pts.length - 1)}" cy="${y(last.v)}" r="4" fill="${last.v >= 0 ? GR : RD}"/>
    <text x="${P.l}" y="${H - 6}" font-size="12" fill="${MU}">${esc(fmtTime(pts[0].t)[1])}</text><text x="${W - P.r}" y="${H - 6}" text-anchor="end" font-size="12" fill="${MU}">${esc(fmtTime(last.t)[1])} · ${last.v >= 0 ? '+' : ''}${last.v.toFixed(2)} birim</text>`;
}
const curveObs = new ResizeObserver(() => drawCurve());

// ------------------------------------------------------------ otomatik yenileme ve bildirim
function askNotify() {
  if (!('Notification' in window)) { toast('Bu tarayıcı bildirimleri desteklemiyor.'); return; }
  Notification.requestPermission().then(p => { toast(p === 'granted' ? 'Bildirimler açık' : 'Bildirim izni verilmedi'); renderNotifyState(); });
}
function renderNotifyState() {
  const s = $('#notifyState'); if (!s) return;
  s.textContent = !('Notification' in window) ? 'Desteklenmiyor' : Notification.permission === 'granted' ? 'İzin verildi' : Notification.permission === 'denied' ? 'Engellendi (Chrome ayarlarından açın)' : 'İzin verilmedi';
}
function checkValueAlerts() {
  const th = (+$('#notifyEdge').value || 5) / 100, fresh = [];
  for (const {L, m, c} of allMatches()) for (const p of c.picks) {
    if (p.edge != null && p.edge >= th) { const id = m.id + '|' + p.code; if (!S.seenValue.has(id)) { S.seenValue.add(id); fresh.push({L, m, p}); } }
  }
  store.set('seen', [...S.seenValue].slice(-2000));
  if (!fresh.length) return;
  fresh.sort((a, b) => b.p.edge - a.p.edge);
  const top = fresh[0], msg = `${top.m.home} – ${top.m.away}: ${top.p.label} @ ${odd(top.p.price)} (değer +${pct(top.p.edge, 1)})`;
  if ('Notification' in window && Notification.permission === 'granted') {
    try { new Notification(fresh.length > 1 ? `${fresh.length} yeni değerli oran` : 'Yeni değerli oran', {body: msg}); } catch {}
  }
  toast(msg);
}
let autoTimer = null;
function setupAuto() {
  clearInterval(autoTimer);
  const min = +$('#autoMin').value; store.set('autoMin', min); store.set('notifyEdge', +$('#notifyEdge').value);
  if (!min) return;
  autoTimer = setInterval(async () => {
    for (const k of [...S.order]) {
      try { const js = await api(`/api/league/${encodeURIComponent(k)}?${critQS()}`); S.loaded.set(k, js); renderChips(js.quota); } catch {}
    }
    renderAll(); checkValueAlerts();
  }, min * 60000);
}

// ------------------------------------------------------------ geriye dönük test
const BT_COLORS = ['--green', '--pri', '--amber', '--red', '--muted'];
async function initBacktest() {
  if (S.btOpt) return;
  try { S.btOpt = await api('/api/backtest/options'); } catch (e) { $('#btOut').innerHTML = `<p class="warn err">${esc(e.message)}</p>`; return; }
  const o = S.btOpt, saved = store.get('bt', {});
  const focusDiv = S.focus && o.odds_to_div[S.focus];
  $('#btSrc').innerHTML = Object.entries(o.sources).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join('');
  $('#btSrc').value = saved.source || (o.has_football ? 'af' : 'fd');
  $('#btModel').innerHTML = Object.entries(o.models).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join('');
  $('#btModel').value = saved.model || 'dc';
  btSrcUI();
  $('#btDiv').innerHTML = o.leagues.map(l => `<option value="${esc(l.div)}">${esc(l.country)} · ${esc(l.name)}</option>`).join('');
  $('#btDiv').value = focusDiv || saved.div || 'T1';
  $('#btStake').innerHTML = Object.entries(o.stakes).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join('');
  $('#btStake').value = saved.stake || 'avg';
  const def = saved.seasons || o.seasons.slice(1, 3).map(x => x.code);
  renderBtLinks();
  $('#btSeasons').innerHTML = o.seasons.map(x => `<label><input type="checkbox" value="${esc(x.code)}" ${def.includes(x.code) ? 'checked' : ''}> ${esc(x.label)}${x.current ? ' (sürüyor)' : ''}</label>`).join('');
}
function btSrcUI() {
  const af = $('#btSrc').value === 'af';
  $('#btStakeL').hidden = af; $('.btup').hidden = af;
  $('#btNote').textContent = af ? 'API-Football: sezon başına 1 istek, bitmiş sezonlar bir kez indirilip saklanır. Geçmiş oranlar olmadığı için kâr değil isabet ölçülür. Ücretsiz plan yalnızca bazı sezonları kapsayabilir.' : '';
}
function renderBtLinks() {
  const o = S.btOpt; if (!o) return;
  const div = $('#btDiv').value, seasons = $$('#btSeasons input:checked').map(i => i.value);
  const list = (seasons.length ? seasons : o.seasons.slice(1, 3).map(x => x.code));
  $('#btLinks').innerHTML = list.map(c => `<a href="${esc(o.base)}/${esc(c)}/${esc(div)}.csv" target="_blank" rel="noopener">${esc(div)} · ${esc(c.slice(0, 2))}/${esc(c.slice(2))} indir</a>`).join('');
  const saved = (o.saved || []).filter(x => x.div === div).map(x => x.season.slice(0, 2) + '/' + x.season.slice(2));
  $('#btSaved').textContent = saved.length ? `Bilgisayarda kayıtlı: ${saved.join(', ')}` : 'Bu lig için kayıtlı dosya yok.';
}
async function uploadCsv(files) {
  let ok = 0;
  for (const f of files) {
    try {
      const r = await fetch('/api/backtest/upload', {method: 'POST', body: await f.arrayBuffer()});
      const js = await r.json();
      if (!r.ok) throw new Error(js.detail || 'Yüklenemedi');
      ok++; toast(`${js.league} ${js.season.slice(0, 2)}/${js.season.slice(2)} eklendi (${js.matches} maç)`);
    } catch (e) { toast(`${f.name}: ${e.message}`); }
  }
  if (ok) { S.btOpt = null; await initBacktest(); }
}
function renderBtCrit() { const el = $('#btCrit'); if (el) el.innerHTML = $('#critSum').innerHTML.replace(/<span class="ctag">Sakatlık<\/span>/, ''); }
async function runBacktest() {
  const div = $('#btDiv').value, stake = $('#btStake').value, seasons = $$('#btSeasons input:checked').map(i => i.value), source = $('#btSrc').value, model = $('#btModel').value;
  if (!seasons.length) { toast('En az bir sezon seçin.'); return; }
  store.set('bt', {div, stake, seasons, source, model});
  const c = S.crit, q = new URLSearchParams({div, stake, source, model, seasons: seasons.join(','), weight: effW(), goals: c.goals, table: c.table, form: c.form, fs: c.fs, ts: c.ts});
  $('#btOut').innerHTML = `<div class="card pad"><span class="spin"></span>Veri indiriliyor ve ${seasons.length} sezon tahmin ediliyor… İlk seferde birkaç saniye sürebilir.</div>`;
  $('#btRun').disabled = true;
  try { S.bt = await api('/api/backtest?' + q); renderBacktest(); }
  catch (e) { $('#btOut').innerHTML = `<p class="warn err">${esc(e.message)}</p>`; }
  $('#btRun').disabled = false;
}
function btVerdict(r) {
  const st = r.strategies.filter(s => s.key !== 'favori' && s.n >= 30);
  const pos = st.filter(s => s.roi > 0).sort((a, b) => b.roi - a.roi);
  const fav = r.strategies.find(s => s.key === 'favori');
  if (!st.length) return 'Yeterli seçim çıkmadı; daha fazla sezon seçin.';
  if (pos.length) return `${pos.map(s => `${s.name} (${s.n} seçim, ROI +${pct(s.roi, 1)})`).join(', ')} bu ayarlarla kâr ederdi. Az seçimli sonuçlar şansa bağlı olabilir; birkaç sezonda tutarlı olup olmadığına bakın.`;
  return `Bu ayarlarla hiçbir strateji kâr etmezdi. En az zarar eden: ${st.sort((a, b) => b.roi - a.roi)[0].name} (ROI ${pct(st[0].roi, 1)}). Karşılaştırma için hep favoriye oynamak ROI ${pct(fav.roi, 1)} verirdi. Bahis şirketlerinin kâr payını yenmek zordur; kriterleri ve piyasa payını değiştirip tekrar deneyin.`;
}
function compareHtml(r) {
  const b = r.compare?.basit, d = r.compare?.dc; if (!b?.n || !d?.n) return '';
  const better = d.logloss < b.logloss;
  const row = (lab, x, y, f, lowGood) => { const xb = lowGood ? x < y : x > y; return `<tr><td>${lab}</td><td class="${xb ? 'pos' : ''}">${f(x)}</td><td class="${!xb && x !== y ? 'pos' : ''}">${f(y)}</td></tr>`; };
  return `<div class="card pad"><h3>Model karşılaştırması (aynı ${d.n} maç, piyasa karışımı olmadan)</h3>
    <div class="scroll"><table><thead><tr><th></th><th>Dixon-Coles</th><th>Basit model</th></tr></thead><tbody>
      ${row('Maç sonucu doğru', d.acc, b.acc, v => pct(v, 1), false)}
      ${row('2.5 alt/üst doğru', d.ou_acc, b.ou_acc, v => pct(v, 1), false)}
      ${row('Log kaybı (düşük iyi)', d.logloss, b.logloss, v => v.toFixed(3), true)}
    </tbody></table></div>
    <p class="hint">${better ? 'Dixon-Coles bu ligde daha iyi tahmin ediyor.' : 'Bu ligde basit model daha iyi çıktı; daha fazla sezonla tekrar deneyin.'}${r.warmup_season ? ` Dixon-Coles, ${esc(r.warmup_season.slice(0, 2) + '/' + r.warmup_season.slice(2))} sezonunu ısınma için kullandı (o sezon tahmin edilmedi).` : ''}</p></div>`;
}
function modelHtml(r) {
  const m = r.model; if (!m || !m.n) return '';
  const bands = m.bands.filter(b => b.n).map(b => `<tr><td>%${esc(b.band)}</td><td>${b.n}</td><td><b>${pct(b.hit, 1)}</b></td></tr>`).join('');
  return `<div class="card pad"><h3>Modelin isabeti · ${esc(r.model_name || '')}</h3>
    <div class="kpis small4">
      <div><span>Maç sonucu doğru</span><b>${pct(m.acc, 1)}</b><small>${m.n} maçta en olası sonuç</small></div>
      <div><span>2.5 alt/üst doğru</span><b>${pct(m.ou_acc, 1)}</b><small>%50 üstü olan taraf</small></div>
      <div><span>Hep ev sahibi deseydik</span><b>${pct(m.home_rate, 1)}</b><small>karşılaştırma</small></div>
      <div><span>Log kaybı</span><b>${m.logloss?.toFixed(3) ?? '–'}</b><small>rastgele tahmin ${m.uniform_logloss.toFixed(3)}; düşük olan iyi</small></div>
    </div>
    ${bands ? `<h3 style="margin-top:14px">Model ne kadar emin olduğunda ne kadar tutuyor?</h3>
      <div class="scroll"><table><thead><tr><th>Modelin en yüksek olasılığı</th><th>Maç</th><th>Gerçekte tutan</th></tr></thead><tbody>${bands}</tbody></table></div>
      <p class="hint">Örneğin %60–70 satırında isabet %60–70 civarındaysa model doğru kalibre edilmiş demektir. Çok altındaysa model fazla iddialı.</p>` : ''}
  </div>`;
}
function renderBacktest() {
  const r = S.bt, w = r.weights, cur = Math.round(r.weight * 100);
  if (r.source === 'af') {
    $('#btOut').innerHTML = `<div class="card pad bthead"><div><b>${esc(r.country)} · ${esc(r.league)}</b> · ${r.seasons.map(x => esc(x.season.slice(0, 2) + '/' + x.season.slice(2))).join(', ')} · ${r.matches} maç, ${r.predicted} tahmin</div>
      <span class="muted">Kaynak: ${esc(r.source_name)} · ${r.model_key === 'dc' ? (r.warmup_season ? 'önceki sezon ısınma için kullanıldı' : 'önceki sezon bulunamadı; ilk haftalar tahmin edilmedi') : 'her takımın ilk 4 maçı ısınma için atlandı'}</span>
      ${r.messages.length ? `<p class="warn">${esc(r.messages.join(' · '))}</p>` : ''}
      <p class="verdict">Bu kaynakta geçmiş oranlar olmadığı için kâr/zarar hesaplanamaz; burada istatistik modelinin ne kadar doğru tahmin ettiği ölçülür. Kâr testi için oranlı CSV dosyası gerekir.</p></div>
      ${modelHtml(r)}
      ${compareHtml(r)}
      <div class="two">
        <div class="card pad"><h3>Kalibrasyon: maç sonucu</h3><div class="fig calfig" id="btCal1"><svg></svg></div><p class="hint">Noktalar köşegene ne kadar yakınsa olasılıklar o kadar doğru.</p></div>
        <div class="card pad"><h3>Kalibrasyon: 2.5 üst</h3><div class="fig calfig" id="btCal2"><svg></svg></div></div>
      </div><div id="btCurve" hidden><svg></svg></div>`;
    drawBt(); return;
  }
  const rows = r.strategies.map((s, i) => `<tr><td><i class="dot" style="background:var(${BT_COLORS[i]})"></i>${esc(s.name)}<small>${esc(s.desc)}</small></td>
    <td>${s.n}</td><td>${pct(s.hit, 1)}</td><td>${pct(s.expected_hit, 1)}</td><td>${s.avg_odds ? s.avg_odds.toFixed(2) : '–'}</td>
    <td class="${s.profit > 0 ? 'pos' : 'neg2'}">${s.profit > 0 ? '+' : ''}${s.profit.toFixed(1)}</td><td class="${(s.roi || 0) > 0 ? 'pos' : 'neg2'}">${s.roi == null ? '–' : (s.roi > 0 ? '+' : '') + pct(s.roi, 1)}</td></tr>`).join('');
  $('#btOut').innerHTML = `
    <div class="card pad bthead"><div><b>${esc(r.country)} · ${esc(r.league)}</b> · ${r.seasons.map(x => esc(x.season.slice(0, 2) + '/' + x.season.slice(2))).join(', ')} · ${r.matches} maç, ${r.predicted} tahmin
</div>
      <span class="muted">${esc(r.model_name || '')} · ${r.model_key === 'dc' ? (r.warmup_season ? 'önceki sezon ısınma için kullanıldı' : 'ilk haftalar ısınma için atlandı') : 'her takımın ilk 4 maçı ısınma için atlandı'} · yatırım oranı: ${esc(r.stake)} · piyasa payı %${cur}</span>
      ${r.messages.length ? `<p class="warn">${esc(r.messages.join(' · '))}</p>` : ''}
      <p class="verdict">${esc(btVerdict(r))}</p></div>
    <div class="card tablecard scroll"><h3>Stratejiler</h3><table class="btt"><thead><tr><th>Strateji</th><th>Seçim</th><th>İsabet</th><th>Model beklentisi</th><th>Ort. oran</th><th>Kâr (birim)</th><th>ROI</th></tr></thead><tbody>${rows}</tbody></table>
      <p class="hint">İsabet model beklentisinden düşükse model fazla iddialı demektir. ROI, yatırılan her 1 birim için ortalama kâr ya da zarardır.</p></div>
    <div class="card pad"><h3>Kâr eğrisi</h3><div class="fig btfig" id="btCurve"><svg></svg></div></div>
    ${modelHtml(r)}
    ${compareHtml(r)}
    <div class="two">
      <div class="card pad"><h3>Kalibrasyon: maç sonucu</h3><div class="fig calfig" id="btCal1"><svg></svg></div><p class="hint">Noktalar köşegene ne kadar yakınsa olasılıklar o kadar doğru. Örneğin %60 dediğimiz sonuçlar gerçekten %60 civarında gerçekleşmeli.</p></div>
      <div class="card pad"><h3>Kalibrasyon: 2.5 üst</h3><div class="fig calfig" id="btCal2"><svg></svg></div></div>
    </div>
    ${w.best != null ? `<div class="card pad"><h3>En iyi piyasa payı</h3><div class="fig wfig" id="btW"><svg></svg></div>
      <p>Geçmiş ${w.n} maçta maç sonucu olasılıklarını en iyi tahmin eden ayar: <b>piyasa payı %${Math.round(w.best * 100)}</b> (şu an %${cur}). Değer ne kadar düşükse tahmin o kadar iyi.</p>
      ${Math.round(w.best * 100) !== Math.round(S.w * 100) ? `<button class="btn small" id="btApplyW" data-w="${w.best}">Piyasa payını %${Math.round(w.best * 100)} yap</button>` : '<p class="hint">Şu anki ayarınız zaten en iyisi.</p>'}</div>` : ''}`;
  drawBt();
}
function drawBt() {
  if (!S.bt || !$('#btCurve')) return;
  const cs = getComputedStyle(document.documentElement), cv = n => cs.getPropertyValue(n).trim();
  const MU = cv('--muted'), LN = cv('--line'), INK = cv('--ink');
  // kâr eğrileri
  (() => {
    const box = $('#btCurve'), svg = box.querySelector('svg'), W = box.clientWidth, H = box.clientHeight, P = {l: 46, r: 12, t: 12, b: 26};
    const series = S.bt.strategies.map((s, i) => ({c: cv(BT_COLORS[i]), pts: s.curve, name: s.name}));
    const all = series.flatMap(s => s.pts.map(p => p[1])).concat([0]);
    const lo = Math.min(...all), hi = Math.max(...all), span = (hi - lo) || 1;
    const y = v => P.t + (H - P.t - P.b) * (1 - (v - lo) / span);
    const lines = series.filter(s => s.pts.length).map(s => {
      const n = s.pts.length, x = i => P.l + (W - P.l - P.r) * (n === 1 ? 1 : i / (n - 1));
      return `<path d="${s.pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p[1]).toFixed(1)}`).join('')}" fill="none" stroke="${s.c}" stroke-width="2"/>`;
    }).join('');
    svg.innerHTML = [lo, 0, hi].filter((v, i, a) => a.indexOf(v) === i).map(v => `<line x1="${P.l}" x2="${W - P.r}" y1="${y(v)}" y2="${y(v)}" stroke="${v === 0 ? MU : LN}" ${v === 0 ? 'stroke-dasharray="4 4"' : ''}/><text x="${P.l - 6}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="${MU}">${v.toFixed(0)}</text>`).join('')
      + lines + `<text x="${P.l}" y="${H - 6}" font-size="11" fill="${MU}">Seçimler zaman sırasıyla →</text>`;
  })();
  // kalibrasyon
  for (const [id, key] of [['#btCal1', '1X2'], ['#btCal2', 'Ü2.5']]) {
    const box = $(id), svg = box.querySelector('svg'), W = box.clientWidth, H = box.clientHeight, P = {l: 40, r: 18, t: 10, b: 24};
    const x = v => P.l + (W - P.l - P.r) * v, y = v => P.t + (H - P.t - P.b) * (1 - v);
    const bins = S.bt.calibration[key].filter(b => b.n >= 8), mx = Math.max(1, ...bins.map(b => b.n));
    svg.innerHTML = [0, .5, 1].map(v => `<line x1="${x(0)}" x2="${x(1)}" y1="${y(v)}" y2="${y(v)}" stroke="${LN}"/><text x="${P.l - 5}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="${MU}">${v * 100}%</text><text x="${x(v)}" y="${H - 6}" text-anchor="${v === 1 ? 'end' : v ? 'middle' : 'start'}" font-size="11" fill="${MU}">${v * 100}%</text>`).join('')
      + `<line x1="${x(0)}" y1="${y(0)}" x2="${x(1)}" y2="${y(1)}" stroke="${MU}" stroke-dasharray="4 4"/>`
      + bins.map(b => `<circle cx="${x(b.pred)}" cy="${y(b.actual)}" r="${(3 + 6 * Math.sqrt(b.n / mx)).toFixed(1)}" fill="${cv('--pri')}" fill-opacity=".75"><title>Tahmin ${pct(b.pred)} · gerçekleşen ${pct(b.actual)} · ${b.n} sonuç</title></circle>`).join('');
  }
  // piyasa payı taraması
  const wb = $('#btW');
  if (wb) {
    const svg = wb.querySelector('svg'), W = wb.clientWidth, H = wb.clientHeight, P = {l: 52, r: 12, t: 10, b: 24}, sc = S.bt.weights.scan;
    const vs = sc.map(s => s.logloss), lo = Math.min(...vs), hi = Math.max(...vs), span = (hi - lo) || 1;
    const x = w => P.l + (W - P.l - P.r) * w, y = v => P.t + (H - P.t - P.b) * (1 - (v - lo) / span), b = S.bt.weights.best;
    svg.innerHTML = `<path d="${sc.map((s, i) => `${i ? 'L' : 'M'}${x(s.w)},${y(s.logloss)}`).join('')}" fill="none" stroke="${cv('--pri')}" stroke-width="2"/>`
      + `<circle cx="${x(b)}" cy="${y(Math.min(...vs))}" r="5" fill="${cv('--green')}"/>`
      + [0, .5, 1].map(v => `<text x="${x(v)}" y="${H - 6}" text-anchor="${v === 1 ? 'end' : v ? 'middle' : 'start'}" font-size="11" fill="${MU}">piyasa %${v * 100}</text>`).join('')
      + `<text x="${P.l - 6}" y="${y(hi) + 4}" text-anchor="end" font-size="11" fill="${MU}">${hi.toFixed(3)}</text><text x="${P.l - 6}" y="${y(lo) + 4}" text-anchor="end" font-size="11" fill="${MU}">${lo.toFixed(3)}</text>`;
  }
}
const btObs = new ResizeObserver(() => drawBt());

// ------------------------------------------------------------ genel
function renderAll() {
  renderLeagues(); renderMatches(); renderValue(); renderTable(); renderPanel();
  if ($('#tab-builder').classList.contains('on')) runBuilder();
  renderSlip();
}

document.addEventListener('click', async e => {
  if (e.target.id === 'toastAct') { toast.act?.(); return; }
  const t = e.target.closest('button,[data-open]'); if (!t) return;
  const d = t.dataset;
  if (d.league) {
    S.focus = d.league === '*' ? null : d.league;
    switchTab('matches'); window.scrollTo({top: 0});
    if (S.focus && !S.loaded.has(S.focus)) loadLeague(S.focus); else { renderLeagues(); renderMatches(); }
  }
  else if (d.fav) { S.favs.has(d.fav) ? S.favs.delete(d.fav) : S.favs.add(d.fav); store.set('favs', [...S.favs]); renderLeagues(); }
  else if (d.refresh) {
    if (S.mode !== 'demo' && S.confirmRefresh !== d.refresh) { S.confirmRefresh = d.refresh; toast(`Bu işlem servisten güncel veri çeker ve yaklaşık ${credits()} kredi harcar. Onaylamak için tekrar basın.`); return; }
    S.confirmRefresh = null; loadLeague(d.refresh, true, S.mode === 'kayitli');
  }
  else if (d.live) loadLeague(d.live, false, true);
  else if (d.mode) setMode(d.mode);
  else if (d.unload) unloadLeague(d.unload);
  else if (d.add) { const [id, code] = d.add.split('|'); addSlip(id, code); }
  else if (d.cid) { S.cid = +d.cid; store.set('cid', S.cid); renderSlip(); }
  else if (t.id === 'cpNew') newCoupon();
  else if (d.itdel) cpCall(`/api/coupon-items/${d.itdel}`, 'DELETE');
  else if (d.cpdel) { if (S.confirmDel !== d.cpdel) { S.confirmDel = d.cpdel; toast('Kuponu silmek için tekrar basın.'); return; } S.confirmDel = null; cpCall(`/api/coupons/${d.cpdel}`, 'DELETE'); }
  else if (d.cpcancel) cpCall(`/api/coupons/${d.cpcancel}`, 'PATCH', {status: 'iptal'});
  else if (d.cpopen) { const id = +d.cpopen; S.openCp.has(id) ? S.openCp.delete(id) : S.openCp.add(id); renderSlip(); }
  else if (d.cpplay) {
    const id = +d.cpplay, cp = S.coupons.find(c => c.id === id), stake = +($(`[data-cpstake="${id}"]`)?.value || 0);
    const js = await cpCall(`/api/coupons/${id}`, 'PATCH', {status: 'oynandi', stake, odds: +cpCalc(cp).odds.toFixed(2)});
    if (js) toast('Kupon oynandı olarak kaydedildi. Maçlar bitince "Sonuçları kontrol et" ile sonuç işlenir.');
  }
  else if (d.cpcopy) {
    const cp = S.coupons.find(c => c.id === +d.cpcopy);
    try { await navigator.clipboard.writeText(cpText(cp)); toast('Kupon panoya kopyalandı'); } catch { toast('Kopyalanamadı'); }
  }
  else if (t.id === 'cpSettle') {
    if (S.mode !== 'demo' && !S.confirmSettle) { S.confirmSettle = true; toast('Sonuçlar için skorlar çekilir: lig başına yaklaşık 2 kredi (6 saat önbellekte kalır). Onaylamak için tekrar basın.'); return; }
    S.confirmSettle = false;
    try { const r = await api('/api/settle?live=true', {method: 'POST'}); if (r.errors?.length) toast(r.errors[0]); else toast('Sonuçlar güncellendi'); if (r.quota) renderChips(r.quota); } catch (e) { toast(e.message); }
    loadCoupons(); S.hist = null;
  }
  else if (d.tab) switchTab(d.tab);
  else if (d.extra) loadExtra(...d.extra.split('|'));
  else if (d.untrack) { await api('/api/track?pid=' + encodeURIComponent(d.untrack), {method: 'DELETE'}); loadHistory(false); }
  else if (t.id === 'dailyRun') runDaily(false);
  else if (t.id === 'dailyFavs') runDaily(true);
  else if (t.id === 'histRefresh') loadHistory(true);
  else if (t.id === 'quotaBtn') refreshQuota(true);
  else if (t.id === 'critApply') applyCrit();
  else if (t.id === 'btRun') runBacktest();
  else if (t.id === 'btApplyW') { S.w = +t.dataset.w; store.set('w', S.w); renderCritSum(); renderBtCrit(); renderCrit(); toast(`Piyasa payı %${Math.round(S.w * 100)} yapıldı. Maçlara uygulamak için Kriterler'de "Uygula"ya basın ya da testi yeniden çalıştırın.`); renderBacktest(); }
  else if (t.id === 'tuneRun') runTune();
  else if (t.id === 'critReset') { S.crit = {market: true, goals: true, table: true, form: true, injuries: false, auto: true, fs: 1, ts: 1, is: 1}; S.w = 0.6; renderCrit(); }
  else if (t.id === 'histMore') { S.histShow = (S.histShow || 40) + 100; renderHistory(); }
  else if (t.id === 'notifyPerm') askNotify();
  else if (d.daily) { const [i, j] = d.daily.split('|').map(Number); const it = S.daily.tiers[Object.keys(S.daily.tiers)[i]].items[j]; addSlip(it.match.id, it.pick.code); }
  else if (d.open) { S.sel = d.open; S.pmode = 'match'; renderMatches(); renderPanel(); openPanel(); }
  else if (d.pmode) { S.pmode = d.pmode; renderPanel(); }
  else if (t.id === 'addTop') { (S.lastTop || []).slice(0, 5).forEach(r => addSlip(r.m.id, r.p.code)); S.pmode = 'slip'; renderPanel(); openPanel(); }
});
document.addEventListener('keydown', e => {
  if (e.key === 'Enter' && e.target.dataset?.open) e.target.click();
});
document.addEventListener('input', e => {
  if (e.target.dataset?.crits) { S.crit[e.target.dataset.crits] = e.target.value / 100; e.target.nextElementSibling.textContent = '%' + e.target.value; return; }
  if (e.target.dataset?.critw != null) { S.w = e.target.value / 100; e.target.nextElementSibling.textContent = '%' + e.target.value;
    const h = e.target.closest('label').querySelector('.hint'); if (h) h.textContent = `Kalan %${100 - +e.target.value} istatistik modeline gider.`; return; }

});
document.addEventListener('change', e => {
  if (e.target.id === 'tableSel') { S.tableKey = e.target.value; renderTable(); }
  else if (e.target.dataset?.my) { setMy(e.target.dataset.my, e.target.value); renderMatches(); renderValue(); renderPanel(); toast(e.target.value ? 'iddaa oranı kaydedildi, değer yeniden hesaplandı' : 'iddaa oranı silindi'); }
  else if (e.target.dataset?.itprice) {
    const v = parseFloat(String(e.target.value).replace(',', '.')), id = +e.target.dataset.itprice;
    const it = S.coupons.flatMap(c => c.items).find(i => i.id === id);
    if (it) { setMy(it.event_id + '|' + it.code, e.target.value); renderMatches(); }
    cpCall(`/api/coupon-items/${id}`, 'PATCH', {price: v > 1 ? v : null});
  }
  else if (e.target.dataset?.itcode) cpCall(`/api/coupon-items/${e.target.dataset.itcode}`, 'PATCH', {mac_kodu: e.target.value.trim() || null});
  else if (e.target.dataset?.itmbs) cpCall(`/api/coupon-items/${e.target.dataset.itmbs}`, 'PATCH', {mbs: e.target.value ? +e.target.value : null});
  else if (e.target.dataset?.cpname) cpCall(`/api/coupons/${e.target.dataset.cpname}`, 'PATCH', {name: e.target.value.trim() || 'Kupon'});
  else if (e.target.dataset?.cpstake) { store.set('stake', +e.target.value || 0); cpCall(`/api/coupons/${e.target.dataset.cpstake}`, 'PATCH', {stake: +e.target.value || 0}); }
  else if (e.target.dataset?.cpno) cpCall(`/api/coupons/${e.target.dataset.cpno}`, 'PATCH', {iddaa_no: e.target.value.trim()});
  else if (e.target.id === 'btFile') { uploadCsv([...e.target.files]); e.target.value = ''; }
  else if (e.target.id === 'btDiv' || e.target.closest?.('#btSeasons')) renderBtLinks();
  else if (e.target.id === 'btSrc') btSrcUI();
  else if (e.target.dataset?.crit) { S.crit[e.target.dataset.crit] = e.target.checked; renderCrit(); }
  else if (e.target.id === 'srcSel') { S.src = e.target.value; store.set('src', S.src); renderAll(); if (S.daily) runDaily(false); }
});

function openNav() { document.body.classList.add('nav-open'); $('#menuBtn').setAttribute('aria-expanded', 'true'); }
function closeNav() { document.body.classList.remove('nav-open'); $('#menuBtn').setAttribute('aria-expanded', 'false'); }
function switchTab(name) {
  $$('.tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === name));
  const tb = $(`.tabs button[data-tab="${name}"] span`); if (tb) $('#pageTitle').textContent = tb.textContent;
  closeNav();
  $$('.tab').forEach(s => s.classList.toggle('on', s.id === 'tab-' + name));
  if (name === 'builder') runBuilder();
  if (name === 'history' && !S.hist) loadHistory(true);
  if (name === 'backtest') { initBacktest(); renderBtCrit(); }
  if (name === 'daily' && !S.daily && S.order.length) runDaily(false);
  store.set('tab', name);
}

$('#leagueSearch').addEventListener('input', renderLeagues);
$('#refreshLeagues').addEventListener('click', () => loadLeagues(true));
$('#loadFavs').addEventListener('click', async () => {
  const ks = [...S.favs].filter(k => !S.loaded.has(k));
  if (!ks.length) { toast(S.favs.size ? 'Favori liglerin hepsi zaten yüklü.' : 'Önce lig adının yanındaki yıldızla favori ekleyin.'); return; }
  for (const k of ks) await loadLeague(k);
});
renderCritSum(); renderCrit();

$('#mkChecks').innerHTML = MARKETS.map(([v, l, on]) => `<label><input type="checkbox" value="${esc(v)}" ${on ? 'checked' : ''}> ${esc(l)}</label>`).join('');
const savedCrit = store.get('crit', null); if (savedCrit) try { writeCrit(savedCrit); } catch {}
$('#crit').addEventListener('submit', e => { e.preventDefault(); runBuilder(); });
renderPresets();
$('#presetSave').addEventListener('click', () => {
  const c = readCrit();
  const name = $('#presetName').value.trim() || `Kriter ${Object.keys(S.presets).length + 1} · ${c.minOdds}-${c.maxOdds} · %${Math.round(c.minProb * 100)}+`;
  $('#presetName').value = '';
  S.presets[name] = c; store.set('presets', S.presets); renderPresets(); $('#presetSel').value = name; toast('Kriterler kaydedildi');
});
$('#presetSel').addEventListener('change', e => { const c = S.presets[e.target.value]; if (c) { writeCrit(c); runBuilder(); } });
$('#presetDel').addEventListener('click', () => { const n = $('#presetSel').value; if (n) { delete S.presets[n]; store.set('presets', S.presets); renderPresets(); } });

$('#themeBtn').addEventListener('click', () => {
  const root = document.documentElement;
  const dark = root.dataset.theme ? root.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  root.dataset.theme = dark ? 'light' : 'dark';
  store.set('theme', root.dataset.theme);
  toast(dark ? 'Açık mod' : 'Koyu mod');
  drawCurve();
});
$('#menuBtn').addEventListener('click', () => document.body.classList.contains('nav-open') ? closeNav() : openNav());
$('#navClose').addEventListener('click', closeNav);
$('#navScrim').addEventListener('click', closeNav);
$('#modeChip').addEventListener('click', openNav);
$('#slipBtn').addEventListener('click', () => { S.pmode = 'slip'; renderPanel(); openPanel(); });
$('#slipClose').addEventListener('click', closePanel);
$('#scrim').addEventListener('click', closePanel);
document.addEventListener('keydown', e => { if (e.key === 'Escape') { closePanel(); closeNav(); } });

$('#setBtn').addEventListener('click', () => {
  const s = S.status || {}, f = $('#setForm');
  f.odds_key.value = s.odds_key || ''; f.football_key.value = s.football_key || '';
  f.regions.value = s.regions || 'eu'; f.odds_ttl.value = s.odds_ttl || 120; f.stats_ttl.value = s.stats_ttl || 12;
  f.odds_reserve.value = s.odds_reserve ?? 50; f.football_reserve.value = s.football_reserve ?? 10;

  $('#setDlg').showModal();
});
$('#setForm').addEventListener('submit', async e => {
  if (e.submitter?.value !== 'default') return;
  const f = e.target, body = {odds_key: f.odds_key.value, football_key: f.football_key.value, regions: f.regions.value,
    odds_ttl: +f.odds_ttl.value || 120, stats_ttl: +f.stats_ttl.value || 12,
    odds_reserve: +f.odds_reserve.value || 0, football_reserve: +f.football_reserve.value || 0};
  try {
    S.status = await api('/api/settings', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    renderMode(); renderChips(); toast('Ayarlar kaydedildi');
    S.loaded.clear(); S.order = []; S.tableKey = null; await loadLeagues(true); renderAll();
  } catch (err) { toast(err.message); }
});

$('#dailyRecord').checked = store.get('dailyRecord', true);
$('#dailyStrict').checked = store.get('dailyStrict', true);
$('#srcSel').value = S.src;
$('#autoMin').value = store.get('autoMin', 0); $('#notifyEdge').value = store.get('notifyEdge', 5);
$('#autoMin').addEventListener('change', setupAuto); $('#notifyEdge').addEventListener('change', setupAuto);
$('#histDays').addEventListener('change', () => loadHistory(false));
curveObs.observe($('#histOut')); btObs.observe($('#btOut'));
renderNotifyState(); setupAuto();
switchTab(store.get('tab', 'matches'));
loadCoupons();
loadTune();
loadStatus().then(() => { refreshQuota(false); setInterval(() => refreshQuota(false), 10 * 60000); }).then(() => loadLeagues()).then(() => { if (store.get('tab') === 'daily') runDaily(false); });
}
