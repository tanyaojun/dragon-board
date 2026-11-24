// ---- 涨停复盘：KPI 总览 + 板块 chips + 筛选 + 可展开明细 ----
// 涨停=触板-炸板再剔 ST/北交所（官方简图口径）
const SCOPE_CN = { zt: '涨停', zhaban: '炸板', excluded: 'ST·北交所', all: '触板全部', rewrap: '反包' };
// 打标行在前、未打标行沉底；未打标行不响应展开
const REWRAP_PRED = s => !!s.rewrap;
const SCOPE_PRED = { zt: s => !s.zhaban && !s.excluded, zhaban: s => s.zhaban,
  excluded: s => s.excluded, all: () => true, rewrap: REWRAP_PRED };
function labelBoardOf(s){ return s.boardName || s.board || '未分板块'; }
// number=至今日连续封板数（N==M 直取/N>M 回溯/None→1）
// null=断板回溯不可算（单列「真连板未定」）
// undefined=旧档/join 缺失→回落 boards 旧口径
function streakOf(s){ return s.streak === undefined ? (s.boards || null) : s.streak; }
// 本股龙序（dragon_rows 单源，code 末 6 位命中）；非领涨→undefined
function labelOwnDragon(s){ return (s.boardDragons || []).find(d =>
  d.code && String(d.code).slice(-6) === String(s.code || '').slice(-6)); }
