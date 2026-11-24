const AL_CHOICE_CN = { high_ge65: '高', mid_45_65: '中', low_25_45: '低',
                       verylow_lt25: '极低', insufficient: '证据不足' };
const AL_CHOICE_RANGE = { high_ge65: '≥65%', mid_45_65: '45-65%', low_25_45: '25-45%',
                          verylow_lt25: '<25%' };
const AL_HARD_CN = { hard_fact: '硬催化', sector_story: '板块叙事', soft_meme: '软催化',
                     insufficient: '证据不足' };
const AL_HARD_BADGE = { hard_fact: 'b-red', sector_story: 'b-amber', soft_meme: 'b-blue',
                        insufficient: 'b-gray' };
const AL_SEAT_CN = { core_seat: '稳固', contested_seat: '被挑战', relay_seat: '接力位',
                     insufficient: '证据不足' };
const AL_SEAT_BADGE = { core_seat: 'b-red', contested_seat: 'b-amber', relay_seat: 'b-blue',
                        insufficient: 'b-gray' };
const AL_DEPTH_CN = { igniting: '启动期', fermenting: '发酵期', climax: '高潮期',
                      ebbing: '退潮期', insufficient: '证据不足' };
const AL_DEPTH_BADGE = { igniting: 'b-blue', fermenting: 'b-amber', climax: 'b-red',
                         ebbing: 'b-gray', insufficient: 'b-gray' };
const AL_CONT_CN = { strong_extend: '强延续', weak_extend: '弱延续', ending: '临近结束',
                     insufficient: '证据不足' };
const AL_CONT_BADGE = { strong_extend: 'b-red', weak_extend: 'b-amber', ending: 'b-blue',
                        insufficient: 'b-gray' };
const AL_MIDPOINTS = { high_ge65: 0.75, mid_45_65: 0.55, low_25_45: 0.35, verylow_lt25: 0.125 };
function alRows(){
  const all = (STATE.alData && STATE.alData.rows) || [];
  return all.filter(r => !r.labelMissing);
}
function alKey(r){ return (r.tradingDate || '') + ':' + (r.code || ''); }
function alProb(row){
  const p = row.probabilities || {};
  const parts = Object.entries(AL_MIDPOINTS).map(kv => [Number(p[kv[0]] || 0), kv[1]]);
  const total = parts.reduce((a, kv) => a + kv[0], 0);
  if (total <= 0.0001) return { text: '-', val: null };
  const est = parts.reduce((a, kv) => a + kv[0] * kv[1], 0) / total;
  return { text: Math.round(est * 100) + '%', val: est };
}
// 涨幅格式化：缺位/非有限→'-'
function alPctTxt(v){
  const n = typeof v === 'number' ? v : parseFloat(v);
  if (v == null || !isFinite(n)) return '-';
  return (n > 0 ? '+' : '') + n.toFixed(2) + '%';
}
function alConfTip(r, key){
  if (r.gate && r.gate.applied && (r.gate.forcedKeys || []).includes(key))
    return '证据不足：该题由规则直接判定（非模型置信）';
  const a = { auction_leader_seal_today: r.choiceConfidence,
              leader_catalyst_hardness: r.leaderCatalystHardnessConfidence,
              auction_seat_durability: r.auctionSeatDurabilityConfidence }[key];
  if (a == null || typeof a !== 'number' || !isFinite(a)) return '';
  const p = Math.round(a * 100);
  return '模型置信度 P' + p + (a < 0.35 ? '（两可，勿当结论）' : a < 0.6 ? '（存疑）' : '');
}
function alOutcomeKey(row){
  if (row.outcomeSealedToday === null || row.outcomeSealedToday === undefined) return 'pending';
  return row.outcomeSealedToday ? 'sealed' : 'broken';
}
function alMatches(row, f){
  if (f.board && (row.board || '未归属') !== f.board) return false;
  if (f.choice && (row.choice || '') !== f.choice) return false;
  if (f.hard && (row.leaderCatalystHardness || '') !== f.hard) return false;
  if (f.seat && (row.auctionSeatDurability || '') !== f.seat) return false;
  if (f.outcome && alOutcomeKey(row) !== f.outcome) return false;
  if (f.q){
    const q = f.q.toLowerCase();
    const hay = String(row.code || '') + String(row.name || '') + String(row.board || '');
    if (!hay.toLowerCase().includes(q)) return false;
  }
  return true;
}
function alFiltered(){ return alRows().filter(r => alMatches(r, STATE.alUi)); }
function alSorted(list){
  const st = STATE.alSort;
  const kv = { date: r => r.tradingDate || '', code: r => r.code || '', name: r => r.name || '',
    board: r => r.board || '', pct: r => r.auctionPct == null ? -999 : r.auctionPct,
    rpct: r => r.realtimePct == null ? -999 : r.realtimePct,
    prob: r => alProb(r).val };
  if (!kv[st.key]) return list;
  const nullLast = st.key === 'prob';
  return list.slice().sort((a, b) => { const va = kv[st.key](a), vb = kv[st.key](b);
    if (nullLast){ const ma = va == null, mb = vb == null;
      if (ma && mb) return 0; if (ma) return 1; if (mb) return -1; }
    return (va < vb ? -1 : va > vb ? 1 : 0) * st.dir; });
}
function alSet(key, value){ STATE.alUi[key] = value;
  if (key !== 'page') STATE.alUi.page = 1; alRefresh(); }
