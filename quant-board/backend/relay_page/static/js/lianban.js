const LB = { doc: null, dates: [], loading: false, error: null, selected: null, nodesRows: {}, nodesBySector: {}, nodesFb: null, seq: 0,
             pollTimer: null, quoteTimer: null, stockPage: 0,
             pulseRows: {}, pulseStored: false, pulseReason: null,
             boardSort: { key: null, dir: -1 }, stockSort: { key: null, dir: -1 } };
function lbPill(txt, cls){ const p = $('lbPill'); if (!p) return;
  p.className = 'pill' + (cls ? ' ' + cls : '');
  p.innerHTML = '<span class="dot"></span>' + esc(txt); }
function lbBanner(msg){
  if (msg && window.sbLog) sbLog('error', '[连板行情] ' + msg);
}
async function lbLoad(){
  if (LB.loading) return;
  LB.loading = true;
  const seq = ++LB.seq;
  lbPill('加载中…', '');
  const date = $('date').value || ymdLocal(new Date());   // 空=实时当日（请求日显式在场，读口回退链与回退守卫依赖它）
  try {
    const r = await jget('/api/hotlist-jev/jiuyan-action' + (date ? '?date=' + encodeURIComponent(date) : ''));
    LB.doc = r.doc || null; LB.dates = r.dates || [];
    LB.error = (r.ok === false || r.degraded) ? (r.reason || r.error || '数据暂不可用') : null;
    if (!LB.doc && !LB.error) LB.error = r.reason || '该日无韭研名单（未采集或非交易日）';
    lbPill(LB.error ? '降级' : '正常', LB.error ? 'bad' : 'ok');
    lbBanner(LB.error || '');
    LB.fallback = r.dateFallback || null;
    if (seq !== LB.seq) return;
  } catch (e) {
    if (seq === LB.seq){
      LB.error = '读口失败：' + (e && e.message ? e.message : e);
      LB.doc = null; lbPill('失败', 'bad'); lbBanner(LB.error);
    }
  }
  if (seq !== LB.seq) return;
  LB.loading = false;
  const fields = (LB.doc && LB.doc.fields) || [];
  if (!fields.some(f => f.name === LB.selected)){ LB.selected = fields.length ? fields[0].name : null; LB.stockPage = 0; }
  const total = fields.reduce((m, f) => m + ((f.stocks || []).length), 0);
  const fb = LB.fallback ? ' · 名单回落 ' + LB.fallback.requested + '→' + LB.fallback.served : '';
  $('lbMeta').textContent = LB.doc ? ((LB.doc.tradingDate || '') + ' · ' + (LB.doc.updateKind === 'final' ? '全日' : '午间')
    + ' · ' + fields.length + ' 板块 ' + total + ' 只 · ' + (LB.doc.fetchedAt || '') + fb) : '';
  lbRenderBoards(); lbRenderStocks(); lbSyncSubscription();
  try {
    const nr = await jget('/api/hotlist-jev/sector-nodes?days=5&date=' + encodeURIComponent(date));
    LB.nodesRows = {}; LB.nodesBySector = {};
    for (const row of ((nr.doc && nr.doc.rows) || [])){
      LB.nodesRows[row.board] = row;
      if (row.sectorId) LB.nodesBySector[row.sectorId] = row;
    }
    LB.nodesFb = nr.dateFallback
      || ((nr.doc && nr.doc.tradingDate && nr.doc.tradingDate !== date)
        ? {requested: date, served: nr.doc.tradingDate} : null);
  } catch (e) { if (seq === LB.seq){ LB.nodesRows = {}; LB.nodesFb = null; } }
  try {
    const pr = await jget('/api/hotlist-jev/sector-pulse' + (date ? '?date=' + encodeURIComponent(date) : ''));
    const pm = lbPulseMap(pr);
    LB.pulseRows = {}; LB.pulseStored = pm.stored; LB.pulseReason = pm.reason;
    LB.pulseBySector = {};
    for (const e of pm.rows){
      if (e.board) LB.pulseRows[e.board] = e;
      if (e.sectorId) LB.pulseBySector[e.sectorId] = e;
    }
  } catch (e) { if (seq === LB.seq){ LB.pulseRows = {}; LB.pulseStored = false; LB.pulseReason = '读口失败';
    if (window.sbLog) sbLog('warn', '[连板行情] 盘中读数读口失败：' + (e && e.message ? e.message : e)); } }
  if (seq !== LB.seq) return;
  lbRenderBoards();
  LB.codes = [];
  for (const b of fields) for (const s of (b.stocks || [])){
    const c = lbCode(s.code);
    if (c && !LB.codes.includes(c)) LB.codes.push(c);
  }
  if (LB.codes.length) kplLiveFetchStockMeta(LB.codes);
}
function lbView(){
  const q = ($('lbBoardSearch').value || '').trim().toLowerCase();
  return ((LB.doc && LB.doc.fields) || []).filter(f => !q || (f.name || '').toLowerCase().includes(q));
}
function lbPulseMap(pr){
  if (pr && pr.source === 'stored'){
    const doc = pr.doc || {};
    const fb15 = ((doc.frames || {})["15:00"] || {}).boards || {};
    // all 在前 candidates 在后（candidates 带 hint 覆盖层）
    const rows = [].concat(doc.all || [], doc.candidates || [])
      .map(e => Object.assign({}, e, fb15[e.board]
        ? { volRatioMedian: fb15[e.board].volRatioMedian, volFrame: "15:00" } : {}));
    return { rows, stored: true, reason: pr.reason || null };
  }
  return { rows: [].concat((pr && pr.all) || [], (pr && pr.candidates) || []),
           stored: false, reason: (pr && pr.reason) || null };
}
// 归一（去空白/括号/分隔符+剥一后缀）；匹配两侧同规则
function lbNormName(name){
  let s = String(name || '').replace(/[\s\u3000（）()【】\[\]、·/]+/g, '');
  for (const suf of ['板块', '概念', '题材']) {
    if (s.length > suf.length && s.endsWith(suf)) { s = s.slice(0, -suf.length); break; }
  }
  return s;
}
function lbNameKeys(name){
  // KPL plate 名匹配桥只做后缀/计数括号剥离后的精确单键（跨 API 板块关联一律按
  // sectorId，名字等值仅作无实体行回落）
  const base = lbNormName(name);
  return base ? [base] : [];
}
// KPL 实时封板家数（归一 plate 名→家数，一票多板块各计一次）
function lbZtCountOf(board){
  const idx = KPL.ztCountNorm;
  if (!idx) return null;
  for (const k of lbNameKeys(board)){
    const v = idx.get(k);
    if (v != null) return v;
  }
  return null;
}
// 排序只改显示序；null 恒末尾
// 新列首击=降序，再击切换；数组值逐位比较
const NODE_ORD = { ice: 0, collapse: 1, weakening: 2, unknown: 3, normal: 4,
                   brewing: 5, fermenting: 6, mainline: 7, wzs: 8 };   // 节点语义序：弱→强