function labelMatches(s, f, skipHeight){
  if (f.q){ const q = f.q.toLowerCase();
    if (!String(s.code || '').toLowerCase().includes(q) && !String(s.name || '').toLowerCase().includes(q)) return false; }
  if (f.board && labelBoardOf(s) !== f.board) return false;
  if (!skipHeight && f.height){
    const sv = streakOf(s);
    if (f.height === 'um'){ if (!s.boardUnmarked) return false; }
    else if (f.height === '4p'){ if (!(sv >= 4)) return false; }
    else if (f.height === '1'){ if (s.boardUnmarked || !(sv === 1 || (sv == null && !(s.boards > 1)))) return false; }
    else if (String(sv || 0) !== f.height) return false;
  }
  if (f.driver && (s.label || '') !== f.driver) return false;
  if (f.depth && (s.catalystDepth || '') !== f.depth) return false;
  if (f.fresh && (s.freshness || '') !== f.fresh) return false;
  if (f.buy && (s.buySideLogic || '') !== f.buy) return false;
  return true;
}
function lfSel(label, key, opts){
  const cur = STATE.labelFilter[key];
  const list = [['', label + ' · 全部']].concat(opts);
  return `<select title="${esc(label)}筛选" onchange="lfSet('${key}', this.value)">`
    + list.map(([v, t]) => `<option value="${esc(v)}"${cur === v ? ' selected' : ''}>${esc(t)}</option>`).join('') + '</select>';
}
function lfRenderKpi(stocks, f){
  const zhaban = stocks.filter(s => s.zhaban);
  const excluded = stocks.filter(s => s.excluded);
  const zt = stocks.filter(s => !s.zhaban && !s.excluded);
  const canHeight = f.scope === 'zt';
  // 高度卡基数=涨停集合应用非高度筛选后（点卡命中数=卡面数）
  const otherFilter = f.q || f.board || f.driver || f.depth || f.fresh || f.buy;
  const base = otherFilter ? zt.filter(s => labelMatches(s, f, true)) : zt;
  const pct = v => base.length ? Math.round(v / base.length * 100) : 0;
  const bum = zt.filter(s => s.boardUnmarked).length;
  // 高度分桶吃真连板：首板=streak1（含 join 缺失回落）；2/3 精确；4p=≥4
  const sv = s => streakOf(s);
  const b1 = base.filter(s => !s.boardUnmarked && (sv(s) === 1 || (sv(s) == null && !(s.boards > 1)))).length;
  const b2 = base.filter(s => sv(s) === 2).length;
  const b3 = base.filter(s => sv(s) === 3).length;
  const b4p = base.filter(s => sv(s) >= 4).length;
  const stUnknown = base.filter(s => !s.unlabeled && !s.boardUnmarked && sv(s) == null && (s.boards || 0) > 1).length;
  const maxBoard = zt.reduce((m, s) => { const v = sv(s); return v ? Math.max(m, v) : m; }, 0);
  const leaders = zt.filter(s => sv(s) === maxBoard);
  const leaderTxt = maxBoard > 1
    ? esc((leaders[0].name || leaders[0].code || '-')) + (leaders.length > 1 ? ` 等${leaders.length}只` : '')
    : (maxBoard === 1 ? '全为首板' : '高度未定');
  const L = STATE.labels || {}, deg = (L.summary || {}).degradedCount || 0;
  const JOIN_CN = {jiuyan_final_missing: '韭研final缺失', prev_pool_missing: '昨日池缺失',
    ths_pool_missing: '今日炸板池缺失', prev_ths_pool_missing: '昨日炸板池缺失'};
  const slotNote = L.boardJoinSlot === 'midday' ? ' · 高度join=午盘名单' : '';
  const joinNote = L.boardJoinError ? ' · 高度join失败'
    : (L.boardJoinDegraded ? ' · 高度降级:' + (JOIN_CN[L.boardJoinDegraded] || L.boardJoinDegraded) : '')
    + slotNote;
  const card = (k, v, sub) => `<div class="kpi"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${sub}</div></div>`;
  const hCard = (k, v, key) => canHeight
    ? `<div class="kpi click${f.height === key ? ' on' : ''}" title="点击筛选：${k}" onclick="lfHeight('${key}')"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${pct(v)}% · 点击筛选</div></div>`
    : `<div class="kpi" title="板数分桶仅涨停范围有意义"><div class="k">${k}</div><div class="v">—</div><div class="s">范围：${SCOPE_CN[f.scope] || f.scope}</div></div>`;
  const zbOpen = zhaban.filter(s => (s.openNum || 0) >= 2).length;
  const zbRate = stocks.length ? Math.round(zhaban.length / stocks.length * 100) : 0;
  const zbTotal = (STATE.labels || {}).thsZhabanTotal;
  const zbSub = `炸板率 ${zbRate}% · 反复开板≥2 ${zbOpen} 家`
    + (zbTotal != null && zbTotal !== zhaban.length ? ` · THS池 ${zbTotal}（榜外 ${zbTotal - zhaban.length}）` : '');
  const R = L.rewrap;
  const rwRate = (R && R.rate != null) ? Math.round(R.rate * 100) + '%' : '-';
  const rwPct = (R && R.ratePct20d != null) ? R.ratePct20d + ' 分位' : '-';
  const rwSeal = (R && R.reseal && R.reseal.total) ? `${R.reseal.n}/${R.reseal.total}（${Math.round(R.reseal.rate * 100)}%）` : '-';
  const rwCaliber = (R && R.caliber === 'touched') ? ' · 含盘中触板' : '';
  const rwCard = (R && R.count != null)
    ? `<div class="kpi click${f.scope === 'rewrap' ? ' on' : ''}" title="反包=昨日断板（近5交易日在板、昨日未板）今日回封；弱转强信号。点击筛选反包股" onclick="lfScope('rewrap')"><div class="k">反包</div><div class="v">${R.count}</div><div class="s">反包率 ${rwRate} · 候选 ${R.candidate} · ${rwPct} · 炸板回封 ${rwSeal}${rwCaliber}</div></div>`
    : '';
  const zbCard = `<div class="kpi click${f.scope === 'zhaban' ? ' on' : ''}" title="炸板率=名单内炸板/触板总数；反复开板=同花顺开板次数≥2。点击筛选炸板范围" onclick="lfScope('zhaban')"><div class="k">炸板</div><div class="v">${zhaban.length}</div><div class="s">${zbSub}</div></div>`;
  const COV = L.labelCoverage || {}, SRC = L.source;
  const SRC_CN = { final: '收盘名单', midday: '午盘名单' };
  const srcTime = SRC && SRC.fetchedAt ? String(SRC.fetchedAt).slice(11, 16) : '';
  const covCard = (SRC && SRC.listTotal != null)
    ? card('名单/打标', `${COV.fetched ?? '-'} / ${COV.labeled ?? '-'}`,
        `${SRC_CN[SRC.slot] || SRC.slot || '名单'}${srcTime ? ' · 抓取 ' + srcTime : ''}`
        + (COV.unlabeled ? ` · 未打标 ${COV.unlabeled}` : ' · 打标完成')
        + (SRC.ok === false ? ' · 名单读失败' : ''))
    : '';
  $('labelKpi').innerHTML =
    covCard
    + card('涨停家数', zt.length, `触板 ${stocks.length} · 炸板 ${zhaban.length} · 剔ST/北交所 ${excluded.length}`
      + (bum ? ` · 漏标连板 ${bum}` : '') + joinNote + (deg ? ` · degraded ${deg}` : ''))
    + rwCard
    + zbCard
    + hCard('首板', b1, '1') + hCard('二板', b2, '2') + hCard('三板', b3, '3') + hCard('四板以上', b4p, '4p')
    + card('最高板', maxBoard ? maxBoard + ' 板' : '-', leaderTxt
      + (stUnknown ? ` · ${stUnknown}家真连板未定` : ''));
}
function lfRenderBoards(pool, f){
  const dist = {};
  for (const s of pool){ const b = labelBoardOf(s); dist[b] = (dist[b] || 0) + 1; }
  const arr = Object.entries(dist).sort((a, b) => b[1] - a[1]);
  const top = arr.slice(0, 10), rest = arr.length - top.length;
  $('labelBoardRow').innerHTML = '<span class="k">板块分布</span>'
    + top.map(([name, c]) => `<span class="chip${f.board === name ? ' on' : ''}" title="点击筛选该板块" onclick="lfBoard('${js(name)}')">${esc(name)} ${c}</span>`).join('')
    + (rest > 0 ? `<span class="chip plain">其他 ${rest} 类</span>` : '');
}
function lfRenderBar(pool){
  const bar = $('labelFilterBar');
  const ae = document.activeElement;
  // 输入/下拉聚焦时跳过重建（轮询不夺焦）
  if (ae && bar.contains(ae) && (ae.tagName === 'INPUT' || ae.tagName === 'SELECT')) return;
  const dist = {};
  for (const s of pool){ const b = labelBoardOf(s); dist[b] = (dist[b] || 0) + 1; }
  const boards = Object.entries(dist).sort((a, b) => b[1] - a[1]).map(([v]) => [v, v]);
  $('labelFilterBar').innerHTML =
    lfSel('范围', 'scope', Object.entries(SCOPE_CN))
    + `<input class="lf-q" placeholder="搜代码 / 名称…" value="${esc(STATE.labelFilter.q)}" oninput="lfQ(this.value)">`
    + lfSel('板块', 'board', boards)
    + lfSel('高度', 'height', [['1', '首板'], ['2', '二板'], ['3', '三板'], ['4p', '四板以上'], ['um', '漏标连板']])
    + lfSel('驱动', 'driver', Object.entries(DRIVER_CN))
    + lfSel('催化深度', 'depth', Object.entries(CAT_DEPTH_CN))
    + lfSel('新鲜度', 'fresh', Object.entries(FRESH_CN))
    + lfSel('买方逻辑', 'buy', Object.entries(BUY_SIDE_CN))
    + `<button onclick="lfClear()">清除筛选</button>`
    + `<span class="cnt" id="labelCnt"></span>`;
}
function scopePool(stocks, f){ return stocks.filter(SCOPE_PRED[f.scope] || SCOPE_PRED.zt); }
function lfRenderRows(){
  const L = STATE.labels || {};
  const stocks = L.stocks || [], f = STATE.labelFilter, ui = STATE.labelUi;
  // 范围二分：涨停（默认）/炸板/ST·北交所/触板全部；高度分桶仅涨停范围
  const pool = scopePool(stocks, f);
  let filtered = pool.filter(s => labelMatches(s, f, f.scope !== 'zt'));
  const ls = STATE.labelSort;
  const lkv = { code: x => x.code || '', boards: x => streakOf(x) || 0,
    time: x => x.limitUpTime || '', rank: x => x.rank == null ? 9999 : x.rank,
    lead: x => leadStrength((labelOwnDragon(x) || {}).role) };
  filtered = filtered.slice().sort((a, b) => { const va = lkv[ls.key](a), vb = lkv[ls.key](b);
    if (ls.key === 'lead'){ const ma = va == null, mb = vb == null;
      if (ma && mb) return 0; if (ma) return 1; if (mb) return -1; }
    return (va < vb ? -1 : va > vb ? 1 : 0) * ls.dir; });
  STATE.labelEntries = filtered.map(labelEntryOf);
  const hasFilter = f.q || f.board || f.height || f.driver || f.depth || f.fresh || f.buy || f.scope !== 'zt';
  $('labelHint').textContent = `${L.date || ''} · ${SCOPE_CN[f.scope] || f.scope} ${hasFilter ? filtered.length + '/' + pool.length : pool.length + ' 只'} · 点击行查看调用日志`;
  const cnt = $('labelCnt'); if (cnt) cnt.textContent = `${filtered.length} / ${stocks.length} 只`;
  const rows = filtered.map((s, i) => {
    const entry = STATE.labelEntries[i];
    const open = ui.openKey === entry.key;
    // streak null 且 M>1→显「N天M板·真连板未定」；其余→首板
    const sv = streakOf(s);
    const spaceTxt = (s.days && s.boards && s.days > s.boards) ? `（${s.days}天${s.boards}板）` : '';
    const heightText = (sv != null && sv > 1) ? `${sv}板${spaceTxt}`
      : (sv == null && (s.boards || 0) > 1)
        ? ((s.days ? `${s.days}天${s.boards}板` : `${s.boards}板`) + (s.unlabeled ? '' : ' · 真连板未定'))
        : '首板';
    const hCell = s.zhaban ? badge(`炸板${s.openNum ? '·' + s.openNum + '开' : ''}`, 'b-red')
      : s.excluded ? badge(s.excluded === 'st' ? 'ST剔除' : '北交所', 'b-amber')
      : s.boardUnmarked ? badge('漏标连板', 'b-amber')
      : `<span class="num">${heightText}</span>`;
    // 只显示本股身位；非领涨/缺失→'-'
    const ownDragon = labelOwnDragon(s);
    const dragons = ownDragon ? `<span style="color:var(--muted2)">${esc(ownDragon.role || '')}</span>` : '';
    // 完整首行放 title；缺失 '-'
    const reasonTxt = s.reason || '';
    const reasonCell = reasonTxt
      ? `<td class="lg-reason" title="${esc(reasonTxt)}">${esc(reasonTxt)}</td>`
      : '<td class="lg-reason" title="当日无异动解析文本">-</td>';
    return `<tr class="lg-row${open ? ' open' : ''}"${s.unlabeled ? '' : ` onclick="lgRow('lab', '${js(entry.key)}')"`}>
    <td><span class="lg-caret">▶</span>${esc(s.code || '')}</td><td>${esc(s.name || '')}</td><td>${esc(labelBoardOf(s))}</td>
    <td style="font-size:12px">${dragons || '-'}</td>
    <td>${hCell}</td><td class="num">${esc((s.limitUpTime || '').slice(0, 5))}</td>${reasonCell}
    <td>${badge(DRIVER_CN[s.label] || s.label || '-', 'b-blue')}</td>
    <td>${badge(CAT_DEPTH_CN[s.catalystDepth] || s.catalystDepth || '-', 'b-gray')}</td>
    <td>${badge(FRESH_CN[s.freshness] || s.freshness || '-', s.freshness === 'fresh_catalyst' ? 'b-green' : 'b-gray')}</td>
    <td>${badge(BUY_SIDE_CN[s.buySideLogic] || s.buySideLogic || '-', 'b-gray')}</td>${s.rank ? `<td class="num">#${s.rank}</td>` : '<td></td>'}</tr>`
    + (open ? `<tr class="lg-detail"><td colspan="12">${detailHtml(entry, 'lab')}</td></tr>` : '');
  }).join('');
  const lth = (label, key) => `<th class="sortable" onclick="setLabelSort('${key}')">${label}${sortMark(ls, key)}</th>`;
  $('labelTable').innerHTML = `<tr>${lth('代码', 'code')}<th>名称</th><th>板块</th>${lth('领涨', 'lead')}${lth('高度', 'boards')}${lth('封板', 'time')}<th>原因</th><th>驱动</th><th>催化深度</th><th>新鲜度</th><th>买方逻辑</th>${lth('热榜', 'rank')}</tr>`
    + (rows || '<tr><td colspan="12" class="empty">无匹配个股（调整筛选条件）</td></tr>');
}
function renderLabels(){
  const L = STATE.labels || {};
  const stocks = (L && L.ok !== false && !L.noData) ? (L.stocks || []) : [];
  if (!stocks.length){
    $('labelKpi').innerHTML = ''; $('labelBoardRow').innerHTML = ''; $('labelFilterBar').innerHTML = '';
    STATE.labelEntries = [];
    $('labelHint').textContent = (L && L.reason) || '';
    $('labelTable').innerHTML = '<tr><td class="empty">当日无涨停名单与打标存档（非交易日或未采集）</td></tr>';
    return;
  }
  const pool = scopePool(stocks, STATE.labelFilter);
  lfRenderKpi(stocks, STATE.labelFilter);
  lfRenderBoards(pool, STATE.labelFilter);
  lfRenderBar(pool);
  lfRenderRows();
}
function lfQ(v){ STATE.labelFilter.q = v; lfRenderRows(); }
function lfSet(k, v){
  STATE.labelFilter[k] = v;
  const stocks = (STATE.labels || {}).stocks || [];
  const pool = scopePool(stocks, STATE.labelFilter);
  lfRenderKpi(stocks, STATE.labelFilter);
  lfRenderBoards(pool, STATE.labelFilter);
  lfRenderBar(pool);
  lfRenderRows();
}
function lfHeight(v){
  if (STATE.labelFilter.scope !== 'zt') return;
  const f = STATE.labelFilter; f.height = f.height === v ? '' : v; lfSet('height', f.height);
}
// KPI 卡点击切换范围；再点回默认
function lfScope(v){ const f = STATE.labelFilter; f.scope = f.scope === v ? 'zt' : v; lfSet('scope', f.scope); }
function lfBoard(v){ const f = STATE.labelFilter; f.board = f.board === v ? '' : v; lfSet('board', f.board); }
function lfClear(){
  STATE.labelFilter = { q: '', board: '', height: '', driver: '', depth: '', fresh: '', buy: '', scope: 'zt' };
  renderLabels();
}
function setLabelSort(key){
  const s = STATE.labelSort;
  if (s.key === key) s.dir = -s.dir; else { s.key = key; s.dir = key === 'lead' ? -1 : 1; }
  renderLabels();
}

