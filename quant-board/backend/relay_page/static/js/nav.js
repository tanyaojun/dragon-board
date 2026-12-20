function setView(key){
  const [main, sub] = key.split('/');
  const prevMain = STATE.view, prevRelayView = STATE.relayView;
  STATE.view = main;
  STATE.relayView = main === 'relay' ? (sub || 'phase') : '';
  for (const sec of document.querySelectorAll('#content > section'))
    sec.style.display = (sec.id === 'tab-' + main) ? '' : 'none';
  for (const el of document.querySelectorAll('#tab-relay .rv'))
    el.classList.toggle('on', el.id === 'rv-' + STATE.relayView);
  for (const el of document.querySelectorAll('#sbNav .sb-item')) el.classList.toggle('on', el.dataset.view === key);
  const c = VIEW_CRUMB[main] || [main];
  const tail = (main === 'relay') ? (c[1][STATE.relayView] || '') : '';
  $('crumb').innerHTML = `<span>JEV 叙事工作台</span><span class="sep">›</span><b>${esc(c[0])}</b>`
    + (tail ? `<span class="sep">›</span><span>${esc(tail)}</span>` : '');
  const tb = $('tabbar');
  if (main !== 'relay'){ tb.innerHTML = ''; }
  else {
    tb.innerHTML = RELAY_VIEWS.map(([k, label]) => `<div class="tab${STATE.relayView === k ? ' on' : ''}"
        onclick="setView('relay/${k}')">${esc(label)}</div>`).join('');
  }
  window.scrollTo({top: 0});
  renderCharts();
  if (main === 'relay' && (prevMain !== 'relay' || prevRelayView !== STATE.relayView)) renderRelayTab();
  if (main === 'overview') { ovIndexLoad(); ovLbLoad(); }
  const kpiEl = $('kplMarketKpi');
  const kplGroup = ['kpl', 'kpllive', DABAN_PAGE, 'kpltrial', 'kplpb', 'kplfk'];
  if (kpiEl) kpiEl.style.display = kplGroup.includes(main) ? '' : 'none';
  if (main !== 'lianban') lbLeave();
  if (kplGroup.includes(main)){ kplViewEnter(); kplRenderMarketKpi(); kplFetchIndex(); }
  else if (main === 'lianban'){ lbEnter(); scEnter(); wlEnter(); }
  else kplViewLeave();
  // 池页刷新（zt_counts 家数源）只随板块行情页进出：显示通道旗，进开离关；
  // 采集侧 TTL 90s + 心跳自愈（下行），窗内仅作 pid8 链通道之上的显示附加，
  // 不参与链竞争（滞留也不会压过竞价链）
  if (main === 'kpl' && prevMain !== 'kpl') jpost(KPL_API + '/pool-view', {on: true}).catch(() => {});
  if (prevMain === 'kpl' && main !== 'kpl') jpost(KPL_API + '/pool-view', {on: false}).catch(() => {});
  if (main === DABAN_PAGE) kplDabanEnter(KPL.dabanView || DABAN_DEFAULT_MODE);
  if (main === DABAN_PAGE) kplFitHeight('#tab-kplstock .kpl-layout');
  if (main === 'kpllhb') kplLhbEnter(); else kplLhbLeave();
  if (main === 'kplreg') kplRegEnter();
  if (main === 'kpltrial') atEnter(); else atLeave();
  if (main === 'kplpb') pbEnter(); else pbLeave();
  if (main === 'kplfk') fkEnter(); else fkLeave();
  if (main !== 'lianban' && SC.pollTimer){ clearInterval(SC.pollTimer); SC.pollTimer = null; }
  if (main !== 'lianban' && WL.pollTimer){ clearInterval(WL.pollTimer); WL.pollTimer = null; }
  if (main === 'kpllive') kplLiveEnter(); else kplLiveLeave();
}

// 池页心跳：板块行情页驻留期每 20s 续期（采集侧 TTL 90s；页关/崩溃停跳即过期自愈）；
// 显示旗只决定显示通道，窗内不挤压 pid8 链通道
if (!window.__poolViewHb){
  window.__poolViewHb = setInterval(() => {
    if (STATE.view === 'kpl') jpost(KPL_API + '/pool-view', {on: true}).catch(() => {});
  }, 20000);
}
// 顶部日期变更/全局刷新 → 当前 KPL 页按顶部日期重载（force=true 时穿透在途防重）
function kplGlobalDateRefresh(force){
  const fn = {
    kpl: kplDateChange,
    [DABAN_PAGE]: () => kplDabanDateChange(KPL.dabanView),
    kpltrial: () => atDateChange(force),
    kplpb: pbDateChange,
    kplfk: () => fkDateChange(force),
    kpllhb: kplLhbDateChange,
    kplreg: () => kplRegLoad(!!force),
  }[STATE.view];
  if (fn) fn();
}
async function kplFetchPlateTree(){
  if (KPL.plateTree && Date.now() - KPL.plateTreeAt < 300000) return;
  KPL.plateTreeAt = Date.now();
  try {
    const r = await jget(KPL_API + '/plate-tree');
    if (r.ok && r.tree && r.tree.plates){ KPL.plateTree = r.tree.plates; kplRenderSectors(); }
  } catch (e){ /* 树读口不可用：平铺渲染，不阻断 */ }
}