function lbThSort(label, key, st, fn, tip){
  const arrow = st.key === key ? (st.dir === 1 ? ' ▲' : ' ▼') : '';
  return `<th class="th-sort" title="${tip || '点击排序（新列首击降序，再击切换升降）'}" onclick="${fn}('${key}')">${label}${arrow}</th>`;
}
function lbSortToggle(st, key){
  if (st.key === key) st.dir = -st.dir;
  else { st.key = key; st.dir = -1; }
}
// 昨节点＝T-1 板块情绪节点（与连板行情/竞价试盘同口径）：选中日档案在场→row.prevNode
// （T-1 定档值）；回退档（served<requested，盘中典型态）→row.node 本身即最近可得 T-1。
// prevNode 缺（板块改名/池缺）→null（不可考，不拿当日节点冒充）。
function lbPrevNodeOf(nr, fb){
  if (!nr) return null;
  const v = fb ? nr.node : nr.prevNode;
  return v == null ? null : v;
}
function lbBoardSortBy(key){ lbSortToggle(LB.boardSort, key); lbRenderBoards(); }
function lbStockSortBy(key){ lbSortToggle(LB.stockSort, key); LB.stockPage = 0; lbRenderStocks(); }
function lbCmpVals(a, b){
  const an = a == null, bn = b == null;
  if (an || bn) return an && bn ? 0 : (an ? 1 : -1);
  if (Array.isArray(a) || Array.isArray(b)){
    const A = Array.isArray(a) ? a : [a], B = Array.isArray(b) ? b : [b];
    for (let i = 0; i < Math.max(A.length, B.length); i++){
      const c = lbCmpVals(A[i], B[i]);
      if (c) return c;
    }
    return 0;
  }
  if (typeof a === 'string' || typeof b === 'string')
    return String(a).localeCompare(String(b), 'zh');
  return a < b ? -1 : a > b ? 1 : 0;
}
function lbSortedRows(list, st, valsOf){
  if (!st.key) return list;
  return list.slice().sort((x, y) => {
    const vx = valsOf(x)[st.key], vy = valsOf(y)[st.key];
    const c = lbCmpVals(vx, vy);
    if (!c) return 0;
    return (vx == null || vy == null) ? c : c * st.dir;
  });
}
function lbSelectName(name){
  const i = lbView().findIndex(f => f.name === name);
  if (i >= 0) lbSelectAt(i);
}
function lbRenderBoards(){
  // 主力净额/成交额=成员股 KPL WS quotas 聚合，未到流 '--'
  const fields = lbView();
  const srcNote = LB.pulseStored ? '收盘读数' : '通达信实时快照（约60秒）';
  const thead = '<thead><tr><th>#</th>'
    + lbThSort('板块', 'name', LB.boardSort, 'lbBoardSortBy')
    + lbThSort('家数', 'count', LB.boardSort, 'lbBoardSortBy')
    + lbThSort('昨节点', 'ynode', LB.boardSort, 'lbBoardSortBy')
    + lbThSort('今节点', 'nnode', LB.boardSort, 'lbBoardSortBy')
    + lbThSort('昨涨幅', 'aggP', LB.boardSort, 'lbBoardSortBy')
    + lbThSort('今涨幅', 'pctT', LB.boardSort, 'lbBoardSortBy')
    + lbThSort('红盘率', 'redP', LB.boardSort, 'lbBoardSortBy')
    + lbThSort('量能', 'vol', LB.boardSort, 'lbBoardSortBy')
    + lbThSort('封板 今/昨', 'zt', LB.boardSort, 'lbBoardSortBy')
    + lbThSort('主力净额', 'mainNet', LB.boardSort, 'lbBoardSortBy')
    + lbThSort('成交额', 'amount', LB.boardSort, 'lbBoardSortBy')
    + '</tr></thead>';
  const rows = fields.map((f) => {
    // 跨 API 板块关联按 sectorId（读口归一 additive）；无实体行回落名字等值
    const nr = (f.sectorId && LB.nodesBySector[f.sectorId]) || LB.nodesRows[f.name] || null;
    const pNode = lbPrevNodeOf(nr, LB.nodesFb);
    const nodeCell = !nr
      ? '<span style="color:var(--muted2)" title="当日板块池无该板块">--</span>'
      : (pNode
        ? `<span class="badge ${NODE_BADGE[pNode] || 'b-gray'}" title="${esc((NODE_TIP[pNode] || '') + (LB.nodesFb ? ' · 实际档期 ' + LB.nodesFb.served : ''))}">${esc(NODE_CN[pNode] || pNode)}</span>`
        : '<span style="color:var(--muted2)" title="昨日（T-1）节点不可考：档案无该板块昨日节点">--</span>');
    const aggP = nr && nr.aggN10 && nr.aggN10.pctMean != null ? nr.aggN10.pctMean : null;
    const aggTip = nr && nr.aggN10
      ? '近10日活跃股平均涨幅（成员' + nr.aggN10.memberN + '只 · 有行情' + nr.aggN10.quotedN
        + '只 · 翻红率' + Math.round((nr.aggN10.redRatio || 0) * 100) + '%）'
      : '当日板块节点无该板块数据';
    const pr = (f.sectorId && LB.pulseBySector && LB.pulseBySector[f.sectorId]) || LB.pulseRows[f.name] || null;
    const pp = pr && pr.pulse;
    const pctT = pp && pp.pctMean != null ? pp.pctMean : null;
    const redP = pp && pp.redRatio != null ? pp.redRatio : null;
    const vr = pr ? pr.volRatioMedian : null;
    const pulseTip = pr
      ? srcNote + ' · 成员为昨日收盘名单（非本表当日成分股）'
      : '无该板块盘中读数';
    const strongTip = pr && pr.strongQuotedN
      ? '核心票（昨日连板≥2）翻红 ' + pr.strongRedN + '/' + pr.strongQuotedN
        + '（' + Math.round((pr.strongRedRatio || 0) * 100) + '%）· 强势股集体翻红为转强信号'
      : '核心票无数据（昨日无连板≥2 成员或行情未到）';
    const redTip = '红盘率：' + pulseTip + '；' + strongTip;
    const amtPctTip = pr && pr.amountPct != null
      ? '成交额 ' + ((pp.amountSum || 0) / 1e8).toFixed(1) + ' 亿（近60日分位 P'
        + Math.round(pr.amountPct * 100) + (pr.amountPct >= 0.9 ? '·重注级' : '')
        + '；盘中对比历史全天，读数偏低属正常）'
      : '量级分位无数据（历史样本不足或成交额未到）';
    const volCell = vr == null
      ? '<span style="color:var(--muted2)" title="量比无数据（当日或昨日同时段缺失）">--</span>'
      : `<span style="color:${vr >= 1.0 ? '#dc2626' : '#16a34a'};font-weight:600"`
        + ` title="${esc(amtPctTip + '；')}量比中位 ${vr.toFixed(2)}（对比昨日同时段；≥1 放量、<1 缩量）">${vr.toFixed(2)} ${vr >= 1.0 ? '放量' : '缩量'}</span>`;
    const ztNow = KPL.ztDay ? lbZtCountOf(f.name) : null;
    const ztPrev = nr && nr.count != null ? nr.count : null;
    const ztCell = (ztNow == null && ztPrev == null)
      ? '<span style="color:var(--muted2)" title="封板家数无数据（实时与昨日均缺）">--</span>'
      : `<span style="font-weight:600;${ztNow != null && ztPrev != null
          ? (ztNow >= ztPrev ? 'color:#dc2626' : 'color:#16a34a') : ''}"`
        + ` title="当前封板家数（实时）/ 昨日封板家数；`
          + `今≥昨=收盘家数增多博弈确认（红），今<昨=家数未跟上（绿）；`
          + `一股属多板块各计一次">`
        + `${ztNow == null ? '--' : ztNow} / ${ztPrev == null ? '--' : ztPrev}</span>`;
    const isCand = !!(pr && typeof pr.hint === 'boolean');
    const nowNodeCell = !isCand
      ? '<span style="color:var(--muted2)" title="非弱转强候选（昨日节点非转弱/退潮）">--</span>'
      : pr.hint
        ? `<span class="badge b-green" title="昨日节点=${esc(NODE_CN[pr.yesterdayNode] || pr.yesterdayNode || '—')} · 实时红盘确认（涨幅>0 且红盘率≥50%）">弱转强</span>`
        : `<span class="badge b-gray" title="昨日节点=${esc(NODE_CN[pr.yesterdayNode] || pr.yesterdayNode || '—')} · 弱转强候选，尚未出现实时红盘确认">候选观察</span>`;
    let mainNet = null, amount = null, quoted = 0, total = 0;
    for (const s of (f.stocks || [])){
      total++;
      const c = lbCode(s.code);
      const it = c ? KPL.items.get(c) : null;
      const q = it && it.quotas && it.quotas.length ? it.quotas : null;
      if (!q) continue;
      quoted++;
      const mn = kq({quotas: q}, KQ.MAIN_NET), am = kq({quotas: q}, KQ.AMOUNT);
      if (mn != null) mainNet = (mainNet || 0) + mn;
      if (am != null) amount = (amount || 0) + am;
    }
    const aggTip2 = '成员股行情合计（有报价 ' + quoted + '/' + total + ' 只，其余不计入）';
    return { f, nodeCell, aggP, pctT, redP, volCell, ztCell, nowNodeCell, mainNet, amount,
             quoted, aggTip, pulseTip, strongTip, aggTip2,
             sortVals: {
               name: f.name || '',
               count: (f.stocks || []).length,
               ynode: pNode ? (NODE_ORD[pNode] != null ? NODE_ORD[pNode] : null) : null,
               nnode: isCand ? (pr.hint ? 2 : 1) : null,   // 弱转强>候选观察>非候选（恒末尾）
               aggP, pctT, redP,
               vol: vr,
               zt: (ztNow == null && ztPrev == null) ? null : [ztNow, ztPrev],
               mainNet: quoted ? mainNet : null,
               amount: quoted ? amount : null,
             } };
  });
  const sorted = lbSortedRows(rows, LB.boardSort, r => r.sortVals);
  let html = thead + '<tbody>';
  sorted.forEach((r, i) => {
    const f = r.f;
    const on = LB.selected === f.name ? ' class="on"' : '';
    // 排序后行点击按板块名选中
    html += `<tr${on} onclick="lbSelectName('${js(f.name)}')"><td class="kpl-uni">${i + 1}</td><td>${esc(f.name || '--')}</td>`
      + `<td class="kpl-uni">${(f.stocks || []).length}</td>`
      + `<td>${r.nodeCell}</td>`
      + `<td>${r.nowNodeCell}</td>`
      + `<td class="kpl-uni ${kcls(r.aggP)}" title="${esc(r.aggTip)}">${kfmtNum(r.aggP) + (r.aggP == null ? '' : '%')}</td>`
      + `<td class="kpl-uni ${kcls(r.pctT)}" title="${esc('盘中涨幅（' + r.pulseTip + '）')}">${kfmtNum(r.pctT) + (r.pctT == null ? '' : '%')}</td>`
      + `<td class="kpl-uni" title="${esc('红盘率：' + r.pulseTip + '；' + r.strongTip)}">${r.redP == null ? '--' : Math.round(r.redP * 100) + '%'}</td>`
      + `<td class="kpl-uni" title="${esc('量能：' + r.pulseTip)}">${r.volCell}</td>`
      + `<td class="kpl-uni">${r.ztCell}</td>`
      + `<td class="kpl-uni ${kcls(r.mainNet)}" title="${esc(r.aggTip2)}">${r.quoted ? kfmtAmt(r.mainNet) : '--'}</td>`
      + `<td class="kpl-uni" title="${esc(r.aggTip2)}">${r.quoted ? kfmtAmt(r.amount) : '--'}</td></tr>`;
  });
  html += '</tbody>';
  $('lbBoardTable').innerHTML = fields.length ? html
    : '<tbody><tr><td class="empty">' + esc(LB.error || '无板块数据（等待数据到齐）') + '</td></tr></tbody>';
  $('lbBoardHint').textContent = (fields.length ? fields.length + ' 板块' : '')
    + (LB.pulseReason ? ' · 盘中读数降级：' + LB.pulseReason : ' · 涨幅/红盘率/量能=' + srcNote + '（N10 成员口径）');
}
function lbSelectAt(i){
  const f = lbView()[i];
  if (!f) return;
  LB.selected = f.name;
  LB.stockPage = 0;   // 换板块回第一页
  lbRenderBoards(); lbRenderStocks();
  if (LB.tab === 'cmp') scRender();
  if (LB.tab === 'wl') wlRender();
}
// 右栏页签：stocks=成分股（默认）/cmp=板块对比/wl=盯盘清单
LB.tab = 'stocks';
function lbSetTab(t){
  LB.tab = t;
  $('lbTabBtnStocks').classList.toggle('on', t === 'stocks');
  $('lbTabBtnCmp').classList.toggle('on', t === 'cmp');
  $('lbTabBtnWl').classList.toggle('on', t === 'wl');
  $('lbPaneStocks').style.display = t === 'stocks' ? 'flex' : 'none';
  $('lbPaneCmp').style.display = t === 'cmp' ? 'flex' : 'none';
  $('lbPaneWl').style.display = t === 'wl' ? 'flex' : 'none';
  $('lbStockPager').style.display = t === 'stocks' ? '' : 'none';   // 翻页控件仅成分股页签显示
  if (t === 'cmp') scLoad();
  if (t === 'wl') wlLoad();
  lbFitHeight();
}
function fitLayoutBottom(sel){
  const layout = document.querySelector(sel);
  if (!layout) return;
  if (window.innerWidth <= 1100){ layout.style.height = ''; return; }
  const rect = layout.getBoundingClientRect();
  if (rect.height <= 0) return;
  const h = window.innerHeight - rect.top - 12;
  if (h > 240) layout.style.height = h + 'px'; else layout.style.height = '';
}
function lbFitHeight(){ fitLayoutBottom('#tab-lianban .kpl-layout'); }
function kplFitHeight(sel){ fitLayoutBottom(sel || '#tab-kpl .kpl-layout'); }
window.addEventListener('resize', () => { lbFitHeight(); kplFitHeight(); if (STATE.view === DABAN_PAGE) kplFitHeight('#tab-kplstock .kpl-layout'); if (STATE.view === 'kpltrial') kplFitHeight('#tab-kpltrial .kpl-layout'); if (STATE.view === 'kplpb') kplFitHeight('#tab-kplpb .kpl-layout'); });