// ---- 下跌复盘：负反馈名单（跌停/连跌/一字跌停/大跌/触板回撤） ----
// 个股明细=全市场逐股跌停（EM>快照>本地日线）∪采集池快照∪同花顺回撤池
// 家数与逐股同源对账（count==len(rows)）；跨源/存疑显式标注
// 当日收盘后首次读可能触发一次东财懒加载（1 次/日，120s 缓存）
// 连跌=逐日回溯同槽跌停集合；不可算一律 '--'
const DB_SCOPE_CN = { neg: '负反馈全部', die: '跌停', streak: '连跌≥2', oneword: '一字跌停',
                     big: '大跌≤-7%', draw: '触板回撤', down: '下跌', all: '全部个股' };
const DB_SCOPE_PRED = {
  neg: s => !!(s.limitDown || s.deepDrop || s.maxDrawdownPct != null),
  die: s => !!s.limitDown,
  streak: s => (s.streak || 0) >= 2,
  oneword: s => !!s.oneWordLimitDown,
  big: s => !!s.deepDrop,
  draw: s => s.maxDrawdownPct != null,
  down: s => s.pctChange != null && s.pctChange < 0,
  all: () => true,
};
const dbScopePool = (stocks, f) => (stocks || []).filter(DB_SCOPE_PRED[f.scope] || DB_SCOPE_PRED.neg);
function dbMatches(s, f){
  if (f.q){ const q = f.q.toLowerCase();
    if (!String(s.code || '').toLowerCase().includes(q) && !String(s.name || '').toLowerCase().includes(q)) return false; }
  if (f.board && (s.board || '未分板块') !== f.board) return false;
  if (f.streak && (s.streak || 0) < Number(f.streak)) return false;
  if (f.draw && !(s.maxDrawdownPct != null && s.maxDrawdownPct >= Number(f.draw))) return false;
  return true;
}
// 类型徽标：跌停/一字/连跌/大跌/回撤+形态类型（同股可多标）
function dbTypeBadges(s){
  const out = [];
  if (s.limitDown) out.push(`<span class="badge b-red">跌停</span>`);
  if (s.oneWordLimitDown) out.push(`<span class="badge b-red">一字跌停</span>`);
  if ((s.streak || 0) >= 2) out.push(`<span class="badge b-red">连跌${s.streak}</span>`);
  if (s.deepDrop && !s.limitDown) out.push(`<span class="badge b-amber">大跌</span>`);
  if (s.maxDrawdownPct != null) out.push(`<span class="badge b-amber">触板回撤</span>`);
  if (s.shape) out.push(`<span class="badge ${SHAPE_TYPE_CLS[s.shape]}" title="游资复盘形态（按日内振幅近似判断）">${SHAPE_TYPE_CN[s.shape]}</span>`);
  return out.length ? out.join(' ') : '<span class="badge b-gray">-</span>';
}
const dbSrcTxt = s => (s.sources || []).map(x => x === 'pool' ? '采集池快照'
  : x === 'full_market' ? '全市场逐股' : 'THS回撤池').join(' + ') || '-';