function renderRelayAnalysis(){
  // 相位分线吃局部区间窗口；分带观察各面板吃全量分带日（区间不再全局）
  renderPhasePanel(bandAgg(phaseBandDays()));
  const agg = bandAgg();
  renderPhaseMatrix(agg);
  renderMoneyPanel(agg);
  renderZoneHits(agg);
  renderDiagPanel(agg);
}

// 横向条形图：条长=窗口内天数占比，带次日溢价A均值；纯 SVG 离线可用
function barChart(groups, color, opts){
  const o = opts || {}, W = 620, rowH = 26, PL = 96, PR = 92, PT = 6;
  const rows = groups.filter(g => g.n > 0);
  if (!rows.length) return '<div class="empty">窗口内无数据</div>';
  const H = PT + rows.length * rowH + 8;
  const maxN = Math.max(...rows.map(g => g.n)) || 1;
  const bw = W - PL - PR;
  let out = '';
  rows.forEach((g, i) => {
    const y = PT + i * rowH;
    const w = Math.max(2, g.n / maxN * bw);
    const pa = g.premA;
    out += `<rect x="${PL}" y="${y + 4}" width="${w}" height="${rowH - 10}" rx="3" fill="${color(g.key)}" opacity=".9"><title>${esc(`${g.label}：${g.n} 日${pa == null ? '' : ' · 次日溢价A ' + fx1(pa, '%')}${g.hint ? ' · ' + g.hint : ''}`)}</title></rect>`
      + `<text x="${PL - 8}" y="${y + rowH / 2 + 3}" text-anchor="end" font-size="11" fill="#475569">${esc(g.label)}</text>`
      + `<text x="${PL + w + 6}" y="${y + rowH / 2 + 3}" font-size="11" font-weight="600" fill="var(--muted)">${g.n} 日</text>`
      + (pa == null ? '' : `<text x="${W - PR + 34}" y="${y + rowH / 2 + 3}" font-size="11" font-weight="600" fill="${pa > 0 ? 'var(--green)' : 'var(--red)'}">${fx1(pa, '%')}</text>`);
  });
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${out}</svg>`;
}

function renderPhasePanel(agg){
  agg = agg || bandAgg(phaseBandDays());   // 相位分线默认行源=局部区间窗口
  const rows = agg.rows, rowsM = agg.have;
  const el = $('phaseSegs'); if (!el) return;
  if (!rows.length){
    el.innerHTML = '<div class="empty">当前统计窗口内无分带读数（放宽窗口或点「全部」）</div>';
    $('phaseStats').innerHTML = bandDiagMissing(); $('phaseSegHint').textContent = ''; return;
  }
  const segs = phaseSegments(rows.map(o => ({d: o.d, idx: o.idx, phase: o.phase})));
  $('phaseSegHint').textContent = `${rows[0].d} ~ ${rows[rows.length - 1].d} · ${rows.length} 判定日 · ${segs.length} 段 · 可实测 ${rowsM.length} 日`;
  const phGroups = agg.bandsPhase.map(o => ({ key: o.name, label: PHASE_CN[o.name] || o.name, n: o.n, premA: o.premA }));
  const moGroups = agg.bandsMoney.map(o => ({ key: o.name, label: MONEY_CN[o.name] || o.name, n: o.n, premA: o.premA }));
  el.innerHTML = `<div class="dist-wrap">
      <div class="dist-card"><div class="t">相位分布（窗口内天数 · 次日溢价A）</div>${barChart(phGroups, k => PHASE_COLOR[k] || '#94a3b8')}</div>
      <div class="dist-card"><div class="t">钱效分布（窗口内天数 · 次日溢价A）</div>${barChart(moGroups, k => MONEY_COLOR[k] || '#94a3b8')}</div>
    </div>`;
  const st = {}; for (const o of rowsM){ const k = o.phase || '?'; (st[k] = st[k] || []).push(o); }
  const body = Object.entries(st).map(([k, g]) => {
    const d = g.map(x => x.didx).filter(v => v != null);
    const pa = g.map(x => x.premA).filter(v => v != null);
    const bf = g.map(x => x.bigface).filter(v => v != null);
    const dm = median(d);
    return `<tr><td><span class="badge" style="background:${PHASE_COLOR[k] || '#94a3b8'}1a;color:${PHASE_COLOR[k] || '#64748b'}">${esc(PHASE_CN[k] || k)}</span></td>
      <td class="num">${g.length}</td>
      <td class="num" style="color:${dm == null ? 'var(--muted2)' : dm > 0 ? 'var(--green)' : 'var(--red)'}">${fx1(dm)}</td>
      <td class="num" style="color:${pa.length && meanOf(pa) > 0 ? 'var(--green)' : 'var(--red)'}">${fx1(meanOf(pa), '%')}</td>
      <td class="num" style="color:${meanOf(bf) >= 20 ? 'var(--red)' : 'var(--muted)'}">${fp(meanOf(bf), 1)}</td></tr>`;
  }).join('');
  $('phaseStats').innerHTML = `<div class="tbl-h">相位统计（当日相位 → 次日变化）· n=${rowsM.length} 可实测日</div>
    <table class="mini"><tr><th>相位</th><th>n</th><th>次日指数Δ中位</th><th>次日溢价A均值</th><th>次日大面%</th></tr>${body}</table>`;
}

function renderPhaseMatrix(agg){
  const el = $('phaseMatrix'); if (!el) return;
  agg = agg || bandAgg();
  const rows = agg.have;
  if (!rows.length){ el.innerHTML = '<div class="empty">当前统计区间内无分带读数</div>'; return; }
  const phases = Object.keys(PHASE_CN).filter(p => rows.some(o => (o.phase || '?') === p) || ['relay_heat', 'divergence', 'collapse'].includes(p));
  const cell = {};                                     // phase→band→{pa:[],bf:[],n:0}
  for (const o of rows){
    const b = bandKeyOf(o.idx); if (!b) continue;
    const k = o.phase || '?';
    cell[k] = cell[k] || {}; const c = cell[k][b] = cell[k][b] || {pa: [], bf: [], n: 0};
    c.n++; if (o.premA != null) c.pa.push(o.premA); if (o.bigface != null) c.bf.push(o.bigface);
  }
  const head = `<tr><th class="rowh"></th>${BAND_ORDER.map(b => `<th style="color:${BAND_COLOR[b]}">${b}</th>`).join('')}</tr>`;
  const body = phases.map(p => {
    const tds = BAND_ORDER.map(b => {
      const c = (cell[p] || {})[b];
      if (!c || !c.n) return '<td class="empty">·</td>';
      const pa = meanOf(c.pa), bf = meanOf(c.bf);
      const bg = pa == null ? '#f8fafc' : pa > 0.5 ? '#dcfce7' : pa < -0.5 ? '#fee2e2' : '#f8fafc';
      return `<td style="background:${bg}" title="${esc(PHASE_CN[p] || p)} × ${b}：样本${c.n} 次日溢价${fx1(pa, '%')} 大面率${f0(bf, '%')}">
        <div class="n">${c.n}</div><div class="s" style="color:${pa == null ? 'var(--muted2)' : pa > 0 ? 'var(--green)' : 'var(--red)'}">${fx1(pa, '%')}</div>
        <div class="s" style="color:${bf >= 20 ? 'var(--red)' : 'var(--muted2)'}">${fp(bf, 1)}</div></td>`;
    }).join('');
    const n = Object.values(cell[p] || {}).reduce((acc, c) => acc + c.n, 0);
    return `<tr><th class="rowh"><span class="badge" style="background:${PHASE_COLOR[p] || '#94a3b8'}1a;color:${PHASE_COLOR[p] || '#64748b'}">${esc(PHASE_CN[p] || p)}</span> <span style="color:var(--muted2)">${n}</span></th>${tds}</tr>`;
  }).join('');
  el.innerHTML = `<table class="mx">${head}${body}</table>`;
}

function moneyStatsTable(rowsAll){
  const rows = measurable(rowsAll);
  const body = MONEY_ORDER.map(k => {
    const g = rows.filter(o => (o.money || '?') === k);
    if (!g.length) return '';
    const d = g.map(x => x.didx).filter(v => v != null);
    const pa = g.map(x => x.premA).filter(v => v != null);
    const bf = g.map(x => x.bigface).filter(v => v != null);
    const dm = median(d);
    return `<tr><td><span class="badge" style="background:${MONEY_COLOR[k]}1a;color:${MONEY_COLOR[k]}">${esc(MONEY_CN[k] || k)}</span></td>
      <td class="num">${g.length}</td>
      <td class="num" style="color:${dm == null ? 'var(--muted2)' : dm > 0 ? 'var(--green)' : 'var(--red)'}">${fx1(dm)}</td>
      <td class="num" style="color:${meanOf(pa) > 0 ? 'var(--green)' : 'var(--red)'}">${fx1(meanOf(pa), '%')}</td>
      <td class="num" style="color:${meanOf(bf) >= 20 ? 'var(--red)' : 'var(--muted)'}">${fp(meanOf(bf), 1)}</td></tr>`;
  }).join('');
  return `<table class="mini"><tr><th>钱效档位</th><th>n</th><th>次日指数Δ中位</th><th>次日溢价A均值</th><th>次日大面%</th></tr>${body || '<tr><td colspan="5" class="empty">无数据</td></tr>'}</table>`;
}

function renderMoneyPanel(agg){
  agg = agg || bandAgg();
  const rows = agg.rows;
  const el = $('moneyRibbon'); if (!el) return;
  if (!rows.length){ el.innerHTML = bandDiagMissing() || '<div class="empty">当前统计窗口内无分带读数</div>';
    $('moneyStats').innerHTML = ''; $('moneyDiag').innerHTML = ''; $('moneyHint').textContent = ''; return; }
  $('moneyHint').textContent = `${rows[0].d} ~ ${rows[rows.length - 1].d} · ${rows.length} 日（悬停看当日档位与次日实测）`;
  const cells = rows.map(o => {
    const c = MONEY_COLOR[o.money] || '#e2e8f0';
    return `<i style="background:${c}" title="${esc(`${o.d} ${MONEY_CN[o.money] || o.money || '?'}｜指数 ${o.idx ?? '-'}｜相位 ${PHASE_CN[o.phase] || o.phase || '?'}｜次日溢价 ${fx1(o.premA, '%')}｜次日大面率 ${f0(o.bigface, '%')}`)}"></i>`;
  }).join('');
  const moGroups = agg.bandsMoney.map(o => ({ key: o.name, label: MONEY_CN[o.name] || o.name, n: o.n, premA: o.premA }));
  el.innerHTML = `<div class="dist-card" style="margin-bottom:12px"><div class="t">钱效档位分布（窗口内天数 · 次日溢价A均值）</div>${barChart(moGroups, k => MONEY_COLOR[k] || '#94a3b8')}</div>
    <div class="ribbon-cap"><span>${rows[0].d.slice(5)} · 钱效逐日</span><span>${rows[rows.length - 1].d.slice(5)}</span></div>
    <div class="ribbon">${cells}</div>
    <div class="legend" style="margin-top:6px">${MONEY_ORDER.map(k => `<span><i style="background:${MONEY_COLOR[k]}"></i>${MONEY_CN[k]}</span>`).join('')}</div>`;
  $('moneyStats').innerHTML = moneyStatsTable(rows);
  const diag = agg.bandsMoney;
  $('moneyDiag').innerHTML = diag.length
    ? `<table class="mini"><tr><th>钱效档位</th><th>n</th><th>晋级率</th><th>溢价A</th><th>溢价B</th><th>大面%</th><th>A&lt;0天</th></tr>`
      + diag.map(r => `<tr><td><span class="badge" style="background:${MONEY_COLOR[r.name] || '#94a3b8'}1a;color:${MONEY_COLOR[r.name] || '#64748b'}">${esc(MONEY_CN[r.name] || r.name)}</span></td>
        <td class="num">${r.n}</td><td class="num">${fp(r.promo, 0)}</td>
        <td class="num" style="color:${r.premA > 0 ? 'var(--green)' : 'var(--red)'}">${fx1(r.premA, '%')}</td>
        <td class="num" style="color:${r.premB > 0 ? 'var(--green)' : 'var(--red)'}">${fx1(r.premB, '%')}</td>
        <td class="num" style="color:${r.bigface >= 20 ? 'var(--red)' : 'var(--muted)'}">${fp(r.bigface, 1)}</td>
        <td class="num" style="color:var(--muted)">${r.negA}/${r.n}</td></tr>`).join('') + '</table>'
    : (bandDiagMissing() || '<div class="empty">无实测表</div>');
}

function renderZoneHits(agg){
  agg = agg || bandAgg();
  const el = $('hitChips'); if (!el) return;
  const rows = agg.rows;
  if (!rows.length){ el.innerHTML = ''; $('hitTable').innerHTML = bandDiagMissing() || '<div class="empty">当前统计区间内无分带读数</div>'; $('hitHint').textContent = ''; return; }
  const typed = rows.map(o => ({o, z: zoneOf({relayIndex: o.idx, dayTemperature: o.temp})}));
  const F = STATE.hitFilter || 'toxic';
  const groups = [['toxic', '毒带观察'], ['ice', '冰点观察'], ['green', '绿灯区'], ['all', '全部窗口']];
  const cnt = k => k === 'all' ? rows.length : typed.filter(x => zoneKey(x.z) === k).length;
  el.innerHTML = groups.map(([k, t2]) => `<span class="chip${F === k ? ' on' : ''}" onclick="setHitFilter('${k}')">${t2} ${cnt(k)}</span>`).join('')
    + `<span class="chip plain">当前窗口 ${rows.length} 日</span>`;
  const shown = (F === 'all' ? typed : typed.filter(x => zoneKey(x.z) === F)).slice().reverse();
  const tr = shown.map(({o, z}) => `<tr><td class="num">${o.d}</td>
      <td class="num" style="color:${z.color};font-weight:700">${o.idx ?? '-'}</td>
      <td class="num">${o.temp != null ? o.temp.toFixed(1) : '--'}</td>
      <td><span class="badge" style="background:${PHASE_COLOR[o.phase] || '#94a3b8'}1a;color:${PHASE_COLOR[o.phase] || '#64748b'}">${esc(PHASE_CN[o.phase] || o.phase || '?')}</span></td>
      <td>${o.money ? badge(MONEY_CN[o.money] || o.money, o.money === 'strong' ? 'b-green' : o.money === 'losing' ? 'b-red' : 'b-gray') : '-'}</td>
      <td>${zoneBadge({relayIndex: o.idx, dayTemperature: o.temp})}</td>
      <td class="num" style="color:${o.didx == null ? 'var(--muted2)' : o.didx > 0 ? 'var(--green)' : 'var(--red)'}">${fx1(o.didx)}</td>
      <td class="num" style="color:${o.premA == null ? 'var(--muted2)' : o.premA > 0 ? 'var(--green)' : 'var(--red)'}">${fx1(o.premA, '%')}</td>
      <td class="num" style="color:${o.bigface >= 20 ? 'var(--red)' : 'var(--muted)'}">${fp(o.bigface, 1)}</td>
      <td class="num">${fp(o.promo, 0)}</td>
      <td class="num" style="color:var(--muted2)">${o.cov == null ? '--' : o.cov + '/' + o.n_pool}</td>
      <td><button style="padding:2px 8px;font-size:11px" onclick="jumpDate('${js(o.d)}')">看该日</button></td></tr>`).join('');
  $('hitTable').innerHTML = `<table class="mini"><tr><th>日期</th><th>指数</th><th>温度</th><th>相位</th><th>钱效</th><th>分区</th>
    <th>次日指数Δ</th><th>次日溢价A</th><th>次日大面%</th><th>次日晋级率</th><th>覆盖</th><th></th></tr>`
    + (tr || '<tr><td colspan="12" class="empty">该分区在统计窗口内无命中日</td></tr>');
  const b = bandDoc();
  $('hitHint').textContent = `${rows.length} 日：毒带 ${cnt('toxic')} · 冰点 ${cnt('ice')} · 绿灯 ${cnt('green')}`;
}

// 分区键反查以对象同一性找 KEY（ZONE_DEF）
const ZONE_KEY_OF = new Map(Object.values(ZONE_DEF).map(z => [z, Object.keys(ZONE_DEF).find(k => ZONE_DEF[k] === z)]));
function zoneKey(z){
  if (ZONE_KEY_OF.has(z)) return ZONE_KEY_OF.get(z);
  // 非 ZONE_DEF 引用（序列化副本）按 label 回推
  const l = z && z.label;
  return Object.keys(ZONE_DEF).find(k => ZONE_DEF[k].label === l) || 'other';
}
function setHitFilter(k){ STATE.hitFilter = k; renderZoneHits(); }
function jumpDate(d){ $('date').value = d; STATE.relayFocus = null; loadAll(); }
// 顶栏日期=档期分页器：上一日/下一日在存档交易日序列上翻页（页面=单日档）；
// 下一日可进今日（仅当今日为交易日：节假日/周末无实时页，由定位链回上一交易日），
// 「今日」按钮直达今日实时页
function shiftDate(dir){
  const cur = $('date').value || ymdLocal(new Date());
  const dates = (STATE.series || []).map(s => s.tradingDate).filter(Boolean).sort();
  if (!dates.length) return;
  const today = ymdLocal(new Date());
  const pool = (dir > 0 && isTradingDay(today) && today > dates[dates.length - 1])
    ? dates.concat(today) : dates;
  const cand = pool.filter(d => dir < 0 ? d < cur : d > cur);
  const next = cand.length ? (dir < 0 ? cand[cand.length - 1] : cand[0]) : null;
  if (!next || next === cur) return;
  $('date').value = next;
  $('date').dispatchEvent(new Event('change'));
}
// 回到今日实时页：盘中实时槽位语义（当日无档的读口各自标注生效日，不整页定位）
function gotoToday(){
  $('date').value = ymdLocal(new Date());
  $('date').dispatchEvent(new Event('change'));
}
// 上交所交易日历（通达信官方节假日接口，/api/hotlist-jev/trading-calendar）：
// 休市日集合 + 覆盖窗口外由周末判定降级；源不可用不阻断首屏
let _cal = null;
let _calFailUntil = 0;
function calFetch(){
  return jget('/api/hotlist-jev/trading-calendar').then(r => {
    if (r && r.ok !== false && Array.isArray(r.holidays))
      _cal = { holidays: new Set(r.holidays), fetchedAt: r.fetchedAt };
    else _calFailUntil = Date.now() + 600e3;   // degraded 档同样退避，不逐轮询重打读口
  }).catch(() => { _calFailUntil = Date.now() + 600e3; });
}
// 日历保鲜：成功结果当日复用，失败退避 10 分钟（与后端频控预算同档）
function calEnsure(){
  if (_cal && Date.now() - new Date(_cal.fetchedAt).getTime() < 24 * 3600e3) return Promise.resolve();
  if (Date.now() < _calFailUntil) return Promise.resolve();
  return calFetch();
}
// 交易日判定：周末恒休市；节假日吃日历（日历未到/降级时仅周末判定）
function isTradingDay(d){
  const wd = new Date(d + 'T00:00:00').getDay();
  if (wd === 0 || wd === 6) return false;
  return !_cal || !_cal.holidays.has(d);
}
// 档期定位（snap）：页面只显示日期框所指档期的数据，框值必须=真实存档日或今日实时页。
// 主时间轴=情绪档(/series)+接力档(relay-index)：requested 无档 → 框值定位到生效日并显式
// 提示，重载后读口精确命中即稳态（含未来交易日/日历窗口外节假日/历史缺档）；
// 今日实时页例外不定位（当日档随时可能落库），今日为非交易日（节假日/周末，吃日历）
// 则定位上一交易日。次级源（打标/复盘）缺口不在此定位，只在其页面内按 dateFallback
// 标注生效日（缺位可见，不整页连坐）。返回是否已定位重载。
function applyDateSnap(requested, series, slots){
  const hint = $('dateHint');
  const today = ymdLocal(new Date());
  const fb = (slots && slots.dateFallback) || (series && series.dateFallback) || null;
  const snap = (fb && fb.served && fb.served !== requested
    && !(requested === today && isTradingDay(today))) ? fb.served : null;
  if (snap){
    $('date').value = snap;
    _snapHintServed = snap;
    if (hint) hint.textContent = requested + ' 无档 · 已定位 ' + snap;
    $('date').dispatchEvent(new Event('change'));
    return true;
  }
  // 定位重载回合（requested=生效日）保留提示；翻到其它档期后清除
  if (_snapHintServed && _snapHintServed !== requested) _snapHintServed = null;
  if (hint && !_snapHintServed) hint.textContent = '';
  return false;
}
let _snapHintServed = null;

function renderDiagPanel(agg){
  const b = bandDoc(); const el = $('diagBands'); if (!el) return;
  agg = agg || bandAgg();
  if (!b){ el.innerHTML = bandDiagMissing(); $('diagZones').innerHTML = ''; $('diagCorr').innerHTML = '';
    renderBandRefreshWarn(); return; }
  const w = b.window || {};
  const rows = agg.rows;
  const bars = b.bars || {};
  renderBandRefreshWarn();
  const bandRows = agg.bands.filter(r => BAND_ORDER.includes(r.name));
  if (!bandRows.length){
    el.innerHTML = bandDiagMissing() || '<div class="empty">当前统计窗口内无分带读数</div>';
    $('diagZones').innerHTML = ''; $('diagCorr').innerHTML = ''; return;
  }
  el.innerHTML = `<table class="mini"><tr><th>指数带</th><th>n</th><th>晋级率</th><th>高位晋级</th><th>溢价A</th><th>溢价B</th><th>大面%</th><th>A&lt;0天</th></tr>`
    + bandRows.map(r => `<tr style="background:${BAND_COLOR[r.name]}0d">
        <td><span class="badge" style="background:${BAND_COLOR[r.name]}1a;color:${BAND_COLOR[r.name]}">${esc(r.name)}</span></td>
        <td class="num">${r.n}</td><td class="num">${fp(r.promo, 0)}</td><td class="num">${fp(r.hiPromo, 0)}</td>
        <td class="num" style="color:${r.premA > 0 ? 'var(--green)' : 'var(--red)'}">${fx1(r.premA, '%')}</td>
        <td class="num" style="color:${r.premB > 0 ? 'var(--green)' : 'var(--red)'}">${fx1(r.premB, '%')}</td>
        <td class="num" style="color:${r.bigface >= 20 ? 'var(--red)' : 'var(--muted)'}">${fx1(r.bigface, '%')}</td>
        <td class="num" style="color:var(--muted)">${r.negA}/${r.n}</td></tr>`).join('') + '</table>'
    + `<div style="margin-top:10px"><div class="tbl-h">指数带分布（区间内天数 · 次日溢价A均值）</div>${barChart(bandRows.map(r => ({ key: r.name, label: r.name, n: r.n, premA: r.premA })), k => BAND_COLOR[k] || '#94a3b8')}</div>`;
  const zones = agg.zones;
  const rangeHint = `<div style="font-size:11px;color:var(--muted2);margin-bottom:6px">`
    + `区间内重算：${agg.have.length} 可实测日（本表 n 合计可据此核对）；`
    + `离线产物为全窗口 ${w.evaluated != null ? w.evaluated : '?'} 日读数，两者 n 不可直接比较</div>`;
  $('diagZones').innerHTML = rangeHint
    + `<div class="tbl-h">赔率分区（5 区，非判定分区；回避=温度叠加切分，非互斥分区）</div>`
    + `<table class="mini"><tr><th>区</th><th>n</th><th>均值</th><th>正/负</th><th>赢日均</th><th>输日均</th><th>大面%</th></tr>`
    + zones.map(z => {
      const col = /绿灯/.test(z.zone) ? 'var(--green)' : /红灯|回避/.test(z.zone) ? 'var(--red)' : 'var(--muted)';
      return `<tr><td style="color:${col};font-weight:600">${esc(z.zone)}</td><td class="num">${z.n}</td>
        <td class="num" style="color:${z.mean > 0 ? 'var(--green)' : z.mean < 0 ? 'var(--red)' : 'var(--muted)'}">${z.mean == null ? '--' : fx1(z.mean, '%')}</td>
        <td class="num">${z.pos}/${z.neg}</td>
        <td class="num" style="color:var(--green)">${fx1(z.winAvg, '%')}</td>
        <td class="num" style="color:var(--red)">${fx1(z.loseAvg, '%')}</td>
        <td class="num" style="color:${z.bigface >= 20 ? 'var(--red)' : 'var(--muted)'}">${fx1(z.bigface, '%')}</td></tr>`;
    }).join('') + '</table>';
  const c = agg.corr;
  const CORR_LABEL = { idx_premA: 'corr(relayIndex, 溢价A)', idx_premB: 'corr(relayIndex, 溢价B)',
    idx_promo: 'corr(relayIndex, 晋级率)', didx_premA: 'corr(Δidx, 溢价A)', temp_premA: 'corr(EOD温度, 溢价A)' };
  $('diagCorr').innerHTML = `<div class="tbl-h">切分力（relay 指数对隔日接力的相关性 · 窗口内重算）</div>
    <div class="flex" style="gap:10px">${Object.keys(CORR_LABEL).map(k => {
      const v = c[k]; if (!v || v.pearson == null || v.n < 3) return `<span class="chip plain">${esc(CORR_LABEL[k])} 样本不足（n=${v ? v.n : 0}）</span>`;
      const warn = Math.abs(v.pearson) < 0.1;
      return `<span class="chip plain" title="样本 ${v.n}">${esc(CORR_LABEL[k])} <b style="color:${warn ? 'var(--muted2)' : v.pearson > 0 ? 'var(--green)' : 'var(--red)'}">${v.pearson.toFixed(3)}</b> ／ ρ ${v.spearman == null ? '--' : v.spearman.toFixed(3)}</span>`;
    }).join('')}</div>`;
}

function drawRelayChart(id, pts, temps){
  const W = 1460, H = 292, PL = 46, PR = 16, PT = 16, PB = 108;
  const plotH = H - PT - PB, n = pts.length;
  const x = i => n === 1 ? PL + (W - PL - PR) / 2 : PL + i * (W - PL - PR) / (n - 1);
  const y = v => PT + (1 - v / 100) * plotH;
  let bg = '', grid = '', lb = '';
  for (const [lo, hi, fill, txt] of [[0, 25, '#fef2f2', '冰点 <25'], [25, 40, '#f8fafc', ''],
    [40, 60, '#fffbeb', '40-60 观察带（毒带观察=∧温度≥56）'], [60, 100, '#f0fdf4', '绿灯 ≥60']]){
    bg += `<rect x="${PL}" y="${y(hi)}" width="${W - PL - PR}" height="${Math.max(0, y(lo) - y(hi))}" fill="${fill}"/>`;
    if (txt) bg += `<text x="${PL + 6}" y="${y(hi) + 12}" font-size="10" fill="#94a3b8" stroke="#fff" stroke-width="3" paint-order="stroke">${esc(txt)}</text>`;
  }
  for (let g = 0; g <= 4; g++){ const v = g * 25;
    grid += `<line x1="${PL}" y1="${y(v)}" x2="${W - PR}" y2="${y(v)}" stroke="#e2e8f0"/>`;
    lb += `<text x="${PL - 8}" y="${y(v) + 4}" text-anchor="end" font-size="10" fill="#94a3b8">${v}</text>`; }
  const step = Math.max(1, Math.ceil(n / 12));
  let pathR = '', pathT = '', dots = '', marks = '';
  pts.forEach((r, i) => {
    if (i % step === 0 || i === n - 1)
      lb += `<text x="${x(i)}" y="${y(0) + 15}" text-anchor="middle" font-size="10" fill="#94a3b8">${esc((r.tradingDate || '').slice(5))}</text>`;
    const z = zoneOf(r);
    pathR += `${i ? 'L' : 'M'}${x(i)},${y(r.relayIndex)}`;
    const t = temps[r.tradingDate];
    if (t != null) pathT += `${pathT ? 'L' : 'M'}${x(i)},${y(t)}`;   // 首点缺温度勿以 L 开头（SVG 报错）
    const tip = `${r.tradingDate} 指数${r.relayIndex} ${PHASE_CN[r.relayPhase] || ''}｜${z.label}`
      + `${r.dayTemperature != null ? '｜温度 ' + r.dayTemperature.toFixed(1) : ''}｜钱效 ${MONEY_CN[r.moneyEffect] || '-'}`;
    dots += `<circle cx="${x(i)}" cy="${y(r.relayIndex)}" r="3.4" fill="${PHASE_COLOR[r.relayPhase] || '#94a3b8'}" stroke="#fff" stroke-width="1"><title>${esc(tip)}</title></circle>`;
    const zk = zoneKey(z);
    if (zk === 'toxic')
      marks += `<polygon points="${x(i)},${y(r.relayIndex) - 9} ${x(i) - 5},${y(r.relayIndex) - 19} ${x(i) + 5},${y(r.relayIndex) - 19}" fill="#d97706"><title>${esc('毒带观察（退潮期）：' + tip)}</title></polygon>`;
    if (zk === 'ice')
      marks += `<circle cx="${x(i)}" cy="${y(r.relayIndex)}" r="7" fill="none" stroke="#dc2626" stroke-width="1.2" stroke-dasharray="2 2"><title>${esc('冰点观察：' + tip)}</title></circle>`;
    if (zk === 'green')
      marks += `<circle cx="${x(i)}" cy="${y(r.relayIndex)}" r="6" fill="none" stroke="#16a34a" stroke-width="1.2"><title>${esc('绿灯区：' + tip)}</title></circle>`;
  });
  const rY = y(0) + 26, rH = 20, cellsR = [];
  for (const g of phaseSegments(pts.map(r => ({d: r.tradingDate, idx: r.relayIndex, phase: r.relayPhase})))){
    const i0 = pts.findIndex(r => r.tradingDate === g.start), i1 = pts.findIndex(r => r.tradingDate === g.end);
    if (i0 < 0 || i1 < 0) continue;
    const x0 = x(i0) - 3, x1 = x(i1) + 3, w = Math.max(3, x1 - x0);
    const c = PHASE_COLOR[g.phase] || '#94a3b8';
    cellsR.push(`<rect x="${x0}" y="${rY}" width="${w}" height="${rH}" rx="3" fill="${c}" opacity="0.92"><title>${esc(`${PHASE_CN[g.phase] || g.phase} ${g.start}~${g.end}（${g.n} 日）`)}</title></rect>`);
    if (w >= 46) cellsR.push(`<text x="${x0 + w / 2}" y="${rY + 14}" text-anchor="middle" font-size="10" fill="#fff">${esc((PHASE_CN[g.phase] || g.phase).slice(0, 4))}${g.n > 1 ? ' ' + g.n + 'd' : ''}</text>`);
  }
  const mY = rY + rH + 4, mH = 14;
  const cellsM = pts.map((r, i) => {
    const w = Math.max(2, (W - PL - PR) / Math.max(1, n - 1) + 1);
    return `<rect x="${x(i) - w / 2}" y="${mY}" width="${w}" height="${mH}" fill="${MONEY_COLOR[r.moneyEffect] || '#e2e8f0'}"><title>${esc(`${r.tradingDate} 钱效 ${MONEY_CN[r.moneyEffect] || '-'}`)}</title></rect>`;
  }).join('');
  const bandW = Math.max(6, (W - PL - PR) / Math.max(1, n - 1));
  const hits = pts.map((r, i) => {
    const z = zoneOf(r);
    const t = temps[r.tradingDate];
    const d = [r.tradingDate, r.relayIndex ?? '', r.dayTemperature ?? '',
      PHASE_CN[r.relayPhase] || '', MOM_CN[r.relayMomentum] || '',
      LADDER_CN[r.ladderHealth] || '', MONEY_CN[r.moneyEffect] || '',
      z.label].map(v => String(v).replace(/"/g, '&quot;')).join('|');
    const cx = x(i);
    return `<g class="ch-hit" data-i="${i}" data-x="${cx}" data-y="${y(r.relayIndex)}"`
      + ` data-ty="${t == null ? '' : y(t)}" data-d="${esc(d)}">`
      + `<rect x="${cx - bandW / 2}" y="${PT}" width="${bandW}" height="${plotH + 40}" fill="transparent"/>`
      + `<line class="ch-cursor" x1="${cx}" y1="${PT}" x2="${cx}" y2="${y(0)}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="3 3" opacity="0"/>`
      + `<circle class="ch-focus" cx="${cx}" cy="${y(r.relayIndex)}" r="5.5" fill="none" stroke="#1d4ed8" stroke-width="1.8" opacity="0"/>`
      + `</g>`;
  }).join('');
  const capY = mY + mH + 12;
  $(id).innerHTML = `<div class="ch-wrap"><svg viewBox="0 0 ${W} ${H}" data-chart="${esc(id)}" style="width:100%;height:auto">${bg}${grid}${lb}
    ${pathT ? `<path d="${pathT}" fill="none" stroke="#f59e0b" stroke-width="2" stroke-dasharray="5 4" opacity="0.85"/>` : ''}
    <path d="${pathR}" fill="none" stroke="#1d4ed8" stroke-width="2.4"/>${dots}${marks}
    ${cellsR.join('')}<text x="${PL - 40}" y="${rY + 14}" font-size="10" fill="#94a3b8">相位</text>
    ${cellsM}<text x="${PL - 40}" y="${mY + 11}" font-size="10" fill="#94a3b8">钱效</text>
    <text x="${W - PR}" y="${capY}" text-anchor="end" font-size="10" fill="#94a3b8">相位条带=连续同相位日段｜钱效条带=逐日档位｜▲=毒带观察（40-60∧温≥56）○红=冰点 <25 ○绿=绿灯 ≥60</text>
    <g class="ch-hits">${hits}</g></svg><div class="ch-tip"></div></div>`;
  wireChartTip(id);
}
function wireChartTip(id){
  const host = $(id); if (!host) return;
  const svg = host.querySelector('svg[data-chart]'), tip = host.querySelector('.ch-tip');
  if (!svg || !tip) return;
  const LBL = [['指数', 1], ['温度', 2], ['相位', 3], ['边际', 4], ['梯队', 5], ['钱效', 6], ['题材', 7], ['分区', 8], ['龙头', 9]];
  const show = g => {
    svg.querySelectorAll('.ch-cursor,.ch-focus').forEach(e => e.setAttribute('opacity', '0'));
    g.querySelectorAll('.ch-cursor,.ch-focus').forEach(e => e.setAttribute('opacity', '1'));
    const p = String(g.dataset.d).split('|');
    const rows = LBL.map(([k, i]) => p[i] === '' || p[i] === 'undefined'
      ? '' : `<div class="ch-tip-r"><span>${k}</span><b>${esc(p[i])}</b></div>`).join('');
    tip.innerHTML = `<div class="ch-tip-d">${esc(p[0])}</div>${rows}`;
    tip.style.display = 'block';
    const rect = svg.getBoundingClientRect(), vbW = svg.viewBox.baseVal.width;
    const sc = rect.width / (vbW || rect.width);
    const px = Number(g.dataset.x) * sc;
    tip.style.left = Math.max(0, Math.min(rect.width - tip.offsetWidth - 4, px + 12)) + 'px';
    tip.style.top = '4px';
  };
  const hide = () => {
    tip.style.display = 'none';
    svg.querySelectorAll('.ch-cursor,.ch-focus').forEach(e => e.setAttribute('opacity', '0'));
  };
  svg.querySelectorAll('.ch-hit').forEach(g => {
    g.addEventListener('mouseenter', () => show(g));
    g.addEventListener('mousemove', () => show(g));
  });
  svg.addEventListener('mouseleave', hide);
}

function renderCharts(){
  winMount();   // 相位分线局部区间条挂载（区间不再全局）
  const ptsR = phaseRangeSeries().filter(r => r.relayIndex != null);
  if (ptsR.length < 2){ $('relayChart2').innerHTML = '<div class="empty">当前统计窗口内序列不足（放宽窗口或点「全部」）</div>'; return; }
  const tempsR = {}; for (const r of ptsR) if (r.dayTemperature != null) tempsR[r.tradingDate] = r.dayTemperature;
  drawRelayChart('relayChart2', ptsR, tempsR);
}

// 底图=/api/market/index-minute（腾讯上证分时，20s 缓存）
// 看点气泡=直播解说流按时间钉图，只取最近 3 条