// 数据 GET /watchlist（仅当日实时；票涨幅=TDX 报价，60s 轮询）
// 不接 WS 订阅（N10 未封板票不在连板订阅链）
const WL = { doc: null, loading: false, pollTimer: null };
async function wlLoad(){
  if (WL.loading) return;
  WL.loading = true;
  try {
    const d = await jget('/api/hotlist-jev/watchlist');
    WL.doc = d;
    if (!d.ok && window.sbLog) sbLog('error', '[盯盘清单] ' + (d.reason || '未知'));
  } catch (e) {
    WL.doc = { ok: false, reason: e && e.message ? e.message : String(e) };
    if (window.sbLog) sbLog('error', '[盯盘清单] ' + (WL.doc.reason || ''));
  }
  WL.loading = false;
  wlRender();
}
function wlEnter(){
  if (LB.tab === 'wl') wlLoad();
  if (!WL.pollTimer) WL.pollTimer = setInterval(() => { if (STATE.view === 'lianban' && LB.tab === 'wl') wlLoad(); }, 60000);
}
function wlRender(){
  const box = $('wlTable'); if (!box) return;
  const d = WL.doc || {};
  if (!d.ok){ box.innerHTML = '<tbody><tr><td class="empty">' + esc(d.reason || '读取失败') + '</td></tr></tbody>'; return; }
  const allGroups = d.groups || [];
  if (!allGroups.length){ box.innerHTML = '<tbody><tr><td class="empty">今日无弱转强候选板块（candidates 空）</td></tr></tbody>'; return; }
  let groups = allGroups, linkNote = '';
  if (LB.tab === 'wl' && LB.selected){
    if (allGroups.some(g => g.board === LB.selected)) groups = allGroups.filter(g => g.board === LB.selected);
    else { groups = []; linkNote = '左侧板块「' + LB.selected + '」今日无盯盘候选（candidates 不含此板块）'; }
  }
  const ROLE_CN = { leader: '龙一', strong: '核心' };
  const rows = (linkNote ? '<tr class="wl-head"><td colspan="8">' + esc(linkNote) + '</td></tr>' : '')
    + groups.map(g => {
    const nodeB = g.hint === true
      ? '<span class="badge b-green">弱转强</span>'
      : g.hint === false ? '<span class="badge b-gray">候选观察</span>' : '--';
    const red = g.strongRedRatio == null ? null : Math.round(g.strongRedRatio * 100);
    const head = `<tr class="wl-head"><td colspan="8">`
      + `<b>${esc(g.board)}</b>　${nodeB}`
      + `　<span style="color:var(--muted2)" title="核心票（昨日连板≥2）实时翻红；a/b = 翻红家数/报价家数">核心票翻红 ${g.strongRedN == null ? '--' : g.strongRedN + '/' + g.strongQuotedN + (red == null ? '' : '（' + red + '%）')}</span>`
      + `　<span style="color:var(--muted2)" title="成交额在近60日中的分位；≥90% 为「重注级」">量级 ${g.amountPct == null ? '--' : 'P' + Math.round(g.amountPct * 100) + (g.amountPct >= 0.9 ? '·重注级' : '')}</span>`
      + `　<span style="color:var(--muted2)" title="成员量比中位（对比昨日同时段）">量能 ${g.volRatioMedian == null ? '--' : g.volRatioMedian.toFixed(2) + (g.volRatioMedian >= 1.0 ? ' 放量' : ' 缩量')}</span>`
      + `</td></tr>`;
    const tks = (g.tickets || []).map(t => {
      const wkTxt = t.leaderSealedToday === false && t.windowK != null
        ? (t.windowK === 0 ? '·窗位0·待开窗' : '·窗位' + t.windowK) : '';
      const wcTip = (t.windowK != null && Array.isArray(t.windowChanges) && t.windowChanges.length)
        ? '\n窗内逆势表现：' + t.windowChanges.map(w => w.date + ' ' + (w.pct == null ? '--' : (w.pct > 0 ? '+' : '') + w.pct + '%')).join('，')
        : (t.leaderSealedToday === false && t.windowK >= 1
            ? '\n窗内逆势表现：无数据（日线缺失；未复权，除权日可能失真）'
            : (t.leaderSealedToday === false && t.windowK === 0
                ? '\n窗未开：今日断板（D0），反包观察自下一交易日始' : ''));
      const role = t.role === 'leader'
        ? '<span class="badge b-red" title="断板反包候选：往前追溯 3 个封板日，高度≥2 且断板当日未跌停；收盘回封即反包完成'
          + wcTip + '">龙一' + (t.leaderSealedToday === false ? '·断板反包候选' + wkTxt : '') + '</span>'
        : '<span class="badge b-gray">核心</span>';
      const streak = t.streak != null ? (t.streak + '板') : '--';
      const seg = t.segment === 'growth' ? '双创' : t.segment === 'main' ? '主板' : '--';
      return `<tr><td class="kpl-uni">${esc(t.code)}</td>`
        + `<td>${esc(t.name || '--')}</td>`
        + `<td>${role}</td>`
        + `<td class="kpl-uni">${esc(streak)}</td>`
        + `<td class="kpl-uni">${esc(seg)}</td>`
        + `<td class="kpl-uni">${t.price == null ? '--' : Number(t.price).toFixed(2)}</td>`
        + `<td class="kpl-uni ${t.pct == null ? '' : t.pct > 0 ? 'up' : t.pct < 0 ? 'down' : ''}"`
          + ` title="通达信实时报价；翻红=博弈收盘板块涨停数增多">${t.pct == null ? '--' : (t.pct > 0 ? '+' : '') + t.pct.toFixed(2) + '%'}</td>`
        + `<td class="kpl-uni" title="龙一近10日涨幅（空间龙一排序依据）">${t.gain10 == null ? '--' : Number(t.gain10).toFixed(1) + '%'}</td></tr>`;
    }).join('')
      || '<tr><td colspan="8" class="empty">无票（无龙一基线且无连板≥2 成员）</td></tr>';
    return head + tks;
  }).join('');
  box.innerHTML = '<thead><tr><th>代码</th><th>名称</th><th>角色</th><th>连板</th><th>板面</th><th>现价</th><th>涨幅</th><th>10日涨幅</th></tr></thead><tbody>' + rows + '</tbody>';
}
const SC = { rows: [], loading: false, filter: 'all', seq: 0,
             check: null, pollTimer: null };