function dbEntryOf(s, i){
  return { key: String(s.code || ('db:' + i)), kind: 'die',
    label: (s.name || s.code || '?') + ' ' + (s.code || ''), doc: s };
}
function dbRenderBanner(D){
  const tag = '[下跌复盘] ';
  if (!D || D.ok === false){
    if (window.sbLog) sbLog('error', tag + ((D && D.reason) || '未知原因'));
    return;
  }
  const msgs = [];
  const DEG_CN = { ths_drawdown_pool: '同花顺大幅回撤池不可用（回撤逐股缺失）',
    snapshot_frame: '当日无 half_hour 快照帧', snapshot_stock_rows: '该槽无采集池行',
    full_market_limit_down: '跌停家数暂按监控名单统计（全市场明细缺失）',
    full_market_rows: '全市场逐股明细缺失，名单仅含监控到的个股',
    full_market_rows_cross_source: '家数与逐股来自不同源（EM 窗口滑出日：家数=权威源、逐股=本地日线重算），各自自洽，勿把行数当家数相减',
    full_market_count_disputed: '家数存疑：当日逐股名单比家数多（典型为 EM 空池被记成 0 家）→ 该日已剔出同源分位窗，家数仅供参考',
    streak_lookback: '连跌回溯窗内缺 15:00 采集池行 → 连跌天数可能被截断（缺几日已在 reason 标注）',
    ret3d: '历史不足，近3日跌幅不可算' };
  for (const d of (D.degraded || [])) msgs.push(DEG_CN[d.scope] || `${d.scope}: ${d.reason}`);
  const fmB = D.fullMarket || {};
  if (fmB.rowsTruncated) msgs.push(`全市场逐股已截断（源自报 ${fmB.rowsDocCount ?? '--'} 家，仅返回 ${fmB.rowsCount ?? '--'} 行；家数以自报数为准，行数为实际可用名单）`);
  if (fmB.rowsBad > 0) msgs.push(`全市场逐股坏行 ${fmB.rowsBad} 条已跳过（不阻断其余行）`);
  if (D.noData) msgs.push(D.reason || '当日无可用记录');
  if (msgs.length && window.sbLog) sbLog('warn', tag + msgs.join(' ｜ '));
}
function dbRenderKpi(D){
  const p = D.pool || {}, fm = D.fullMarket || {}, dd = D.drawdown || {};
  const neg = D.negative || {}, big = (D.stats || {}).biggestDrop || {};
  const f = STATE.diebanFilter;
  const fx = v => (v == null || !isFinite(v)) ? '--' : String(v);
  const num = (v, d) => v == null ? '--' : (isFinite(v) ? Number(v).toFixed(d == null ? 2 : d) : '--');
  const card = (k, v, sub) => `<div class="kpi"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${sub}</div></div>`;
  const clickable = (k, v, sub, scope, title) => `<div class="kpi click${f.scope === scope ? ' on' : ''}"
    title="点击筛选：${esc(title || k)}" onclick="dbScope('${scope}')"><div class="k">${k}</div>
    <div class="v">${v}</div><div class="s">${sub}</div></div>`;
  const pctTxt = fm.percentile == null ? '分位不可算'
    : `${fm.percentile >= 0.8 ? '极高' : fm.percentile >= 0.6 ? '偏高' : fm.percentile <= 0.2 ? '极低' : fm.percentile <= 0.4 ? '偏低' : '中性'} ${Math.round(fm.percentile * 100)} 分位（${fm.historyDays || 0} 日同源）`;
  const gap = fm.count == null ? null : fm.count - (p.dieban || 0);
  const diffTxt = gap == null ? '' : (fm.crossSource || fm.countDisputed)
    ? '（家数与逐股跨源 · 不做差）' : `（池外 ${gap}）`;
  const rowsTxt = fm.rowsMissing ? '逐股明细缺失 · 名单仅含监控名单'
    : fm.rowsCount != null ? `逐股 ${fm.rowsCount} 行 · ${esc(fm.rowsSourceLabel || '源未知')}`
    : '逐股明细缺';
  const countTitle = fm.fullMarketScope === false ? '跌停家数（按监控名单）' : '跌停家数（全市场）';
  const countSub = `${rowsTxt}${diffTxt} · 池内 ${fx(p.dieban)} · ${esc(fm.sourceLabel || '口径未知')} · ${esc(pctTxt)}`
    + (fm.countDisputed ? ' · ⚠️家数存疑' : '');
  const ddSub = `回撤池 ${fx(dd.itemCount)} 只逐股 · 均值 ${num(dd.avgDrawdownPct)}% · 最深 ${num(dd.deepestDrawdownPct)}%`;
  const worst = neg.netOutflowWorst || null;
  $('diebanKpi').innerHTML =
    clickable(countTitle, fm.count != null ? fx(fm.count) : fx(p.dieban), countSub, 'die')
    + clickable('连跌≥2 天', fx(p.streak2), `最长 ${fx(p.maxStreak)} 天${p.maxStreakName ? ' · ' + esc(p.maxStreakName) : ''}（回溯 ${((D.stats || {}).streakLookback ?? '--')} 日：逐股 ${((D.stats || {}).streakDays || {}).fullMarket ?? '--'} 日+采集池 ${((D.stats || {}).streakDays || {}).pool ?? '--'} 日，槽覆盖 ${((D.stats || {}).streakDays || {}).slotDays ?? '--'}/${((D.stats || {}).streakDays || {}).priorDays ?? '--'}）`, 'streak')
    + clickable('一字跌停', fx(p.oneWord), '开盘即封 · 全天无逃逸（最高价=跌停价）', 'oneword')
    + clickable('大跌≤-7%', fx(p.deepDrop), `其中跌停 ${fx(p.dieban)} · 非跌停 ${fx(p.deepDropOnly)}`, 'big')
    + clickable('下跌家数', fx(p.down), `池内涨跌比 ${fx(p.ratio)}（涨 ${fx(p.up)} / 平 ${fx(p.flat)} / 池 ${fx(p.rows)} 只）`, 'down')
    + clickable('触板回撤', fx(dd.count), ddSub, 'draw')
    + card('跌幅最深', big.name ? `<span style="color:${pctColor(big.pctChange)}">${esc(big.name)}</span> ${num(big.pctChange)}%`
        : '--', [big.board ? esc(big.board) : '', (big.sources || []).includes('pool') ? '' :
        `（来源：${esc((big.sources || []).join('+'))}）`].filter(Boolean).join('')
        || '当日采集池内最深')
    + card('主力净流出', neg.netOutflowTotal == null ? '--'
        : `<span style="color:${moneyColor(neg.netOutflowTotal)}">${fmtYi(neg.netOutflowTotal)} 亿</span>`,
        worst ? `最大流出 ${esc(worst.name || worst.code)} <span style="color:${moneyColor(worst.mainNet)}">${fmtYi(worst.mainNet)} 亿</span>` : '缺主力净额字段（--）');
}
function dbRenderBoards(D){
  const top = ((D.negative || {}).topBoards) || [];
  const f = STATE.diebanFilter;
  $('diebanBoardRow').innerHTML = '<span class="k">板块分布</span>'
    + (top.length ? top.map(b => `<span class="chip${f.board === b.board ? ' on' : ''}"
        title="点击筛选该板块" onclick="dbBoard('${js(b.board)}')">${esc(b.board)} ${b.count}</span>`).join('')
      : '<span class="chip plain">无负反馈股</span>');
}
function dbSel(label, key, opts){
  const cur = STATE.diebanFilter[key];
  return `<select title="${esc(label)}筛选" onchange="dbSet('${key}', this.value)">`
    + [['', label + ' · 全部']].concat(opts).map(([v, t]) =>
        `<option value="${esc(v)}"${cur === v ? ' selected' : ''}>${esc(t)}</option>`).join('') + '</select>';
}
function dbRenderBar(pool){
  const bar = $('diebanFilterBar');
  const ae = document.activeElement;
  if (ae && bar.contains(ae) && (ae.tagName === 'INPUT' || ae.tagName === 'SELECT')) return;
  const dist = {};
  for (const s of pool){ const b = s.board || '未分板块'; dist[b] = (dist[b] || 0) + 1; }
  const boards = Object.entries(dist).sort((a, b) => b[1] - a[1]).map(([v]) => [v, v]);
  $('diebanFilterBar').innerHTML =
    dbSel('范围', 'scope', Object.entries(DB_SCOPE_CN))
    + `<input class="lf-q" placeholder="搜代码 / 名称…" value="${esc(STATE.diebanFilter.q)}" oninput="dbQ(this.value)">`
    + dbSel('板块', 'board', boards)
    + dbSel('连跌', 'streak', [['2', '≥2 天'], ['3', '≥3 天']])
    + dbSel('回撤', 'draw', [['10', '≥10%'], ['15', '≥15%'], ['20', '≥20%']])
    + `<button onclick="dbClear()">清除筛选</button>`
    + `<span class="cnt" id="diebanCnt"></span>`;
}
function dbRenderRows(){
  const D = STATE.dieban || {};
  const stocks = D.stocks || [], f = STATE.diebanFilter, ui = STATE.diebanUi;
  const pool = dbScopePool(stocks, f);
  const filtered = pool.filter(s => dbMatches(s, f));
  const ds = STATE.diebanSort;
  const dkv = { code: x => x.code || '', name: x => x.name || '',
    pctChange: x => x.pctChange == null ? 99 : x.pctChange,
    streak: x => x.streak || 0,
    ret3d: x => x.ret3d == null ? 999 : x.ret3d,
    maxDrawdownPct: x => x.maxDrawdownPct == null ? -1 : x.maxDrawdownPct,
    turnoverRate: x => x.turnoverRate == null ? -1 : x.turnoverRate,
    volumeRatio: x => x.volumeRatio == null ? -1 : x.volumeRatio,
    mainNet: x => x.mainNet == null ? 0 : x.mainNet };
  filtered.sort((a, b) => { const va = dkv[ds.key](a), vb = dkv[ds.key](b);
    return (va < vb ? -1 : va > vb ? 1 : 0) * ds.dir; });
  STATE.diebanEntries = filtered.map(dbEntryOf);
  const cnt = $('diebanCnt');
  if (cnt) cnt.textContent = `${filtered.length} / ${stocks.length} 只`;
  const ddCell = s => s.maxDrawdownPct != null
    ? `<span class="num" style="color:var(--amber)" title="触板后自当日高点回撤">${s.maxDrawdownPct.toFixed(2)}%</span>`
    : (s.intradayDrawdownPct != null
      ? `<span style="color:var(--muted2)" title="当日最高价到最新价的回落幅度">${s.intradayDrawdownPct.toFixed(2)}%</span>`
      : '-');
  const netCell = s => s.mainNet == null ? '-'
    : `<span class="num" style="color:${moneyColor(s.mainNet)}">${fmtYi(s.mainNet)}</span>`;   // 净流入红/净流出绿
  const rows = filtered.map((s, i) => {
    const entry = STATE.diebanEntries[i];
    const open = ui.openKey === entry.key;
    return `<tr class="lg-row${open ? ' open' : ''}" onclick="lgRow('die', '${js(entry.key)}')">
      <td><span class="lg-caret">▶</span>${esc(s.code || '')}</td><td>${esc(s.name || '')}</td>
      <td${!s.board ? ` title="${(((STATE.dieban || {}).jiuyanBoard || {}).nodes) ? '板块库未收录 · 未分板块' : '板块库未加载 · 未分板块'}"` : ''}>${esc(s.board || '未分板块')}</td><td style="font-size:12px">${dbTypeBadges(s)}</td>
      <td class="num" style="color:${pctColor(s.pctChange)}">${fmtPctChg(s.pctChange)}</td>
      <td>${s.streak ? `<span class="num">${s.streak} 天</span>` : '-'}</td>
      <td class="num" style="color:${pctColor(s.ret3d)}">${fmtPctChg(s.ret3d)}</td><td>${ddCell(s)}</td>
      <td class="num">${s.turnoverRate == null ? '-' : s.turnoverRate.toFixed(2) + '%'}</td>
      <td class="num">${s.volumeRatio == null ? '-' : s.volumeRatio.toFixed(2)}</td>
      <td>${netCell(s)}</td><td style="font-size:12px;color:var(--muted2)">${esc(dbSrcTxt(s))}</td></tr>`
      + (open ? `<tr class="lg-detail"><td colspan="12">${detailHtml(entry, 'die')}</td></tr>` : '');
  }).join('');
  const th = (label, key) => `<th class="sortable" onclick="setDiebanSort('${key}')">${label}${sortMark(ds, key)}</th>`;
  $('diebanTable').innerHTML = `<tr>${th('代码', 'code')}<th>名称</th><th>板块</th><th>类型</th>${th('跌幅', 'pctChange')}${th('连跌', 'streak')}${th('近3日', 'ret3d')}${th('回撤', 'maxDrawdownPct')}${th('换手', 'turnoverRate')}${th('量比', 'volumeRatio')}${th('主力净额(亿)', 'mainNet')}<th>来源</th></tr>`
    + (rows || `<tr><td colspan="12" class="empty">无匹配个股（调整筛选条件）</td></tr>`);
}
function renderDieban(){
  const D = STATE.dieban || {};
  dbRenderBanner(D);
  const stocks = (D && D.ok !== false && !D.noData) ? (D.stocks || []) : [];
  if (!stocks.length){
    $('diebanKpi').innerHTML = ''; $('diebanBoardRow').innerHTML = ''; $('diebanFilterBar').innerHTML = '';
    STATE.diebanEntries = [];
    $('diebanHint').textContent = (D && (D.reason || (D.ok === false ? '数据源不可用' : ''))) || '';
    $('diebanTable').innerHTML = (D && D.ok === false)
      ? '<tr><td class="empty">数据源不可用：未取到名单（原因见底部状态栏）</td></tr>'
      : '<tr><td class="empty">当日无任何可用原始记录（无采集池行 / 无全市场逐股 / 无回撤池逐股；降级原因见底部状态栏）</td></tr>';
    return;
  }
  const pool = dbScopePool(stocks, STATE.diebanFilter);
  const negN = (D.negative && D.negative.count != null) ? D.negative.count : pool.length;
  const fm = D.fullMarket || {};
  $('diebanHint').textContent = `${D.date || ''} · ${D.intraday ? '盘中 ' + (D.slotTime || '') : '收盘 15:00'}`
    + ` · 池内 ${(D.pool || {}).rows} 只 · 负反馈 ${negN} 只`
    + (fm.rowsMissing ? ' · 全市场逐股缺（名单仅采集池口径）'
       : ` · 全市场逐股 ${fm.rowsCount ?? '--'} 行（${fm.rowsSourceLabel || '源未知'}）`)
    + (fm.countDisputed ? ' · ⚠️ 家数存疑（已剔出分位窗）' : '')
    + ' · 点击行查看口径与原始字段';
  dbRenderKpi(D);
  dbRenderBoards(D);
  dbRenderBar(pool);
  dbRenderRows();
}
function dbQ(v){ STATE.diebanFilter.q = v; dbRenderRows(); }
function dbSet(k, v){
  STATE.diebanFilter[k] = v;
  const stocks = (STATE.dieban || {}).stocks || [];
  let pool = dbScopePool(stocks, STATE.diebanFilter);
  if (STATE.diebanFilter.board && !pool.some(x => (x.board || '未分板块') === STATE.diebanFilter.board)){
    STATE.diebanFilter.board = '';
    pool = dbScopePool(stocks, STATE.diebanFilter);
  }
  dbRenderKpi(STATE.dieban || {});
  dbRenderBoards(STATE.dieban || {});
  dbRenderBar(pool);
  dbRenderRows();
}
function dbScope(v){
  const f = STATE.diebanFilter;
  f.scope = f.scope === v ? 'neg' : v;
  dbSet('scope', f.scope);
}
function dbBoard(v){ const f = STATE.diebanFilter; f.board = f.board === v ? '' : v; dbSet('board', f.board); }
function dbClear(){
  STATE.diebanFilter = { q: '', board: '', scope: 'neg', streak: '', draw: '' };
  renderDieban();
}
function setDiebanSort(key){
  const s = STATE.diebanSort;
  if (s.key === key) s.dir = -s.dir; else s.key = key, s.dir = key === 'pctChange' ? 1 : -1;
  dbRenderRows();
}
function dbDetailHtml(e){
  const s = e.doc || {};
  const num = v => (v == null || !isFinite(v)) ? null : +Number(v).toFixed(2);
  const derived = {
    '代码/名称': `${s.code || '--'} ${s.name || ''}`.trim(),
    '板块': s.board || '未分板块',
    '跌停判定': {
      '跌停（板块阈值线）': !!s.limitDown,
      '一字跌停（全天最高价=跌停价）': s.oneWordLimitDown == null ? null : !!s.oneWordLimitDown,
      '跌停价': num(s.limitDownPrice),
      '收盘/最新价': num(s.price),
    },
    '连续跌停': s.streak == null ? null : { '天数（含当日，逐日回溯）': s.streak,
      'EM 自报连跌天数': num(s.emStreakDays) },
    '封板信息': { '开板次数': num(s.openNum), '最后封板时间': s.lastSealTime || null },
    '回撤': {
      '触板后回撤%（THS 回撤池）': num(s.maxDrawdownPct),
      '日内回撤%（当日最高→最新）': num(s.intradayDrawdownPct),
    },
    '形态（游资复盘口径，日线近似）': s.shape == null ? null : {
      '形态类型': SHAPE_TYPE_CN[s.shape] || s.shape,
      '盘中最高涨幅%': num(s.highPct),
      '收盘位置（0=收最低 1=收最高）': num(s.closePos),
    },
    '涨跌与量能': {
      '涨跌幅%': num(s.pctChange),
      '近3日累计跌幅%': num(s.ret3d),
      '昨收': num(s.preClose),
      '最高/最低': [num(s.high), num(s.low)],
      '换手%': num(s.turnoverRate),
      '量比': num(s.volumeRatio),
    },
    '资金': {
      '主力净额（元）': num(s.mainNet),
      '主力净占比%': num(s.mainNetRatio),
      '成交额（元）': num(s.amount),
    },
    '数据来源': dbSrcTxt(s),
  };
  return `<div class="lg-card" onclick="event.stopPropagation()">
    <div class="lg-head"><div class="lg-title">📉 ${esc(e.label)}</div>
      <span class="lg-asof">${dbTypeBadges(s)} · 来源 ${esc(dbSrcTxt(s))}</span>
      <div class="lg-toggle"><button onclick="lgCopy('die', 'doc', event)">⧉ 复制读口行</button></div></div>
    <div class="lg-panels" style="margin-top:10px">
      <div class="lg-panel"><div class="lg-phead"><b>口径与读数</b><span class="st">派生字段（null=不可算，不补 0）</span></div>
        <div class="lg-tree">${treeHtml(derived, '')}</div></div>
      <div class="lg-panel"><div class="lg-phead"><b>读口行 JSON</b><span class="st">GET /api/hotlist-jev/dieban-review</span></div>
        <div class="lg-tree">${treeHtml(s, '')}</div></div>
    </div>
    <div class="lg-foot"><span><span class="k">跌停判定</span> <code>按交易所涨跌停价格规则</code></span>
      <span><span class="k">回撤</span> <code>最高价 → 最新价</code></span>
      <span><span class="k">全市场逐股</span> <code>market_daily_limit_down_stocks（EM &gt; 快照 &gt; 本地日线，逐行标 source）</code></span></div>
  </div>`;
}