function alBoard(name){ STATE.alUi.board = (STATE.alUi.board === name ? '' : name);
  STATE.alUi.page = 1; alRefresh(); }
function alPage(v){ STATE.alUi.page = v; alRefresh(); }
function alSortBy(key){
  const st = STATE.alSort;
  if (st.key === key) st.dir = -st.dir;
  else { st.key = key; st.dir = (key === 'code' || key === 'name' || key === 'board') ? 1 : -1; }
  STATE.alUi.page = 1; alRefresh();
}
function alClear(){
  STATE.alUi = { q: '', board: '', choice: '', outcome: '', hard: '', seat: '',
                 openKey: null, page: 1, mode: STATE.alUi.mode, q1: '', q2: '' };
  alRefresh();
}
function alQ(v){ STATE.alUi.q = v; STATE.alUi.page = 1; alRenderRows(); }
let _alSeq = 0;
function alRangeKey(){
  const rg = STATE.relayRange || { start: null, end: null };
  return (rg.start || '') + '~' + (rg.end || '');
}
async function alFetch(){
  if (!STATE.series || !STATE.series.length) return;
  const seq = ++_alSeq;
  if (!STATE.relayRange) rangedSeries();
  const rg = STATE.relayRange || { start: null, end: null };
  const qs = [];
  if (rg.start) qs.push('start=' + encodeURIComponent(rg.start));
  if (rg.end) qs.push('end=' + encodeURIComponent(rg.end));
  const key = alRangeKey();
  const bg = STATE.alData && STATE.alData.rangeKey === key && (STATE.alData.rows || []).length > 0;
  STATE.alData = { loading: !bg, error: null, rangeKey: key,
                   doc: bg ? STATE.alData.doc : null, rows: STATE.alData.rows || [] };
  alRefresh();
  try {
    const doc = await jget('/api/hotlist-jev/auction-leaders' + (qs.length ? '?' + qs.join('&') : ''));
    if (seq !== _alSeq) return;
    STATE.alData = { loading: false, rangeKey: key,
                     error: (doc && doc.ok === false) ? (doc.reason || '读库降级') : null,
                     doc: doc, rows: (doc && doc.leaders) || [] };
  } catch (e) {
    if (seq !== _alSeq) return;
    if (bg){
      STATE.alData = { loading: false, rangeKey: key, error: 'auction_leaders_read_failed: '
        + (e && e.message ? e.message : e), doc: STATE.alData.doc, rows: STATE.alData.rows };
    } else {
      STATE.alData = { loading: false, rangeKey: key, error: 'auction_leaders_read_failed: '
        + (e && e.message ? e.message : e), doc: null, rows: [] };
    }
  }
  alRefresh();
}
function alRefresh(){ alRenderRegime(); alRenderBanner(); alRenderBoards(); alRenderBar(); alRenderRows(); }
function alRenderRegime(){
  // 日级终值档 nf.marketRegimeDaily，取区间内最新有档日
  const el = $('alRegimeRow'); if (!el) return;
  const map = (STATE.alData && STATE.alData.doc && STATE.alData.doc.nodeFilter
    && STATE.alData.doc.nodeFilter.marketRegimeDaily) || null;
  if (!map || !Object.keys(map).length){
    const err = (STATE.alData && STATE.alData.doc && STATE.alData.doc.nodeFilter
      && STATE.alData.doc.nodeFilter.marketRegimeError) || null;
    el.innerHTML = err ? '<span class="k">退潮温度计</span><span class="chip" title="'
      + '退潮温度计数据暂不可用">数据缺失</span>' : '';
    return;
  }
  const date = Object.keys(map).sort().pop();
  const d = map[date] || {};
  const parts = ['<span class="k">退潮温度计[' + (date || '').slice(5) + '·日档终值]</span>'];
  const st = d.state || 'absent';
  if (st !== 'ok'){
    parts.push('<span class="chip" title="' + esc(String(d.note || '数据暂不可用'))
      + '">' + esc(st === 'pending_terminal' ? '终值未到·基础块缺席' : st) + '</span>');
  } else {
    const b = d.base || {};
    const f = v => (v == null ? '-' : (typeof v === 'number'
      ? (Number.isInteger(v) ? String(v) : v.toFixed(2)) : v));
    const oc = d.outcome && d.outcome.state === 'ok' ? d.outcome : null;
    parts.push(
      '<span class="chip" title="当日曾涨停家数">曾涨停 ' + f(b.everSealedN) + '</span>'
      + '<span class="chip" title="锁死型占曾涨停比例">lock ' + (b.lockShare != null ? (b.lockShare * 100).toFixed(1) + '%' : '-') + '</span>'
      + '<span class="chip" title="纯排单占比（曾涨停但竞价无成交，退潮日升高）">纯排单 ' + (b.pureOrderShare != null ? (b.pureOrderShare * 100).toFixed(1) + '%' : '-') + '</span>'
      + '<span class="chip" title="撤单幅度 P75（%）">撤幅P75 ' + f(b.ddP75) + '</span>'
      + '<span class="chip" title="竞价换手中位数（%）">换手中位 ' + f(b.jjTurnoverMedian) + '</span>'
      + '<span class="chip" title="封单过薄预警家数">守卫 ' + f(b.guardHitsTotal) + '</span>'
      + '<span class="chip" title="锁死型全窗最大回撤">lockMdd ' + f(b.lockMddMax) + '</span>'
      + (oc ? '<span class="chip" title="承接型当日回封存活率（样本 ' + (oc.absorbN || 0) + ' 只）">absorb存活 '
        + (oc.absorbSurvivalRate != null ? (oc.absorbSurvivalRate * 100).toFixed(0) + '%' : '-') + '</span>'
        : ''));
  }
  el.innerHTML = parts.join(' ');
}
function alRenderBanner(){
  leaderStatusNotice('[竞价龙头] ', STATE.alData,
    '区间内无竞价龙头投喂记录（09:26 槽位未跑 / 当日推送缺席，或区间早于投产日 2026-11-13）', '_alSbKey');
}
function alRenderBoards(){
  const el = $('alBoardRow'); if (!el) return;
  const f = STATE.alUi;
  const pool = alRows().filter(r => alMatches(r, Object.assign({}, f, { board: '' })));
  const dist = {};
  for (const r of pool){ const b = r.board || '未归属'; dist[b] = (dist[b] || 0) + 1; }
  const arr = Object.entries(dist).sort((a, b) => b[1] - a[1]);
  const top = arr.slice(0, 10), rest = arr.length - top.length;
  el.innerHTML = '<span class="k">板块分布</span>'
    + top.map(kv => '<span class="chip' + (f.board === kv[0] ? ' on' : '')
        + '" title="点击筛选该板块" onclick="alBoard(' + JSON.stringify(kv[0]).replace(/"/g, '&quot;')
        + ')">' + esc(kv[0]) + ' ' + kv[1] + '</span>').join('')
    + (rest > 0 ? '<span class="chip plain">其他 ' + rest + ' 类</span>' : '');
}
function alSel(label, key, opts){
  const cur = STATE.alUi[key];
  const list = [['', label + ' · 全部']].concat(opts);
  return '<select title="' + esc(label) + '筛选" onchange="alSet(\'' + key + '\', this.value)">'
    + list.map(kv => '<option value="' + esc(kv[0]) + '"' + (cur === kv[0] ? ' selected' : '')
      + '>' + esc(kv[1]) + '</option>').join('') + '</select>';
}
function alRenderBar(){
  const bar = $('alFilterBar'); if (!bar) return;
  const ae = document.activeElement;
  if (ae && bar.contains(ae) && (ae.tagName === 'INPUT' || ae.tagName === 'SELECT')) return;
  const rows = alRows();
  if (!rows.length){ bar.innerHTML = ''; return; }
  const boards = Array.from(new Set(rows.map(r => r.board || '未归属')))
    .sort((a, b) => a.localeCompare(b)).map(v => [v, v]);
  bar.innerHTML =
    '<input class="lf-q" placeholder="搜代码 / 名称 / 板块…" value="' + esc(STATE.alUi.q)
      + '" oninput="alQ(this.value)">'
    + alSel('板块', 'board', boards)
    + alSel('档位', 'choice', Object.entries(AL_CHOICE_CN))
    + alSel('催化', 'hard', Object.entries(AL_HARD_CN))
    + alSel('身位', 'seat', Object.entries(AL_SEAT_CN))
    + alSel('结局', 'outcome', [['sealed', '当日封板'], ['broken', '未封'], ['pending', '待结算']])
    + '<button onclick="alClear()">清除筛选</button>'
    + alCaliberChip()
    + '<span id="alPagerHost" style="margin-left:auto;display:inline-flex;align-items:center;gap:10px"></span>';
}
function alCaliberChip(){
  const sel = (STATE.alData && STATE.alData.doc && STATE.alData.doc.selection) || null;
  if (!sel || !sel.caliber) return '';
  const g = sel.terminalGate || {};
  if (sel.caliber === 'terminal'){
    return '<span class="chip" title="09:25 撮合公布值已齐（覆盖 ' + (g.coveredN || 0) + ' 只，缺 ' + (g.absentN || 0) + ' 只）">终值口径</span>';
  }
  return '<span class="chip" title="09:25 撮合公布值未到（缺 ' + (g.absentN || 0) + ' 只），按竞价过程观测出榜">过程口径·终值未到 ' + (g.absentN || 0) + ' 只缺席</span>';
}
function alRenderRows(){
  const el = $('alTable'); if (!el) return;
  const d = STATE.alData || {};
  const f = STATE.alUi;
  if (d.loading && !(d.rows || []).length){
    el.innerHTML = '<tr><td class="empty">竞价龙头投喂加载中…</td></tr>';
    const ph0 = $('alPagerHost'); if (ph0) ph0.innerHTML = ''; return;
  }
  if (d.error && !(d.rows || []).length){
    el.innerHTML = '<tr><td class="empty">数据加载失败（并非区间内没有记录）</td></tr>';
    const ph1 = $('alPagerHost'); if (ph1) ph1.innerHTML = ''; return;
  }
  const doc = d.doc || {};
  if (doc.no_data){
    el.innerHTML = '<tr><td class="empty">'
      + esc((STATE.relayRange || {}).start || '最早') + ' ~ '
      + esc((STATE.relayRange || {}).end || '最新')
      + ' 无竞价龙头判定记录（当日 09:26 任务未运行 / 推送缺席，或区间早于功能上线）</td></tr>';
    const ph2 = $('alPagerHost'); if (ph2) ph2.innerHTML = ''; return;
  }
  const rows = alSorted(alFiltered());
  const pg = relayPageSlice(rows, f.page);
  f.page = pg.page;
  const th = (label, key) => '<th class="sortable" onclick="alSortBy(\'' + key + '\')">'
    + esc(label) + sortMark(STATE.alSort, key) + '</th>';
  el.innerHTML = '<tr>' + th('日期', 'date') + th('代码', 'code') + th('名称', 'name')
    + th('板块', 'board') + th('竞价涨幅', 'pct') + th('实时涨幅', 'rpct')
    + th('封板概率', 'prob') + '<th>档位</th><th>催化</th><th>身位</th>'
    + '<th>题材深度</th><th>延续性</th><th title="事件/新闻/题材证据与监管风险徽章（昨收盘数据；悬停看明细）">事件</th><th>结局</th></tr>'
    + (pg.rows.length ? pg.rows.map(r => alRowHtml(r, f)).join('')
      : '<tr><td class="empty" colspan="14">无匹配竞价龙头（调整区间或筛选条件）</td></tr>');
  const ph = $('alPagerHost'); if (ph) ph.innerHTML = alPager(pg.page, pg.total);
  regEnsureDates(pg.rows.map(r => (r.corpusState || {}).prevDate), alRenderRows);
}
function alPager(page, total){
  const nav = total > 1
    ? '<button onclick="alPage(' + (page - 1) + ')"' + (page <= 1 ? ' disabled' : '') + '>‹ 上一页</button>'
      + '<select class="pgjump" title="跳页" onchange="alPage(parseInt(this.value,10))">'
      + Array.from({length: total}, (_, i) => '<option value="' + (i + 1) + '"'
        + (page === i + 1 ? ' selected' : '') + '>第 ' + (i + 1) + ' / ' + total + ' 页</option>').join('')
      + '</select>'
      + '<button onclick="alPage(' + (page + 1) + ')"' + (page >= total ? ' disabled' : '') + '>下一页 ›</button>'
    : '';
  return '<span class="pager" id="alPagerEl">' + nav + '<span class="cnt">共 ' + total + ' 页</span></span>';
}
function alRowHtml(r, f){
  const p = alProb(r);
  const open = f.openKey === alKey(r);
  const outKey = alOutcomeKey(r);
  const outcome = (outKey === 'pending' ? badge('待结算', 'b-gray')
    : (outKey === 'sealed' ? badge('当日封板', 'b-green') : badge('未封', 'b-red')));
  const choiceTip = [AL_CHOICE_RANGE[r.choice] ? '当日封板概率区间 ' + AL_CHOICE_RANGE[r.choice] : '',
    alConfTip(r, 'auction_leader_seal_today')].filter(Boolean).join('；');
  const choice = badge(AL_CHOICE_CN[r.choice] || r.choice || '-',
    r.choice === 'high_ge65' ? 'b-red' : r.choice === 'mid_45_65' ? 'b-amber'
      : r.choice === 'insufficient' ? 'b-gray' : 'b-blue', choiceTip);
  const hardCell = badge(AL_HARD_CN[r.leaderCatalystHardness] || r.leaderCatalystHardness || '-',
    AL_HARD_BADGE[r.leaderCatalystHardness] || 'b-gray', alConfTip(r, 'leader_catalyst_hardness'));
  const seatCell = badge(AL_SEAT_CN[r.auctionSeatDurability] || r.auctionSeatDurability || '-',
    AL_SEAT_BADGE[r.auctionSeatDurability] || 'b-gray', alConfTip(r, 'auction_seat_durability'));
  const depthCell = badge(AL_DEPTH_CN[r.themeSpeculationDepth] || r.themeSpeculationDepth || '-',
    AL_DEPTH_BADGE[r.themeSpeculationDepth] || 'b-gray');
  const contCell = badge(AL_CONT_CN[r.themeContinuation] || r.themeContinuation || '-',
    AL_CONT_BADGE[r.themeContinuation] || 'b-gray');
  const pctTxt = alPctTxt(r.auctionPct);       // 竞价涨幅（bid 通道真竞价值）
  const rpctTxt = alPctTxt(r.realtimePct);     // 实时涨幅（推送芯片 pct）
  const evid = evidenceCellHtml(r, (r.corpusState || {}).prevDate);   // 监管徽章=T−1 收盘档
  const srcs = r.selectionSources || ['auction_push'];
  // trial 单源股推送缺席是预期态（pushBad 仅推送源行）
  const alTagTxt = r.trialStrength
    ? (r.trialStrength.formTag === 'absorb' ? '承接型' : '锁死型')
    : '';
  const trialTxt = r.trialStrength
    ? '竞价形态入选［' + alTagTxt + '］：撮合 ' + (r.trialStrength.pct0925 != null ? r.trialStrength.pct0925 + '%' : '-') + '，板内排名 ' + r.trialStrength.rank
      + (r.trialStrength.openTs ? '，' + r.trialStrength.openTs + ' 打开' : '')
      + (r.trialStrength.amtAccel != null ? '，竞价额末段 ' + Number(r.trialStrength.amtAccel).toFixed(1) + ' 倍' : '')
    : '';
  const trialBad = srcs.includes('auction_trial_strength')
    ? ' <span class="badge b-green" title="' + esc(trialTxt || '竞价形态：承接型（买入主标）／锁死型（确认信号）') + '">竞价形态</span>' : '';
  const pushBad = (srcs.includes('auction_push') && r.auctionPushState && r.auctionPushState.entryN === 0)
    ? ' <span class="badge b-amber" title="当日 09:15 竞价推送缺失">推送缺席</span>' : '';
  const bidBad = (r.corpusState && String(r.corpusState.bidLane || '').startsWith('missing'))
    ? ' <span class="badge b-amber" title="当日竞价数据缺失">竞价缺</span>' : '';
  // unconfirmed 红/absent 灰；tooltip 三帧明细+结论原因
  const ocBad = (() => {
    const oc = r.openCheck;
    if (!oc) return '';
    const c = oc.conclusion || 'absent';
    const cls = c === 'confirmed' ? 'b-green' : (c === 'unconfirmed' ? 'b-red' : 'b-gray');
    const mark = c === 'confirmed' ? '✓' : (c === 'unconfirmed' ? '✗' : '−');
    const frames = (oc.frames || []).map(f => (f.slot || '') + ' 价'
      + (f.price != null ? f.price : '-') + '/买一'
      + (f.buy1Amount != null ? (f.buy1Amount / 1e4).toFixed(0) + '万' : '-')).join('；');
    const tip = '盘初60秒确认［' + ({confirmed:'确认', unconfirmed:'未确认', absent:'无观测'}[c] || c) + '］'
      + (oc.conclusionReason ? '：' + oc.conclusionReason : '')
      + (frames ? '；' + frames : '；无有效观测');
    return ' <span class="badge ' + cls + '" title="' + esc(tip) + '">盘初' + mark + '</span>';
  })();
  const dkey = js(r.tradingDate || '');
  return '<tr class="lg-row' + (open ? ' open' : '')
      + (STATE.relayFocus === r.tradingDate ? ' focus' : '')
      + '" onclick="alRow(\'' + dkey + '\')">'
    + '<td class="num"><span class="lg-caret" title="展开/收起判定日志"'
      + ' onclick="event.stopPropagation(); alToggle(\'' + js(alKey(r)) + '\')">▶</span>'
      + esc((r.tradingDate || '').slice(5)) + '</td>'
    + '<td>' + esc(r.code) + '</td>'
    + '<td>' + esc(r.name || '') + '</td>'
    + '<td>' + esc(r.board || '未归属') + trialBad + pushBad + bidBad + ocBad + '</td>'
    + '<td class="num" title="竞价涨幅（09:25 撮合价）">' + pctTxt + '</td>'
    + '<td class="num" title="实时涨幅（09:15 竞价推送）">' + rpctTxt + '</td>'
    + '<td class="num" title="封板概率＝模型四档概率加权换算"><b>' + p.text + '</b></td>'
    + '<td>' + choice + '</td><td>' + hardCell + '</td><td>' + seatCell + '</td>'
    + '<td>' + depthCell + '</td><td>' + contCell + '</td><td>' + evid + '</td><td>' + outcome + '</td></tr>'
    + (open ? '<tr class="lg-detail"><td colspan="14">' + alDetailHtml(r) + '</td></tr>' : '');
}
function alOpenRow(){
  const k = STATE.alUi.openKey;
  if (!k) return null;
  return alRows().find(r => alKey(r) === k) || null;
}
function alNarrOf(key){
  const store = STATE.alNarr || {};
  return store[key] && store[key] !== null ? store[key] : null;
}
function alEntryReq(r){
  const got = alNarrOf(alKey(r)) || {};
  if (got.error != null) return { state: null, model: r.model != null ? r.model : null,
    questions: { _err: '语料拉取失败：' + got.error + '（收起后重开该行可重试）' } };
  return { state: got.narrative != null ? got.narrative : null,
           model: r.model != null ? r.model : null,
           questions: got.questionsRaw != null ? got.questionsRaw
             : { _note: '该存档未落 questionsRaw（旧文档）' } };
}
function alEntryResp(r){
  const got = alNarrOf(alKey(r)) || {};
  if (got.responseRaw) return got.responseRaw;
  return { _note: 'responseRaw 未存档（成功路径仅存解析结果）',
           answers: { auction_leader_seal_today: { choice: r.choice, probabilities: r.probabilities } },
           modelAnswers: { auction_leader_seal_today: { choice: r.modelChoice,
             probabilities: r.modelProbabilities } },
           gate: r.gate || null, evidenceMissing: r.evidenceMissing,
           evidenceMissingReason: r.evidenceMissingReason,
           model: r.model, usage: r.usage };
}
function alDetailDoc(r){
  const got = alNarrOf(alKey(r)) || {};
  const doc = Object.assign({}, r);
  if (got.narrative != null) doc.narrative = got.narrative;
  if (got.questionsRaw != null) doc.questionsRaw = got.questionsRaw;
  if (got.responseRaw != null) doc.responseRaw = got.responseRaw;
  return doc;
}
function alMode(m, ev){ if (ev) ev.stopPropagation(); STATE.alUi.mode = m; alRenderRows(); }
function alFilter(side, v){
  const ui = STATE.alUi;
  if (side === 'req') ui.q1 = v; else ui.q2 = v;
  alRedrawTrees();
}
function alRedrawTrees(){
  const r = alOpenRow(); if (!r) return;
  const ui = STATE.alUi;
  const a = $('alReqTree'), b = $('alRespTree');
  if (a) a.innerHTML = treeHtml(alEntryReq(r), ui.q1 || '');
  if (b) b.innerHTML = treeHtml(alEntryResp(r), ui.q2 || '');
}
function alCopy(what, ev){
  if (ev) ev.stopPropagation();
  const r = alOpenRow(); if (!r) return;
  const txt = JSON.stringify(what === 'doc' ? alDetailDoc(r)
    : what === 'req' ? alEntryReq(r) : alEntryResp(r), null, 2);
  copyText(txt, ev.currentTarget);
}
function alDetailHtml(r){
  const ui = STATE.alUi;
  const mode = ui.mode || 'detail';
  const loading = alNarrOf(alKey(r)) === null;
  const st = r.status || '-';
  const stColor = st === 'ok' ? '#16a34a' : st === 'degraded' ? '#a16207' : '#dc2626';
  const u = r.usage || {};
  const outKey = alOutcomeKey(r);
  const outTxt = outKey === 'pending' ? '待结算' : (outKey === 'sealed' ? '当日封板' : '未封');
  const gated = r.gate && r.gate.applied;
  const aKey = alKey(r);
  const anyBusy = !!STATE.rerunBusy;
  const busy = STATE.rerunBusy === aKey;
  const rerunBtnHtml = '<button class="rerun"'
    + (busy ? ' disabled' : anyBusy ? ' disabled title="另有重跑进行中，请稍候"'
        : ' title="AI 重新判定该竞价龙头"')
    + ' onclick="event.stopPropagation(); alRerun(\'' + js(aKey) + '\')">'
    + (busy ? '重跑中…' : '重跑') + '</button>';
  const rm = (STATE.rerunMsg && STATE.rerunMsg.key === aKey)
    ? '<div class="prov" style="margin:10px 0 0;color:'
      + (STATE.rerunMsg.ok ? 'var(--green)' : 'var(--amber)') + '">'
      + esc(STATE.rerunMsg.text) + '</div>' : '';
  const head = '<div class="lg-head"><div class="lg-title">⚡'
    + esc(r.tradingDate || '') + ' · ' + esc(r.name || '') + '（' + esc(r.code) + '）· '
    + esc(r.board || '未归属')
    + '<span class="lg-asof">' + esc(r.computedAt || '') + '</span></div>'
    + '<div class="lg-toggle">' + rerunBtnHtml
    + '<button class="' + (mode === 'detail' ? 'on' : '')
    + '" onclick="alMode(\'detail\', event)">详细信息</button>'
    + '<button class="' + (mode === 'raw' ? 'on' : '')
    + '" onclick="alMode(\'raw\', event)">原始 JSON</button></div></div>';
  const cs = r.corpusState || {};
  const meta = '<div class="lg-meta">'
    + '<div><div class="k">持续时间</div><div class="v">'
    + (r.latencyMs != null ? esc(String(r.latencyMs)) + ' ms' : '-') + '</div></div>'
    + '<div><div class="k">输入 tokens</div><div class="v">'
    + (u.input_tokens != null ? Number(u.input_tokens).toLocaleString() : '-') + '</div></div>'
    + '<div><div class="k">输出 tokens</div><div class="v">'
    + (u.output_tokens != null ? Number(u.output_tokens).toLocaleString() : '-') + '</div></div>'
    + '<div><div class="k">状态</div><div class="v" style="color:' + stColor + '">'
    + esc(st) + '</div></div>'
    + '<div><div class="k">版本</div><div class="v">' + esc(r.questionSetVersion || '旧代') + '</div></div>'
    + '<div><div class="k">结局</div><div class="v">' + esc(outTxt)
    + (r.outcomeSource ? '（' + esc(r.outcomeSource) + '）' : '') + '</div></div>'
    + '<div><div class="k">竞价通道</div><div class="v">' + esc(cs.bidLane || '-') + '</div></div>'
    + '<div><div class="k">龙虎榜日期</div><div class="v">' + esc(cs.lhbDate || '-') + '</div></div>'
    + (gated ? '<div><div class="k">证据门</div><div class="v" style="color:#a16207">'
        + esc(TL_GATE_CN[(r.gate || {}).reason] || (r.gate || {}).reason || '-') + '</div></div>' : '')
    + (r.errorCode ? '<div><div class="k">错误码</div><div class="v" style="color:#dc2626">'
        + esc(r.errorCode) + '</div></div>' : '')
    + '</div>';
  let body;
  if (mode === 'raw'){
    body = '<div class="lg-raw"><div class="lg-phead" style="border-bottom:none;padding:10px 0 0">'
      + '<b>存档文档 JSON（原始）</b>'
      + '<button class="lg-copy" onclick="alCopy(\'doc\', event)">⧉ 复制</button></div>'
      + '<pre>' + esc(JSON.stringify(alDetailDoc(r), null, 2)) + '</pre></div>';
  } else if (loading){
    body = '<div class="lg-empty" style="padding:18px">投喂语料载入中…</div>';
  } else {
    body = '<div class="lg-panels">'
      + '<div class="lg-panel"><div class="lg-phead"><b>请求</b>'
      + '<span class="st">state+model+questions</span>'
      + '<button class="lg-copy" onclick="alCopy(\'req\', event)">⧉ 复制</button></div>'
      + '<input class="lg-filter" placeholder="筛选 JSON..." value="' + esc(ui.q1 || '')
      + '" oninput="alFilter(\'req\', this.value)">'
      + '<div class="lg-tree" id="alReqTree">' + treeHtml(alEntryReq(r), ui.q1 || '') + '</div></div>'
      + '<div class="lg-panel"><div class="lg-phead"><b>响应</b>'
      + '<span class="dot" style="background:' + stColor + '"></span>'
      + '<span class="st">' + esc(st) + '</span>'
      + '<button class="lg-copy" onclick="alCopy(\'resp\', event)">⧉ 复制</button></div>'
      + '<input class="lg-filter" placeholder="筛选 JSON..." value="' + esc(ui.q2 || '')
      + '" oninput="alFilter(\'resp\', this.value)">'
      + '<div class="lg-tree" id="alRespTree">' + treeHtml(alEntryResp(r), ui.q2 || '') + '</div></div>'
      + '</div>';
  }
  const overridden = r.modelChoice && r.modelChoice !== r.choice;
  const warn = overridden
    ? '<div class="prov" style="margin:10px 0 0;color:var(--amber)">证据门覆盖：模型原答 '
      + esc(AL_CHOICE_CN[r.modelChoice] || r.modelChoice) + ' → 落库 '
      + esc(AL_CHOICE_CN[r.choice] || r.choice) + '；原始答案已存档备查</div>' : '';
  const err = r.errorCode
    ? '<div class="prov" style="margin:10px 0 0;color:var(--red)">调用异常 '
      + esc(r.errorCode) + '：' + esc(r.errorDetail || '') + '</div>' : '';
  const foot = '<div class="lg-foot">'
    + '<span><span class="k">模型</span> <code>' + esc(r.model || '-') + '</code></span>'
    + '<span><span class="k">来源</span> <code>'
    + esc(({ live: '前瞻', backfill: '回填' })[r.sampleOrigin] || r.sampleOrigin || '-') + '</code></span>'
    + '<span><span class="k">题集版本</span> <code>' + esc(r.questionSetVersion || '-') + '</code></span>'
    + '</div>';
  return '<div class="lg-card" onclick="event.stopPropagation()">' + head + meta + rm + warn + err
    + alSeriesSectionHtml(r) + body + foot + '</div>';
}
function alRow(date){ relayRow(date); alRenderRows(); }
function alToggle(key){
  const ui = STATE.alUi;
  if (ui.openKey === key){ ui.openKey = null; ui.q1 = ''; ui.q2 = ''; alRenderRows(); return; }
  ui.openKey = key; ui.q1 = ''; ui.q2 = '';
  alRenderRows();
  const r = alRows().find(x => alKey(x) === key);
  if (r && !STATE.alNarr[key]) void alLoadNarrative(r);
  if (r) void alSeriesEnsure(r.tradingDate);   // 竞价过程序列档（按日缓存）
}
function alRerun(key){
  if (STATE.rerunBusy) return;
  const idx = key.indexOf(':');
  const date = key.slice(0, idx), code = key.slice(idx + 1);
  const ok = window.confirm(`重跑 ${date} ${code} 竞价龙头判定？\n\n将真实调用 jev 模型重新判定并覆盖当前存档；同板块板块级档将一并重判（共 2 次 jev 调用）。\n结局字段保留（当日收盘后自动补）。建议仅在数据异常或需要更新时使用。`);
  if (!ok) return;
  STATE.rerunBusy = key;
  STATE.rerunMsg = null;
  alRenderRows();
  jpost('/api/hotlist-jev/auction-leaders/rerun', { date: date, code: code })
    .then(r => {
      STATE.rerunBusy = null;
      const d = (r && r.doc) || {};
      STATE.rerunMsg = { key: key, ok: !!(r && r.ok),
        text: (r && r.ok)
          ? ('重跑完成：状态 ' + (d.status || '-') + ' · 档位 ' + (AL_CHOICE_CN[d.choice] || d.choice || '-')
             + ' · tokens ' + JSON.stringify(d.usage || {}))
          : ('重跑未成功（' + rerunErrHead(r) + '）：' + rerunErrBody(r)) };
      delete STATE.alNarr[key];
      return loadAll();
    })
    .then(() => {
      const r = alOpenRow();
      if (r && STATE.alUi.openKey === key) void alLoadNarrative(r);
      alRenderRows();
    })
    .catch(err => {
      STATE.rerunBusy = null;
      STATE.rerunMsg = { key: key, ok: false,
        text: '重跑请求失败：' + (err && err.message ? err.message : err) };
      alRenderRows();
    });
}
async function alLoadNarrative(r){
  const key = alKey(r);
  if (!r.tradingDate) return;
  STATE.alNarr = STATE.alNarr || {};
  if (STATE.alNarr[key] === null) return;
  STATE.alNarr[key] = null;
  const gen = r.computedAt || '';
  try {
    const doc = await jget('/api/hotlist-jev/auction-leaders?with_narrative=1&date='
      + encodeURIComponent(r.tradingDate));
    const row = ((doc && doc.leaders) || []).find(x => x.code === r.code);
    const cur = alOpenRow();
    if (gen && cur && cur.computedAt && cur.computedAt !== gen) return;
    STATE.alNarr[key] = row ? { narrative: row.narrative, questionsRaw: row.questionsRaw,
                                responseRaw: row.responseRaw } : {};
  } catch (e) {
    STATE.alNarr[key] = { error: String(e) };
  }
  if (STATE.alUi.openKey === key) alRenderRows();
}

// absent=结构化缺席如实展示
// 首帧/峰值/末帧为采集时点快照，不参与判定
async function alSeriesEnsure(date){
  if (!date) return;
  STATE.alSeries = STATE.alSeries || {};
  const cur = STATE.alSeries[date];
  if (cur && !cur.loading) return;
  STATE.alSeries[date] = { loading: true };
  alRenderRows();
  try {
    const doc = await jget('/api/hotlist-jev/auction-bidding-series?date='
      + encodeURIComponent(date));
    STATE.alSeries[date] = { doc: doc };
  } catch (e) {
    STATE.alSeries[date] = { error: String(e && e.message ? e.message : e) };
  }
  alRenderRows();
}
function alSeriesTs(v){
  const n = Number(v);
  if (!v || !isFinite(n)) return '';
  const d = new Date(n * 1000);
  const p = x => String(x).padStart(2, '0');
  return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
}
function alSeriesPct(v){ const n = Number(v); return isFinite(n) ? n.toFixed(2) + '%' : ''; }
function alSeriesYi(v){ const n = Number(v); return isFinite(n) ? (n / 1e8).toFixed(2) + '亿' : ''; }
function alSeriesSectionHtml(r){
  const date = r.tradingDate || '';
  const entry = (STATE.alSeries || {})[date];
  if (!entry) return '';
  let inner;
  if (entry.loading){
    inner = '<span style="color:var(--muted,#888)">竞价序列载入中…</span>';
  } else if (entry.error){
    inner = '<span style="color:var(--amber)">竞价序列读取失败：' + esc(entry.error) + '</span>';
  } else {
    const doc = entry.doc || {};
    if (doc.absent){
      inner = '<span style="color:var(--muted,#888)">序列档缺席：'
        + esc(doc.reason || 'no_series_today') + '</span>';
    } else {
      const sf = doc.stockFacts || {};
      const f = sf[r.code] || sf[String(r.code || '').slice(-6)];
      if (!f){
        inner = '<span style="color:var(--muted,#888)">当日 tick '
          + esc(String(doc.tickN != null ? doc.tickN : '-')) + ' 帧，无该股 tick（未进竞价池或中途退池）</span>';
      } else {
        const segs = [];
        if (f.first) segs.push('首帧竞价涨幅 ' + alSeriesPct(f.first.bidding_pct)
          + '（' + alSeriesTs(f.first.ts) + '）');
        if (f.max) segs.push('委买额峰值 ' + alSeriesYi(f.max.zt_buy_amount)
          + '（' + alSeriesTs(f.max.ts) + '）');
        if (f.last) segs.push('末帧 ' + alSeriesPct(f.last.bidding_pct)
          + '（' + alSeriesTs(f.last.ts) + '）');
        inner = segs.length
          ? esc(segs.join(' → ')) + ' <span style="color:var(--muted,#888)">tick '
            + esc(String(doc.tickN)) + ' 帧</span>'
          : '<span style="color:var(--muted,#888)">tick 存在但该股缺可读字段</span>';
      }
    }
  }
  return '<div class="prov" style="margin:10px 0 0" title="竞价过程观测（09:10-09:35，约每5秒）：'
    + '首笔/峰值/末笔均为观测时点值"><b>竞价过程</b>　'
    + inner + '</div>';
}