const SC_WAY_CN = { same: '同名', alias: '别名', suffix: '后缀桥', contains: '双向包含', semantic: '语义桥' };
function scSetFilter(v){
  SC.filter = v;
  $('scFAll').classList.toggle('on', v === 'all');
  $('scFUn').classList.toggle('on', v === 'unmatched');
  scRender();
}
async function scLoad(){
  if (SC.loading) return;
  SC.loading = true; const seq = ++SC.seq;
  const date = $('date').value;
  const q = date ? '?date=' + encodeURIComponent(date) : '';
  try {
    const ck = await jget('/api/hotlist-jev/sector-name-check' + q);
    if (seq !== SC.seq) return;
    SC.check = ck;
    if (!ck.ok){
      SC.rows = [];
      if (window.sbLog) sbLog('error', '[板块对比] ' + (ck.reason || '未知'));
    } else {
      SC.rows = (ck.rows || []).map(r => ({
        board: r.board, listN: r.listN,
        match: { way: r.matched ? (SC_WAY_CN[r.way] || r.way) : '未匹配',
                 kpl: (r.kplNames || [])[0] || null, kplAll: r.kplNames || [] },
        ztNow: KPL.ztDay ? lbZtCountOf(r.board) : null }));
    }
  } catch (e) {
    if (seq === SC.seq){ SC.rows = []; SC.check = { ok: false, reason: (e && e.message ? e.message : String(e)) };
      if (window.sbLog) sbLog('error', '[板块对比] ' + (e && e.message ? e.message : e)); }
  }
  SC.loading = false;
  scRender();
}
function scEnter(){
  if (LB.tab === 'cmp') scLoad();
  if (!SC.pollTimer) SC.pollTimer = setInterval(() => { if (STATE.view === 'lianban' && LB.tab === 'cmp') scLoad(); }, 60000);
}
function scApplyKpl(){
  for (const r of SC.rows){ r.ztNow = KPL.ztDay ? lbZtCountOf(r.board) : null; }
  scRender();
}
function scRender(){
  const box = $('scTable'); if (!box) return;
  const ck = SC.check || {};
  if (SC.check && !ck.ok){
    box.innerHTML = '<tbody><tr><td class="empty">对照数据加载失败：' + esc(ck.reason || '未知') + '</td></tr></tbody>';
    const host = $('scExtra'); if (host) host.innerHTML = '';
    return;
  }
  const list0 = SC.rows.filter(r => SC.filter === 'all' || r.match.way === '未匹配');
  let list = list0, linkNote = '';
  if (LB.tab === 'cmp' && LB.selected){
    const hit = list0.some(r => r.board === LB.selected);
    if (hit) list = list0.filter(r => r.board === LB.selected);
    else linkNote = '左侧板块「' + LB.selected + '」不在对照名单，以下为全部对照行';
  }
  const rowsHtml = '<thead><tr><th>#</th><th>韭研板块</th><th>名单家数</th><th>KPL 实时封板</th><th>匹配KPL名</th><th>方式</th><th>匹配全名</th></tr></thead><tbody>'
    + (linkNote ? '<tr><td colspan="7" class="empty">' + esc(linkNote) + '</td></tr>' : '')
    + (list.map((r, i) => {
        const wayCol = r.match.way === '未匹配' ? '#dc2626'
          : r.match.way === '同名' ? 'var(--muted2)' : '#b45309';
        return `<tr><td class="kpl-uni">${i + 1}</td><td>${esc(r.board)}</td>`
          + `<td class="kpl-uni">${r.listN}</td>`
          + `<td class="kpl-uni" title="实时涨停家数">${r.ztNow == null ? '--' : r.ztNow}</td>`
          + `<td${r.match.kpl ? '' : ' style="color:var(--muted2)"'}>${esc(r.match.kpl || '--')}</td>`
          + `<td style="color:${wayCol}">${esc(r.match.way)}</td>`
          + `<td style="color:var(--muted2)">${esc((r.match.kplAll || []).join('、') || '--')}</td></tr>`;
      }).join('')
      || '<tr><td colspan="7" class="empty">无板块行（等待数据到齐）</td></tr>')
    + '</tbody>';
  const un = ck.unmatchedJiuyan || [];
  const unc = ck.uncoveredKpl || [];
  const lists = ck.ok
    ? '<div style="margin-top:10px;font-size:12px;color:var(--muted)">'
      + '<div title="未匹配板块清单（待人工归并）">'
      + '未匹配韭研板块（ALIASES 候选）：<b style="color:#dc2626">'
      + (un.length ? esc(un.join('、')) : '无') + '</b></div>'
      + '<details style="margin-top:4px"><summary style="cursor:pointer">KPL 未覆盖板块 '
      + (ck.uncoveredKplN || 0) + ' 个（细分名对韭研粗桶天然大量未覆盖，诊断透出）</summary>'
      + '<div style="margin-top:4px">' + esc(unc.slice(0, 80).join('、'))
      + (unc.length > 80 ? ' …等 ' + unc.length + ' 个' : '') + '</div></details>'
      + '</div>' : '';
  box.innerHTML = rowsHtml;
  const host = $('scExtra');
  if (host) host.innerHTML = lists;
}
function lbCode(c){ const m = String(c || '').match(/(\d{6})\s*$/); return m ? m[1] : ''; }
// 翻页=本地切片不重拉；行情到流按当前页重渲染
const LB_STOCK_PAGE_SIZE = 20;
function lbStockPageGo(p){
  LB.stockPage = Math.max(0, p);
  lbRenderStocks();
}
function lbRenderStocks(){
  const f = ((LB.doc && LB.doc.fields) || []).find(x => x.name === LB.selected);
  const pager = $('lbStockPager');
  if (!f){
    $('lbStockTitle').textContent = '成分股列表';
    if (pager) pager.innerHTML = '';
    $('lbStockTable').innerHTML = '<tbody><tr><td class="empty">左侧点选板块查看成分股</td></tr></tbody>';
    return;
  }
  const allRows = f.stocks || [];
  const totalPages = Math.max(1, Math.ceil(allRows.length / LB_STOCK_PAGE_SIZE));
  if (LB.stockPage >= totalPages) LB.stockPage = totalPages - 1;   // 刷新后页号越界回缩
  if (LB.stockPage < 0) LB.stockPage = 0;
  $('lbStockTitle').textContent = f.name + ' · ' + allRows.length + ' 只';
  if (pager){
    pager.innerHTML = (LB.stockPage <= 0 && totalPages <= 1) ? ''
      : `<button ${LB.stockPage <= 0 ? 'disabled' : ''} onclick="lbStockPageGo(${LB.stockPage - 1})">上一页</button>`
        + `<span class="kpl-sub kpl-uni">第 ${LB.stockPage + 1} / ${totalPages} 页</span>`
        + `<button ${LB.stockPage >= totalPages - 1 ? 'disabled' : ''} onclick="lbStockPageGo(${LB.stockPage + 1})">下一页</button>`;
  }
  // 行情值：WS 3001 quotas 优先→3006 hq 兜底
  const metaMap = LIVE.stockMeta.map, metaBuilding = LIVE.stockMeta.building;
  const mv = (c, k) => { const m = metaMap[c]; return m ? (m[k] || m[k] === 0 ? m[k] : null) : null; };
  const dash = metaBuilding ? '…' : '--';
  const decorated = allRows.map(s => {
    const code = lbCode(s.code);
    const it = code ? KPL.items.get(code) : null;
    const q = it && it.quotas && it.quotas.length ? it.quotas : null;
    const gv = k => q ? kq({quotas: q}, k) : null;
    const hq = code ? KPL.hq.get(code) : null;
    const price = gv(KQ.PRICE) != null ? gv(KQ.PRICE)
      : (hq && hq.price != null ? hq.price / 10000 : s.price);
    const rateRaw = gv(KQ.PCT) != null ? gv(KQ.PCT)
      : (hq && hq.inc_rate != null ? hq.inc_rate : null);
    const pctCap = /^(43|83|87|92)/.test(String(code || '')) ? 31 : 21;
    const pct = (rateRaw != null && Math.abs(rateRaw) <= pctCap) ? rateRaw : null;   // 越界=口径异常→'--'
    // 连板列：韭研打标优先，缺回 KPL meta board_status
    const numRaw = s.num == null ? '' : String(s.num);
    const lbTxt = numRaw ? (/^\d+$/.test(numRaw) ? numRaw + '板' : numRaw)
      : (mv(code, 'board_status') || dash);
    const turn = mv(code, 'turnover');
    const rank = mv(code, 'rank_title');
    const conceptRaw = String(mv(code, 'concept') || '');
    const lbNumMatch = String(lbTxt).match(/\d+/);   // 连板排序键：首段数字（「2天3板」取 2；无数字→null 末尾）
    return { s, code, q, hq, price, pct, lbTxt,
             turn, rank, concept: conceptRaw.slice(0, 24) || dash,
             mainNet: gv(KQ.MAIN_NET), mainBuy: gv(KQ.MAIN_BUY), mainSell: gv(KQ.MAIN_SELL),
             vr: gv(KQ.VR), amount: gv(KQ.AMOUNT),
             sortVals: {
               code: code || '', name: s.name || '', rank, price, pct, turn,
               lb: lbNumMatch ? parseInt(lbNumMatch[0], 10) : null,
               mainNet: gv(KQ.MAIN_NET), mainBuy: gv(KQ.MAIN_BUY), mainSell: gv(KQ.MAIN_SELL),
               vr: gv(KQ.VR), amount: gv(KQ.AMOUNT), concept: conceptRaw,
             } };
  });
  const rows = lbSortedRows(decorated, LB.stockSort, d => d.sortVals)
    .slice(LB.stockPage * LB_STOCK_PAGE_SIZE, (LB.stockPage + 1) * LB_STOCK_PAGE_SIZE);
  let html = '<thead><tr>'
    + lbThSort('代码', 'code', LB.stockSort, 'lbStockSortBy')
    + lbThSort('名称', 'name', LB.stockSort, 'lbStockSortBy')
    + lbThSort('领涨', 'rank', LB.stockSort, 'lbStockSortBy')
    + lbThSort('现价', 'price', LB.stockSort, 'lbStockSortBy')
    + lbThSort('涨幅%', 'pct', LB.stockSort, 'lbStockSortBy')
    + lbThSort('换手%', 'turn', LB.stockSort, 'lbStockSortBy')
    + lbThSort('连板', 'lb', LB.stockSort, 'lbStockSortBy')
    + lbThSort('主力净', 'mainNet', LB.stockSort, 'lbStockSortBy')
    + lbThSort('主力买', 'mainBuy', LB.stockSort, 'lbStockSortBy')
    + lbThSort('主力卖', 'mainSell', LB.stockSort, 'lbStockSortBy')
    + lbThSort('量比', 'vr', LB.stockSort, 'lbStockSortBy')
    + lbThSort('成交额', 'amount', LB.stockSort, 'lbStockSortBy')
    + lbThSort('概念', 'concept', LB.stockSort, 'lbStockSortBy')
    + '</tr></thead><tbody>';
  for (const d of rows){
    const { s, code, q, hq, price, pct, lbTxt, turn, rank, concept } = d;
    const liveMark = q ? ' title="实时推送行情"'
      : (hq ? ' title="实时行情价"'
        : (s.price != null ? ' title="盘口快照价（等待实时行情）"' : ''));
    html += `<tr data-code="${code}"><td class="kpl-uni">${esc(code || '--')}</td><td>${esc(s.name || '--')}</td>`
      + `<td><span class="badge b-purple">${esc(rank || dash)}</span></td>`
      + `<td class="kpl-uni"${liveMark}>${kfmtNum(price)}</td>`
      + `<td class="kpl-uni ${kcls(pct)}" title="${pct == null ? '等待实时行情' : '实时涨幅'}">${kfmtNum(pct) + (pct == null ? '' : '%')}</td>`
      + `<td class="kpl-uni">${turn != null ? kfmtNum(turn, 1) : dash}</td>`
      + `<td class="kpl-uni">${esc(lbTxt)}</td>`
      + `<td class="kpl-uni ${kcls(d.mainNet)}">${kfmtAmt(d.mainNet)}</td>`
      + `<td class="kpl-uni ${kcls(d.mainBuy)}">${kfmtAmt(d.mainBuy)}</td>`
      + `<td class="kpl-uni ${kcls(d.mainSell)}">${kfmtAmt(d.mainSell)}</td>`
      + `<td class="kpl-uni">${kfmtNum(d.vr)}</td>`
      + `<td class="kpl-uni">${kfmtAmt(d.amount)}</td>`
      + `<td class="kpl-sub" title="板块概念${LIVE.stockMeta.fb ? '（数据日 ' + esc(String(LIVE.stockMeta.fb)) + '）' : ''}">${esc(concept)}</td></tr>`;
  }
  html += '</tbody>';
  $('lbStockTable').innerHTML = html;
}
function lbSyncSubscription(){
  const codes = [];
  for (const b of ((LB.doc && LB.doc.fields) || []))
    for (const s of (b.stocks || [])){
      const c = lbCode(s.code);
      if (c && !codes.includes(c)) codes.push(c);
    }
  if (!codes.length) return;
  KPL.lbFace = codes;
  kplSyncFace();
}
function lbEnter(){
  if (!KPL.today){
    const d = new Date();
    KPL.today = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  kplConnect(); kplEnsureRunning();
  lbLoad(); lbFitHeight();
  if (!LB.pollTimer) LB.pollTimer = setInterval(() => { if (STATE.view === 'lianban') lbLoad(); }, 60000);
  if (!LB.quoteTimer) LB.quoteTimer = setInterval(() => {
    if (STATE.view !== 'lianban' || LB.tab !== 'stocks') return;
    lbRenderStocks();
    if (LB.codes && LB.codes.length) kplLiveFetchStockMeta(LB.codes);
    const w = $('lbWsHint');
    if (w) w.textContent = (KPL.ws && KPL.ws.readyState === 1)
      ? 'WS 已连接 · 行情到流 ' + KPL.items.size + '/' + KPL.hq.size : 'WS 未连接';
  }, 3000);
}
function lbLeave(){
  if (LB.pollTimer){ clearInterval(LB.pollTimer); LB.pollTimer = null; }
  if (LB.quoteTimer){ clearInterval(LB.quoteTimer); LB.quoteTimer = null; }
  const w = $('lbWsHint'); if (w) w.textContent = '';
}