// ---- 上涨复盘：上涨名单（涨幅>5% 未涨停/触板未封/连涨） ----
// 个股明细=全市场逐股（本地日线重算，涨幅>5% 且收盘未封，价格闸 0.005 元）∪采集池快照
// 全市场口径无外呼；盘后首次读触发一次本地日线懒加载（1 次/日）
// 触板未封=盘中 high≈涨停价（±0.005）且收盘未封；缺高低价→'--'
// 连涨=逐日回溯全市场上涨集合（10 交易日）；不可算 '--'
// 主力净额仅采集池行带；KPI 只统计池内并显式披露
const RS_SCOPE_CN = { neg: '上涨名单全部', rise: '涨幅>5%未涨停', strong: '涨幅>7%', streak: '连涨≥2',
                     touch: '触板未封', up: '池内上涨', all: '全部个股' };
const RS_SCOPE_PRED = {
  neg: s => !!(s.rise || s.touchedLimitUp),
  rise: s => !!s.rise,
  strong: s => !!s.strong,
  streak: s => (s.streak || 0) >= 2,
  touch: s => !!s.touchedLimitUp,
  // 「池内上涨」限定采集池来源（与 KPI 池口径一致）
  up: s => s.pctChange != null && s.pctChange > 0 && (s.sources || []).includes('pool'),
  all: () => true,
};
const rsScopePool = (stocks, f) => (stocks || []).filter(RS_SCOPE_PRED[f.scope] || RS_SCOPE_PRED.neg);
function rsMatches(s, f){
  if (f.q){ const q = f.q.toLowerCase();
    if (!String(s.code || '').toLowerCase().includes(q) && !String(s.name || '').toLowerCase().includes(q)) return false; }
  if (f.board && (s.board || '未分板块') !== f.board) return false;
  if (f.streak && (s.streak || 0) < Number(f.streak)) return false;
  return true;
}
// 封涨停股不入名单，仅「全部个股」范围标灰
// 跌向形态绿/炸板黄/强势红/兜底灰
const SHAPE_TYPE_CN = { big_face: '大面', zha_ban: '炸板', fade: '冲高回落', high_close: '强势',
                       tail_dive: '尾盘跳水', up: '上涨', down: '下跌', flat: '平盘' };
const SHAPE_TYPE_CLS = { big_face: 'b-green', zha_ban: 'b-amber', fade: 'b-green', high_close: 'b-red',
                        tail_dive: 'b-green', up: 'b-gray', down: 'b-gray', flat: 'b-gray' };
function rsTypeBadges(s){
  const out = [];
  if (s.strong) out.push(`<span class="badge b-red">大涨</span>`);
  if ((s.streak || 0) >= 2) out.push(`<span class="badge b-red">连涨${s.streak}</span>`);
  if (s.shape) out.push(`<span class="badge ${SHAPE_TYPE_CLS[s.shape]}" title="游资复盘形态（按日内振幅近似判断）">${SHAPE_TYPE_CN[s.shape]}</span>`);
  else if (s.sealedLimitUp) out.push(`<span class="badge b-gray">涨停（不入名单）</span>`);
  return out.length ? out.join(' ') : '<span class="badge b-gray">-</span>';
}
const rsSrcTxt = s => (s.sources || []).map(x => x === 'pool' ? '采集池快照'
  : x === 'full_market' ? '全市场日线' : x).join(' + ') || '-';
function rsEntryOf(s, i){
  return { key: String(s.code || ('rs:' + i)), kind: 'rise',
    label: (s.name || s.code || '?') + ' ' + (s.code || ''), doc: s };
}
function rsRenderBanner(D){
  const tag = '[上涨复盘] ';
  if (!D || D.ok === false){
    if (window.sbLog) sbLog('error', tag + ((D && D.reason) || '未知原因'));
    return;
  }
  const msgs = [];
  const DEG_CN = { snapshot_frame: '当日无 half_hour 快照帧', snapshot_stock_rows: '该槽无采集池行',
    full_market_rise: '全市场上涨逐股文档缺（未回填 / 当日未到 15:05 截点 / 日线覆盖不足；名单仅采集池口径）',
    streak_lookback: '连涨回溯窗内缺 15:00 采集池行 → 连涨天数可能被截断（缺几日已在 reason 标注）',
    rise_history: '上涨家数分位窗内缺逐日文档（缺几日已在 reason 标注）',
    ret3d: '历史不足，近3日涨幅不可算' };
  for (const d of (D.degraded || [])) msgs.push(DEG_CN[d.scope] || `${d.scope}: ${d.reason}`);
  if (D.noData) msgs.push(D.reason || '当日无可用记录');
  if (msgs.length && window.sbLog) sbLog('warn', tag + msgs.join(' ｜ '));
}
function rsRenderKpi(D){
  const p = D.pool || {}, fr = D.fullRise || {}, pos = D.positive || {};
  const big = (D.stats || {}).biggestGain || {};
  const stocks = D.stocks || [];
  const f = STATE.riseFilter;
  const fx = v => (v == null || !isFinite(v)) ? '--' : String(v);
  const num = (v, d) => v == null ? '--' : (isFinite(v) ? Number(v).toFixed(d == null ? 2 : d) : '--');
  const card = (k, v, sub) => `<div class="kpi"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${sub}</div></div>`;
  const clickable = (k, v, sub, scope, title) => `<div class="kpi click${f.scope === scope ? ' on' : ''}"
    title="点击筛选：${esc(title || k)}" onclick="rsScope('${scope}')"><div class="k">${k}</div>
    <div class="v">${v}</div><div class="s">${sub}</div></div>`;
  const pctTxt = fr.percentile == null ? '分位不可算'
    : `${fr.percentile >= 0.8 ? '极高' : fr.percentile >= 0.6 ? '偏高' : fr.percentile <= 0.2 ? '极低' : fr.percentile <= 0.4 ? '偏低' : '中性'} ${Math.round(fr.percentile * 100)} 分位（${fr.historyDays || 0} 日同源）`;
  const rowsTxt = fr.rowsMissing ? '逐股明细缺 · 名单仅采集池口径'
    : fr.rowsCount != null ? `逐股 ${fr.rowsCount} 行 · ${esc(fr.rowsSourceLabel || '源未知')}`
    : '逐股明细缺';
  const countTitle = fr.fullMarketScope ? '上涨家数（全市场 >5% 未涨停）' : '上涨家数（范围未知）';
  const countSub = `${rowsTxt} · 池内 ${fx(p.rise)} · ${esc(pctTxt)}`;
  const touchAll = stocks.filter(s => s.touchedLimitUp).length;
  const strongAll = stocks.filter(s => s.strong).length;
  const top = pos.netInflowTop || null;
  $('riseKpi').innerHTML =
    clickable(countTitle, fr.count != null ? fx(fr.count) : fx(p.rise), countSub, 'rise')
    + clickable('连涨≥2 天', fx(p.streak2), `最长 ${fx(p.maxStreak)} 天${p.maxStreakName ? ' · ' + esc(p.maxStreakName) : ''}（回溯 ${((D.stats || {}).streakLookback ?? '--')} 日：全市场逐股文档 ${((D.stats || {}).streakDays || {}).riseDocs ?? '--'} 日，槽覆盖 ${((D.stats || {}).streakDays || {}).slotDays ?? '--'}/${((D.stats || {}).streakDays || {}).priorDays ?? '--'}）`, 'streak')
    + clickable('触板未封', fx(touchAll), `盘中 high≈涨停价且收盘未封 · 池内 ${fx(p.touch)} 只`, 'touch')
    + clickable('涨幅>7%', fx(strongAll), `池内 ${fx(p.strong)} 只（名单基线 >5%）`, 'strong')
    + clickable('池内上涨', fx(p.up), `池内涨跌比 ${fx(p.ratio)}（跌 ${fx(p.down)} / 平 ${fx(p.flat)} / 池 ${fx(p.rows)} 只）`, 'up')
    + card('涨幅最高', big.name ? `<span style="color:${pctColor(big.pctChange)}">${esc(big.name)}</span> ${num(big.pctChange)}%`
        : '--', [big.board ? esc(big.board) : '', (big.sources || []).includes('pool') ? '' :
        `（来源：${esc((big.sources || []).join('+'))}）`].filter(Boolean).join('')
        || '当日名单内最高')
    + card('主力净流入（池内）', pos.netInflowTotal == null ? '--'
        : `<span style="color:${moneyColor(pos.netInflowTotal)}">${fmtYi(pos.netInflowTotal)} 亿</span>`,
        top ? `最大流入 ${esc(top.name || top.code)} <span style="color:${moneyColor(top.mainNet)}">${fmtYi(top.mainNet)} 亿</span>` : '全市场日线行无资金字段（仅池内）');
}
function rsRenderBoards(D){
  const top = ((D.positive || {}).topBoards) || [];
  const f = STATE.riseFilter;
  $('riseBoardRow').innerHTML = '<span class="k">板块分布</span>'
    + (top.length ? top.map(b => `<span class="chip${f.board === b.board ? ' on' : ''}"
        title="点击筛选该板块" onclick="rsBoard('${js(b.board)}')">${esc(b.board)} ${b.count}</span>`).join('')
      : '<span class="chip plain">无上涨股</span>');
}
function rsSel(label, key, opts){
  const cur = STATE.riseFilter[key];
  return `<select title="${esc(label)}筛选" onchange="rsSet('${key}', this.value)">`
    + [['', label + ' · 全部']].concat(opts).map(([v, t]) =>
        `<option value="${esc(v)}"${cur === v ? ' selected' : ''}>${esc(t)}</option>`).join('') + '</select>';
}
function rsRenderBar(pool){
  const bar = $('riseFilterBar');
  const ae = document.activeElement;
  if (ae && bar.contains(ae) && (ae.tagName === 'INPUT' || ae.tagName === 'SELECT')) return;
  const dist = {};
  for (const s of pool){ const b = s.board || '未分板块'; dist[b] = (dist[b] || 0) + 1; }
  const boards = Object.entries(dist).sort((a, b) => b[1] - a[1]).map(([v]) => [v, v]);
  $('riseFilterBar').innerHTML =
    rsSel('范围', 'scope', Object.entries(RS_SCOPE_CN))
    + `<input class="lf-q" placeholder="搜代码 / 名称…" value="${esc(STATE.riseFilter.q)}" oninput="rsQ(this.value)">`
    + rsSel('板块', 'board', boards)
    + rsSel('连涨', 'streak', [['2', '≥2 天'], ['3', '≥3 天']])
    + `<button onclick="rsClear()">清除筛选</button>`
    + `<span class="cnt" id="riseCnt"></span>`;
}
function rsRenderRows(){
  const D = STATE.rise || {};
  const stocks = D.stocks || [], f = STATE.riseFilter, ui = STATE.riseUi;
  const pool = rsScopePool(stocks, f);
  const filtered = pool.filter(s => rsMatches(s, f));
  const ds = STATE.riseSort;
  const rkv = { code: x => x.code || '', name: x => x.name || '',
    pctChange: x => x.pctChange == null ? -99 : x.pctChange,
    streak: x => x.streak || 0,
    ret3d: x => x.ret3d == null ? -999 : x.ret3d,
    amplitudePct: x => x.amplitudePct == null ? -1 : x.amplitudePct,
    turnoverRate: x => x.turnoverRate == null ? -1 : x.turnoverRate,
    volumeRatio: x => x.volumeRatio == null ? -1 : x.volumeRatio,
    mainNet: x => x.mainNet == null ? 0 : x.mainNet };
  filtered.sort((a, b) => { const va = rkv[ds.key](a), vb = rkv[ds.key](b);
    return (va < vb ? -1 : va > vb ? 1 : 0) * ds.dir; });
  STATE.riseEntries = filtered.map(rsEntryOf);
  const cnt = $('riseCnt');
  if (cnt) cnt.textContent = `${filtered.length} / ${stocks.length} 只`;
  const ampCell = s => s.amplitudePct != null
    ? `<span class="num" title="振幅＝(最高−最低)÷昨收">${s.amplitudePct.toFixed(2)}%</span>` : '-';
  const netCell = s => s.mainNet == null ? '-'
    : `<span class="num" style="color:${moneyColor(s.mainNet)}">${fmtYi(s.mainNet)}</span>`;
  const rows = filtered.map((s, i) => {
    const entry = STATE.riseEntries[i];
    const open = ui.openKey === entry.key;
    return `<tr class="lg-row${open ? ' open' : ''}" onclick="lgRow('rise', '${js(entry.key)}')">
      <td><span class="lg-caret">▶</span>${esc(s.code || '')}</td><td>${esc(s.name || '')}</td>
      <td${!s.board ? ` title="${(((STATE.rise || {}).jiuyanBoard || {}).nodes) ? '板块库未收录 · 未分板块' : '板块库未加载 · 未分板块'}"` : ''}>${esc(s.board || '未分板块')}</td><td style="font-size:12px">${rsTypeBadges(s)}</td>
      <td class="num" style="color:${pctColor(s.pctChange)}">${fmtPctChg(s.pctChange)}</td>
      <td>${s.streak ? `<span class="num">${s.streak} 天</span>` : '-'}</td>
      <td class="num" style="color:${pctColor(s.ret3d)}">${fmtPctChg(s.ret3d)}</td><td>${ampCell(s)}</td>
      <td class="num">${s.turnoverRate == null ? '-' : s.turnoverRate.toFixed(2) + '%'}</td>
      <td class="num">${s.volumeRatio == null ? '-' : s.volumeRatio.toFixed(2)}</td>
      <td>${netCell(s)}</td><td style="font-size:12px;color:var(--muted2)">${esc(rsSrcTxt(s))}</td></tr>`
      + (open ? `<tr class="lg-detail"><td colspan="12">${detailHtml(entry, 'rise')}</td></tr>` : '');
  }).join('');
  const th = (label, key) => `<th class="sortable" onclick="setRiseSort('${key}')">${label}${sortMark(ds, key)}</th>`;
  $('riseTable').innerHTML = `<tr>${th('代码', 'code')}<th>名称</th><th>板块</th><th>类型</th>${th('涨幅', 'pctChange')}${th('连涨', 'streak')}${th('近3日', 'ret3d')}${th('振幅', 'amplitudePct')}${th('换手', 'turnoverRate')}${th('量比', 'volumeRatio')}${th('主力净额(亿)', 'mainNet')}<th>来源</th></tr>`
    + (rows || `<tr><td colspan="12" class="empty">无匹配个股（调整筛选条件）</td></tr>`);
}
function renderRise(){
  const D = STATE.rise || {};
  rsRenderBanner(D);
  const stocks = (D && D.ok !== false && !D.noData) ? (D.stocks || []) : [];
  if (!stocks.length){
    $('riseKpi').innerHTML = ''; $('riseBoardRow').innerHTML = ''; $('riseFilterBar').innerHTML = '';
    STATE.riseEntries = [];
    $('riseHint').textContent = (D && (D.reason || (D.ok === false ? '数据源不可用' : ''))) || '';
    // ok=false 与 noData 语义不同，读失败不得谎称无上涨
    $('riseTable').innerHTML = (D && D.ok === false)
      ? '<tr><td class="empty">数据源不可用：未取到名单（原因见底部状态栏）</td></tr>'
      : '<tr><td class="empty">当日无任何可用原始记录（无采集池行 / 无全市场逐股文档；降级原因见底部状态栏）</td></tr>';
    return;
  }
  const pool = rsScopePool(stocks, STATE.riseFilter);
  const posN = (D.positive && D.positive.count != null) ? D.positive.count : pool.length;
  const fr = D.fullRise || {};
  $('riseHint').textContent = `${D.date || ''} · ${D.intraday ? '盘中 ' + (D.slotTime || '') : '收盘 15:00'}`
    + ` · 池内 ${(D.pool || {}).rows} 只 · 上涨名单 ${posN} 只`
    + (fr.rowsMissing ? ' · 全市场逐股缺（名单仅采集池口径）'
       : ` · 全市场逐股 ${fr.rowsCount ?? '--'} 行（${fr.rowsSourceLabel || '源未知'}）`)
    + ' · 点击行查看口径与原始字段';
  rsRenderKpi(D);
  rsRenderBoards(D);
  rsRenderBar(pool);
  rsRenderRows();
}
function rsQ(v){ STATE.riseFilter.q = v; rsRenderRows(); }
function rsSet(k, v){
  STATE.riseFilter[k] = v;
  const stocks = (STATE.rise || {}).stocks || [];
  let pool = rsScopePool(stocks, STATE.riseFilter);
  if (STATE.riseFilter.board && !pool.some(x => (x.board || '未分板块') === STATE.riseFilter.board)){
    STATE.riseFilter.board = '';
    pool = rsScopePool(stocks, STATE.riseFilter);
  }
  rsRenderKpi(STATE.rise || {});
  rsRenderBoards(STATE.rise || {});
  rsRenderBar(pool);
  rsRenderRows();
}
function rsScope(v){
  const f = STATE.riseFilter;
  f.scope = f.scope === v ? 'neg' : v;
  rsSet('scope', f.scope);
}
function rsBoard(v){ const f = STATE.riseFilter; f.board = f.board === v ? '' : v; rsSet('board', f.board); }
function rsClear(){
  STATE.riseFilter = { q: '', board: '', scope: 'neg', streak: '' };
  renderRise();
}
function setRiseSort(key){
  const s = STATE.riseSort;
  if (s.key === key) s.dir = -s.dir; else s.key = key, s.dir = -1;
  rsRenderRows();
}
function rsDetailHtml(e){
  const s = e.doc || {};
  const num = v => (v == null || !isFinite(v)) ? null : +Number(v).toFixed(2);
  const derived = {
    '代码/名称': `${s.code || '--'} ${s.name || ''}`.trim(),
    '板块': s.board || '未分板块',
    '上涨判定': {
      '涨幅>5% 且未封涨停': !!s.rise,
      '收盘封涨停（不入名单）': s.sealedLimitUp == null ? null : !!s.sealedLimitUp,
      '触板未封（盘中 high≈涨停价）': s.touchedLimitUp == null ? null : !!s.touchedLimitUp,
      '涨停价': num(s.limitUpPrice),
      '收盘/最新价': num(s.price),
    },
    '连涨': s.streak == null ? null : { '天数（含当日，逐日回溯全市场上涨集合）': s.streak },
    '形态（游资复盘口径，日线近似）': s.shape == null ? null : {
      '形态类型': SHAPE_TYPE_CN[s.shape] || s.shape,
      '盘中最高涨幅%': num(s.highPct),
      '收盘位置（0=收最低 1=收最高）': num(s.closePos),
    },
    '涨跌与量能': {
      '涨跌幅%': num(s.pctChange),
      '近3日累计涨幅%': num(s.ret3d),
      '振幅%': num(s.amplitudePct),
      '昨收': num(s.preClose),
      '最高/最低': [num(s.high), num(s.low)],
      '换手%': num(s.turnoverRate),
      '量比': num(s.volumeRatio),
    },
    '资金': {
      '主力净额（元）': num(s.mainNet),
      '主力净占比%': num(s.mainNetRatio),
      '成交额（元）': num(s.amount),
    },
    '数据来源': rsSrcTxt(s),
  };
  return `<div class="lg-card" onclick="event.stopPropagation()">
    <div class="lg-head"><div class="lg-title">📈 ${esc(e.label)}</div>
      <span class="lg-asof">${rsTypeBadges(s)} · 来源 ${esc(rsSrcTxt(s))}</span>
      <div class="lg-toggle"><button onclick="lgCopy('rise', 'doc', event)">⧉ 复制读口行</button></div></div>
    <div class="lg-panels" style="margin-top:10px">
      <div class="lg-panel"><div class="lg-phead"><b>口径与读数</b><span class="st">派生字段（null=不可算，不补 0）</span></div>
        <div class="lg-tree">${treeHtml(derived, '')}</div></div>
      <div class="lg-panel"><div class="lg-phead"><b>读口行 JSON</b><span class="st">GET /api/hotlist-jev/rise-review</span></div>
        <div class="lg-tree">${treeHtml(s, '')}</div></div>
    </div>
    <div class="lg-foot"><span><span class="k">上涨判定</span> <code>涨幅>5% 且未封板</code></span>
      <span><span class="k">全市场逐股</span> <code>market_daily_rise_stocks（本地通达信日线重算，一天一文档）</code></span>
      <span><span class="k">采集池</span> <code>snapshot_stock_rows 15:00 half_hour</code></span></div>
  </div>`;
}

// slot/eod 存 questionsRaw+responseRaw(envelope)；relay 成功路径只存解析结果
