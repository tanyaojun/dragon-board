const KPL = {
  ws: null, wsWant: false,
  mode: 'live',                  // live|history
  today: '',
  date: '',
  items: new Map(),              // 3001 id→{id,name,quotas,ts}
  hq: new Map(),                 // 3006 id→{price,inc_price,inc_rate}
  selected: null,
  sort: {key: 'strength', dir: -1},
  tab: 'jx',                     // 板块页签 jx=精选/hy=行业（881xxx）
  bootstrapped: false, bootstrapping: false, sticky: '',
  hist: {ranking: [], sons: null, stocks: null, loadingRank: false, loadingStocks: false, date: ''},
  status: {running: null, lastError: ''},
  gate: null,   // 订阅门控运行时态 {enforce,windows,weekends_off,in_session}
  sessions: 0, pushes: 0,
  // 成分股分页：服务端一批 100，表格每页 20
  stockViewPage: 0, stockBatch: [], stockBatchHasMore: true, stockSeq: 0,
  stockSort: {key: 'lead', dir: 1},
  stockEnsureP: null,
  stockResolvedKey: '', stockEffDate: null, stockResolving: false,
  universeIds: [],
  uniRows: [],
  stockFace: [],
  lbFace: [],
  universeHy: 0,
  plateLive: {},           // 2501 实时名单：plate_id → {pages:{start:items},total,ts}
                           // （池全量>单页 200，服务端 3s 轮转扫页，前端按 start 合并）
  lastQuotesTs: 0,      // 最近 quotes 服务端 ts（流健康判定；回放不算到流）
  hyRepairAt: 0, hyRepairN: 0, hyNote: '',
  lastSubSig: '',       // 最近下发订阅清单签名（防重复 POST）
  ztCount: new Map(),   // 板块名→封板家数（2120 窗口帧；连板页对照用，非家数源）
  ztCountsByPlate: null, // plate_id→当日曾封家数（2103 池并集聚合；左侧涨停列唯一源）
  ztCountNorm: new Map(),
  ztDay: '',
  dabanBasis: {},       // 竞昨比原料：date→{map:{code:{prev_date,prev_close,prev_volume_shou}},failed,loading}
  plateTree: null,      // {板块id:{name,parent}}（2301 CDN 快照，"0"=顶级）
  plateTreeAt: 0,
  sons: null,           // {父板块id:[子板块行]}（排行 list_son/list_soninfo）
                        // null=未拿到（回退旧启发式）；{}=上游确认无子板块
  sonsNote: '',
  // WS daban_stocks 只节流触发拉取；渲染唯一源=REST
  daban: {},
  dabanView: null,
  dabanSort: {},        // view→{key,dir}（key=null 保持推送序）
  dabanPlate: {},       // view→左表板块过滤（空=全部）
  dabanStockPage: {},   // view→个股列表分页页序（切模式/筛选/排序回 0）
  dabanMode: {},        // view→live|history
  dabanDate: {},
  dabanFallback: {},
  dabanBannerAt: {},
  dabanFetching: {},
  ztRank: {date: null, byId: null, at: 0, note: ''},   // 左表强度/量比原料（板块排行快照，按 PlateID 匹配）
  ztReasons: {at: 0, loading: false, byId: null, note: ''},   // 2203 涨停原因推送快照（stock_id→详情）
  ztReasonsArch: {byKey: {}, queue: [], pumping: false, note: '', bgCount: 0},
  ztAggSort: {key: 'n', dir: -1},
  lead: {map: {}, date: '', at: 0, failedAt: null, note: ''},
  bidAggSort: {key: 'n', dir: -1},
  poolAggSort: {kplzb: {key: 'n', dir: -1}, kpldt: {key: 'n', dir: -1}},
  lhb: {fc: null, rt: null, his: null, hisDate: '', view: 'rt', tab: 'stock', rtMsgs: [], hisMsg: '', selDate: '',
        sale: null, saleDate: '', saleMsg: '', saleLoading: false,
        selCode: '', seat: null, seatCode: '', seatDate: '', seatMsg: '', seatLatest: '',
        seatMode: 'stock', branch: null, branchName: '', branchDate: '', branchMsg: '',
        day: null, dayDate: '', dayMsg: '',          // 东财全日席位：净买入/总买卖增补+席位榜对照
        board: null, boardDate: '', boardMsg: '',     // KPL GetStockList 实际上榜名单（当日左列表主源）
        sFilter: {q: '', mkt: ''}, sSort: {key: 'zf', dir: -1}},
  lhbPoll: null,
};
// quotas 语义索引：[2]涨幅% [3]成交额 [7]/[8]/[9]主力买/卖/净
// 量比无匹配列（不猜不映射）
// KPL 各页统一日期口径：日期源=顶部全局日期（空=今天）；非今天=历史日。
// 页内不得自建日期控件/回今日/刷新按钮，只读 kplSelDate()；刷新统一走全局「刷新」。
function kplTodayKey(){
  const n = new Date();
  return n.getFullYear() + '-' + String(n.getMonth() + 1).padStart(2, '0') + '-' + String(n.getDate()).padStart(2, '0');
}
function kplSelDate(){ return selectedDate() || kplTodayKey(); }
const KQ = {PRICE: 1, PCT: 2, AMOUNT: 3, MAIN_BUY: 7, MAIN_SELL: 8, MAIN_NET: 9, STRENGTH: 56,
            CONCEPT: 0, VR: 17, BOARD_STATE: 18, TURNOVER: 19, ZT_TUR: 21};
            // 实帧逐列定档：[0]概念串 [17]量比 [19]换手% [21]收盘封单(元)
const KPL_WS_URL = 'ws://127.0.0.1:8000/api/kpl/ws/kpl-quotes';
const KPL_API = 'http://127.0.0.1:8000/api/kpl';
const isKplSector = id => /^8\d{5}$/.test(String(id));

function kq(item, idx){
  if (!item || !item.quotas || item.quotas.length <= idx) return null;
  const v = parseFloat(item.quotas[idx]);
  return Number.isFinite(v) ? v : null;
}
function kfmtAmt(v){
  if (v == null || !Number.isFinite(v)) return '--';
  const a = Math.abs(v);
  if (a >= 1e8) return (v / 1e8).toFixed(2) + '亿';
  if (a >= 1e4) return (v / 1e4).toFixed(0) + '万';
  return String(v);
}
function kfmtNum(v, digits){
  if (v == null || !Number.isFinite(v)) return '--';
  return v.toFixed(digits == null ? 2 : digits);
}
function kcls(v){ return v == null ? '' : (v > 0 ? 'kpl-up' : v < 0 ? 'kpl-down' : ''); }
function kth(label, key){
  const s = KPL.sort;
  const mark = (key && s.key === key) ? (s.dir > 0 ? ' ▲' : ' ▼') : '';
  return `<th${key ? ` style="cursor:pointer" onclick="kplSetSort('${key}')"` : ''}>${label}${mark}</th>`;
}
function kplInTradeSession(){
  // 粗粒度交易时段（周一~五 9:25-15:05）仅用于日志分级
  // 绝不用于业务判定
  const d = new Date(), m = d.getHours() * 60 + d.getMinutes();
  return d.getDay() >= 1 && d.getDay() <= 5 && m >= 565 && m <= 905;
}
function kplErrKey(s){
  const str = String(s);
  const code = (str.match(/code["']?\s*:\s*"?(\d+)/) || [])[1];
  const m = (str.match(/msg["']?\s*:\s*["']([^"']*)["']/) || [])[1];
  return code ? ('server error code=' + code + (m ? '：' + m : '')) : str;
}
function kplBanner(msg, kind, sticky){
  if (msg && sticky) KPL.sticky = msg;
  if (!msg && KPL.sticky){ msg = KPL.sticky; kind = ''; }
  if (!msg) return;
  if (kind === 'ok'){
    if (window.sbLog) sbLog('info', '[板块行情] ✔ ' + msg);
    const last = $('sbLast');
    if (last){ last.textContent = '✔ ' + msg;
      last.classList.remove('sb-flash'); void last.offsetWidth; last.classList.add('sb-flash'); }
    return;
  }
  const connErr = /server error|连接错误|network:|closed by server|signsvc|WS/.test(msg);
  const lv = (connErr && !kplInTradeSession()) ? 'info' : 'error';
  if (window.sbLog) sbLog(lv, '[板块行情] ' + kplErrKey(msg)
    + (lv === 'info' ? '（非交易时段·自动重试中）' : ''));
}
function kplSetWsPill(state){
  const p = $('kplWsPill');
  if (!p) return;
  const map = {connected: ['WS 实时中', 'ok'], connecting: ['WS 连接中', ''],
               closed: ['WS 未连接', ''], error: ['WS 错误', 'bad'], off: ['WS 已断开（历史模式）', '']};
  const [txt, cls] = map[state] || map.closed;
  p.className = 'pill ' + (cls || ''); p.innerHTML = `<span class="dot"></span>${txt}`;
}
function kplUpdateColPill(){
  const p = $('kplColPill');
  if (!p) return;
  const run = KPL.status.running;
  p.className = 'pill ' + (run ? 'ok' : run === false ? 'bad' : '');
  p.innerHTML = `<span class="dot"></span>采集${run === true ? '运行中' : run === false ? '未运行' : '状态未知'}`;
  const btn = $('kplColBtn');
  if (btn) btn.textContent = run === true ? '停止采集' : '启动采集';
}
function kplUpdateGatePill(){
  const g = KPL.gate, p = $('kplGatePill'), btn = $('kplGateBtn');
  if (!g){ if (p){ p.className = 'pill'; p.innerHTML = '<span class="dot"></span>订阅 未知'; } if (btn) btn.disabled = true; return; }
  const state = !g.enforce ? '关·全时段' : (g.in_session ? '开·盘中' : '开·盘外挂起');
  const tip = `订阅${g.enforce ? '开' : '关'}（${state}）；窗口 ${(g.windows || []).map(w => w.join('–')).join('、')}`
    + (g.weekends_off ? '；周末不采集' : '')
    + (g.enforce && !g.in_session ? '；当前盘外不建连，时段开始自动恢复' : '；当前可建连');
  if (btn){ btn.disabled = false; btn.textContent = g.enforce ? '关闭订阅' : '开启订阅'; btn.title = tip; }
  if (!p) return;
  p.className = 'pill ' + (!g.enforce || g.in_session ? 'ok' : '');
  p.title = tip;
  p.innerHTML = `<span class="dot"></span>订阅 ${state}`;
}
async function kplRefreshGate(){
  try {
    const st = await jget(KPL_API + '/status');
    if (st.trading_gate){ KPL.gate = st.trading_gate; kplUpdateGatePill(); }
  } catch (e){ }
}
async function kplToggleGate(){
  if (!KPL.gate) return;
  try {
    const r = await jpost(KPL_API + '/trading-gate', {enforce: !KPL.gate.enforce});
    if (r.ok === false) throw new Error(r.reason || '上游拒绝');
    if (r.trading_gate) KPL.gate = r.trading_gate;
    kplUpdateGatePill();
    kplBanner(KPL.gate.enforce ? '订阅已开启：盘外不建连' : '订阅已关闭：全时段采集（注意风控累积）', 'ok');
  } catch (e){ kplBanner('订阅切换失败：' + (e.message || e)); }
}
function kplGateRowHtml(s, e){
  return `<div class="flex kplGateRow" style="gap:6px;align-items:center">`
    + `<input type="time" class="kplGateS" value="${s}"> – <input type="time" class="kplGateE" value="${e}">`
    + `<button onclick="this.parentNode.remove()">删除</button></div>`;
}
async function kplOpenGateEditor(){
  if (!KPL.gate) await kplRefreshGate();   // 任意视图直接打开：状态未拉时按需补拉
  const g = KPL.gate;
  if (!g){ kplBanner('订阅状态未取到，请稍后重试'); return; }
  $('kplGateRows').innerHTML = (g.windows || []).map(w => kplGateRowHtml(w[0], w[1])).join('');
  $('kplGateWeekend').checked = !!g.weekends_off;
  $('kplGateEditor').style.display = '';
}
function kplCloseGateEditor(){ $('kplGateEditor').style.display = 'none'; }
function kplGateAddRow(){ $('kplGateRows').insertAdjacentHTML('beforeend', kplGateRowHtml('09:00', '11:30')); }
async function kplSaveGate(){
  const rows = [...document.querySelectorAll('#kplGateRows .kplGateRow')];
  const windows = rows.map(r => [r.querySelector('.kplGateS').value, r.querySelector('.kplGateE').value]);
  if (!windows.length){ kplBanner('交易时段不能为空'); return; }
  try {
    const r = await jpost(KPL_API + '/trading-gate', {windows, weekends_off: $('kplGateWeekend').checked});
    if (r.ok === false) throw new Error(r.reason || '上游拒绝');
    if (r.trading_gate) KPL.gate = r.trading_gate;
    kplUpdateGatePill(); kplCloseGateEditor();
    kplBanner('交易时段已保存（运行时生效）', 'ok');
  } catch (e){ kplBanner('时段保存失败：' + (e.message || e)); }
}

// ---- WS 实时流 ----
function kplConnect(){
  if (KPL.ws && (KPL.ws.readyState === 0 || KPL.ws.readyState === 1)) return;
  KPL.wsWant = true;
  kplSetWsPill('connecting');
  let ws;
  try { ws = new WebSocket(KPL_WS_URL); } catch (e){ kplSetWsPill('error'); kplBanner('WS 创建失败：' + e.message); return; }
  KPL.ws = ws;
  ws.onopen = () => { if (KPL.ws !== ws) return; kplSetWsPill('connected'); KPL.lastSubSig = ''; kplBootstrap(); };
  ws.onmessage = m => { try { kplHandleEvent(JSON.parse(m.data)); } catch (e){ /* 非 JSON 忽略 */ } };
  ws.onclose = () => {
    if (KPL.ws !== ws) return;
    KPL.ws = null;
    kplSetWsPill(KPL.wsWant && KPL.mode === 'live' ? 'connecting' : 'closed');
    if (KPL.wsWant && KPL.mode === 'live' && (STATE.view === 'kpl' || STATE.view === 'lianban'))
      setTimeout(() => { if (KPL.wsWant && !KPL.ws && (STATE.view === 'kpl' || STATE.view === 'lianban')) kplConnect(); }, 2000);
  };
  ws.onerror = () => { if (KPL.ws === ws) kplSetWsPill('error'); };
}
function kplDisconnect(){
  KPL.wsWant = false;
  if (KPL.ws){ const w = KPL.ws; KPL.ws = null; try { w.close(); } catch (e){} }
}
function kplHandleEvent(ev){
  const stale = ev.ts && KPL.t0 && ev.ts < KPL.t0 - 5;
  switch (ev.type){
    case 'quotes':   // 3001：板块+个股混合流
      KPL.pushes++;
      if (ev.ts) KPL.lastQuotesTs = ev.ts;
      for (const it of (ev.items || []))
        KPL.items.set(it.stock_id, {id: it.stock_id, name: it.name || '', quotas: it.quotas || [],
                                    ts: ev.ts, source: ev.source});
      if ((ev.items || []).some(it => /^881\d{3}$/.test(String(it.stock_id)))){ KPL.hyRepairN = 0; KPL.hyNote = ''; }
      kplBanner(''); kplRenderSectors();
      if (STATE.view === 'kpl' && KPL.mode === 'live' && KPL.hist.stocks && KPL.hist.stocks.length) kplRenderStocks();
      break;
    case 'stock_quotes':   // 3006：三字段实时价
      for (const it of (ev.items || []))
        KPL.hq.set(it.stock_id, {price: it.price, inc_price: it.inc_price, inc_rate: it.inc_rate});
      break;
    case 'plate_stocks':   // 2501：板块股票池实时名单页（App 同款实时态源）
      if (!stale && ev.plate_id){
        const cur = KPL.plateLive[ev.plate_id]
          || (KPL.plateLive[ev.plate_id] = {pages: {}, total: null, ts: 0});
        // 后端已按位次装配显示序全量行（增量稀疏帧在采集端合并，整页不塌缩）
        if ((ev.merged_items || []).length || !cur.rows) cur.rows = ev.merged_items || cur.rows || [];
        cur.total = (ev.total != null && +ev.total) ? +ev.total : cur.total;
        cur.ts = ev.ts || Date.now() / 1000;
        if (ev.zt_map) cur.ztMap = ev.zt_map;   // 2103 当日池行（涨停时间/封单/连板态）
        cur.ztRank = ev.zt_rank || {};          // 板块内身位=池按涨幅列序的服务端行位次（当日涨停/曾涨停股）
        if (STATE.view === 'kpl' && KPL.mode === 'live' && KPL.selected === ev.plate_id)
          kplRenderStocks();
      }
      break;
    case 'plate_stocks_error':   // 2501 解码/解析/缺 id：fail-visible 上报
      if (!stale) kplBanner('板块实时名单帧异常：' + (ev.reason || '未知')
        + (ev.plate_id ? ' @' + ev.plate_id : ''));
      break;
    case 'zt_counts':   // 板块涨停家数（当日曾封=涨停池∪炸板池按 plate_id 并集）
      if (!stale && ev.counts){
        KPL.ztCountsByPlate = ev.counts;
        kplRenderSectors();
        if (STATE.view === 'lianban' && LB.tab === 'cmp') scApplyKpl();
      }
      break;
    case 'auth':
      if (ev.ok){ KPL.sessions++; KPL.status.running = true; KPL.hyRepairN = 0; KPL.hyNote = ''; kplUpdateColPill(); if (!stale) kplBanner(''); }
      else if (!stale) kplBanner('认证被拒绝：' + JSON.stringify(ev.error || {}));
      break;
    case 'status':
      KPL.status.running = true; kplUpdateColPill();
      if (ev.status === 'streaming' && !stale) kplBanner('');
      if (KPL.gate && (ev.status === 'idle_offhours' || ev.status === 'trading_session_start')){
        KPL.gate.in_session = ev.status === 'trading_session_start';
        kplUpdateGatePill();
      }
      break;
    case 'trading_gate':
      if (ev.gate){ KPL.gate = ev.gate; kplUpdateGatePill(); }
      break;
    case 'error':
      if (stale) break;
      if (ev.server && (ev.server.code === 1106 || ev.server.code === 1002)){ break; }
      KPL.status.lastError = ev.msg || (ev.server ? 'server error: ' + JSON.stringify(ev.server) : '');
      if (!KPL.status.lastError){ break; }
      // 1106=会话 TTL 到期服务器拒绝末次 keepalive+断开
      if (/closed by server|signsvc pipe broken|subscriber queue overflow|network: TimeoutError|read operation timed out|network: ConnectionAbortedError|network: ConnectionResetError|server error: \{'code': (?:1106|1002)/.test(KPL.status.lastError)){ break; }
      kplBanner(KPL.status.lastError);
      break;
    case 'session_rebuild':
      if (!stale && window.sbLog)
        sbLog('info', '[板块行情] 护栏重建（计划内轮转，非故障）：' + (ev.msg || ''));
      break;
    case 'market_overview':   // 2115：预测量能/强度/亏钱效应/空头气氛
      if (!stale){ KPI_MKT.mo = ev; if (['kpl', 'kpltrial'].includes(STATE.view)) kplRenderMarketKpi(); }
      break;
    case 'zd_stat':   // 2114：涨跌家数/涨跌停
      if (!stale){ KPI_MKT.zd = ev; if (['kpl', 'kpltrial'].includes(STATE.view)) kplRenderMarketKpi(); }
      break;
    case 'daban_head':   // 2100：昨日涨停/封板率/跌停（KPI 昨日侧 socket 源）
      if (!stale){
        KPI_MKT.head = { yesterday_zt: ev.yesterday_zt, yesterday_fb: ev.yesterday_fb,
                         yesterday_dt: ev.yesterday_dt, source: 'socket' };
        if (['kpl', 'kpllive', DABAN_PAGE, 'kpltrial'].includes(STATE.view)) kplRenderMarketKpi();
      }
      break;
    case 'zt_situation':   // 2119：破板率（封板率=100−破板率）
      if (!stale){ KPI_MKT.zb = ev.today_zb_ratio; if (['kpl', 'kpllive', DABAN_PAGE].includes(STATE.view)) kplRenderMarketKpi(); }
      break;
    case 'zt_stocks':   // 2120 涨停列表：按 plate 顿号聚合各板块封板家数
      if (stale) break;
      KPL.ztCount = new Map();
      KPL.ztDay = ev.day || '';
      for (const it of (ev.items || []))
        for (const p of String(it.plate || '').split('、')){
          const key = p.trim();
          if (key) KPL.ztCount.set(key, (KPL.ztCount.get(key) || 0) + 1);
        }
      KPL.ztCountNorm = new Map();
      for (const [k, v] of KPL.ztCount){
        const nk = lbNormName(k);
        if (nk) KPL.ztCountNorm.set(nk, (KPL.ztCountNorm.get(nk) || 0) + v);
      }
      kplRenderSectors();
      if (STATE.view === 'lianban' && LB.tab === 'cmp') scApplyKpl();
      break;
    case 'daban_stocks':   // 2103 推送（单页 30 行）即时触发合并快照拉取（节流 1.5s）
      if (!stale && KPL.dabanMode[KPL.dabanView] !== 'history' && KPL.dabanView
          && STATE.view === DABAN_PAGE
          && ev.pid_type === DABAN_PAGES[KPL.dabanView].pid){
        const now = Date.now();
        if (!KPL.dabanFetchAt || now - KPL.dabanFetchAt > 1500){
          KPL.dabanFetchAt = now;
          kplDabanFetch(KPL.dabanView);
        }
      }
      break;
    case 'anti_cheat':
      if (!stale) kplBanner('261 反作弊轮到达（EXEC 未实现，连接可能被服务器断开）'); break;
    case 'ping': break;
    default: break;
  }
}
async function kplEnsureRunning(){
  try {
    const st = await jget(KPL_API + '/status');
    KPL.status.running = !!st.running;
    if (st.trading_gate){ KPL.gate = st.trading_gate; kplUpdateGatePill(); }
    kplUpdateColPill();
    if (!st.running){
      await jpost(KPL_API + '/start', {});
      KPL.status.running = true; kplUpdateColPill();
    }
  } catch (e){ KPL.status.running = null; kplUpdateColPill(); }
}
async function kplBootstrap(){
  if (KPL.bootstrapping || KPL.mode !== 'live') return;
  KPL.bootstrapping = true; KPL.bootstrapped = true;
  let hyCount = 0;
  try {
    const rankIds = await kplFetchSectorUniverse();
    let ids = rankIds.slice();
    if (!ids.length) throw new Error('近 7 日排行均无数据');
    // 二级目录：树中子板块并入订阅（否则子板块无流）
    await kplFetchPlateTree();
    if (KPL.plateTree){
      const childIds = Object.entries(KPL.plateTree)
        .filter(([pid, meta]) => meta.parent !== '0' && ids.includes(meta.parent))
        .map(([pid]) => pid);
      ids = ids.concat(childIds.filter(id => !ids.includes(id)));
      const hyIds = Object.keys(KPL.plateTree).filter(id => /^881\d{3}$/.test(id));
      ids = ids.concat(hyIds.filter(id => !ids.includes(id)));
      hyCount = hyIds.length;
    }
    KPL.universeIds = ids;
    KPL.universeHy = hyCount;
    kplRenderSectors();
    if (STATE.view === 'lianban') lbSyncSubscription();
    if (KPL.hist.stocks && KPL.hist.stocks.length && KPL.mode === 'live')
      kplSyncStockSubscription(KPL.hist.stocks.map(r => r.code));
    KPL.sticky = '';
    kplBanner(`可见页订阅架构就绪（宇宙 ${ids.length} 板块作元数据），行情随可见页到流`, 'ok');
  } catch (e){
    KPL.bootstrapped = false;
    kplBanner('板块清单引导失败：' + (e.message || e) + '（每 10s 自动重试）', '', true);
  }
  KPL.bootstrapping = false;
}
// 看门狗 10s：订阅对象<20 先修 WS 再重放引导（POST 幂等）
function kplHyState(){
  const hyN = Object.keys(KPL.plateTree || {}).filter(id => /^881\d{3}$/.test(id)).length;
  let received = 0;
  for (const it of KPL.items.values()) if (/^881\d{3}$/.test(String(it.id))) received++;
  const streamAlive = !!KPL.lastQuotesTs && (Date.now() / 1000 - KPL.lastQuotesTs) < 45;
  const needRepair = KPL.mode === 'live' && KPL.tab === 'hy' && hyN > 0 && received === 0
    && (streamAlive || KPL.universeHy === 0);
  return {hyN, received, streamAlive, guided: KPL.universeHy, needRepair};
}
function kplHyEmptyNote(st){
  if (KPL.mode === 'history') return '行业页签仅实时模式（历史无行业排行读口）';
  if (!st.streamAlive)
    return '当前无实时行情到流（非交易时段采集挂起或 WS 重连中）；行业板块已引导 '
      + st.guided + '/' + st.hyN + ' 个入订阅'
      + (st.guided === 0 && st.hyN > 0 ? '（引导时板块树未就绪，自动补引导中）' : '')
      + '，到流后自动填充';
  if (KPL.hyNote) return KPL.hyNote;
  return '行业板块已引导 ' + st.guided + '/' + st.hyN + ' 个入订阅，等待 WS 推送 881 行情'
    + '（缺流每 30s 自动补引导，到流后自动填充）';
}
async function kplHyRepair(){
  const hyIds = Object.keys(KPL.plateTree || {}).filter(id => /^881\d{3}$/.test(id));
  if (!hyIds.length) return false;
  KPL.universeHy = hyIds.length;
  KPL.hyNote = '';
  KPL.lastSubSig = '';
  kplSyncFace();
  kplRenderSectors();
  return true;
}
function kplHyRetry(){
  KPL.hyRepairN = 0; KPL.hyRepairAt = 0; KPL.hyNote = '';
  kplRenderSectors();
  if (!KPL.universeIds.length){ KPL.bootstrapped = false; kplBootstrap(); return; }
  kplHyRepair().then(ok => { if (ok) kplBanner('行业板块补引导已下发（' + KPL.universeHy + ' 个），到流后自动填充', 'ok'); })
    .catch(e => kplBanner('行业补引导失败：' + (e.message || e)));
}
let kplStallCount = 0;
function kplWatchdogTick(){
  if ((STATE.view !== 'kpl' && STATE.view !== 'lianban') || KPL.mode !== 'live' || KPL.bootstrapping) return;
  if (!KPL.plateTree) kplFetchPlateTree();
  // 行业覆盖自愈：有流但 881 缺流→30s 节流补引导，封顶 3 次后透出
  const hy = kplHyState();
  if (hy.needRepair && KPL.universeIds.length && Date.now() - KPL.hyRepairAt > 30000){
    if (KPL.hyRepairN < 3){
      KPL.hyRepairAt = Date.now(); KPL.hyRepairN++;
      kplHyRepair().catch(e => { KPL.hyNote = '行业补引导失败：' + (e.message || e); });
    } else if (!KPL.hyNote){
      KPL.hyNote = '已补引导 3 次上游仍未推 881 行业行情（订阅面已含行业板块）——疑似上游行业面未推，点「重新引导」重试';
    }
  }
  if (KPL.items.size >= 20){ kplStallCount = 0; return; }
  kplStallCount++;
  if (!KPL.ws || KPL.ws.readyState !== 1){ kplConnect(); return; }
  if (!KPL.status.running){ kplEnsureRunning(); return; }
  if (kplStallCount >= 2){ kplStallCount = 0; KPL.bootstrapped = false; kplBootstrap(); }
}
setInterval(kplWatchdogTick, 10000);
(function(){
  const tbl = $('kplSectorTable');
  const kw = tbl && tbl.closest('.kpl-wrap');
  if (kw) kw.addEventListener('scroll', kplSyncFace, {passive: true});
})();
async function kplFetchSectorUniverse(){
  const ms = Date.now();
  for (let back = 0; back < 7; back++){
    const d = new Date(ms - back * 86400000);
    const date = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
    try {
      const r = await jget(KPL_API + '/sector-ranking?date=' + date);
      // 盘前全零垃圾行（plate_id="0"）过滤后须仍有有效板块
      const ids = (r.ok && r.items) ? r.items.map(it => it.plate_id).filter(id => isKplSector(id)) : [];
      if (ids.length){
        KPL.uniRows = r.items.filter(it => isKplSector(it.plate_id));
        KPL.sons = r.sons || {};
        KPL.sonsNote = (r.sons_unpaired && r.sons_unpaired.note) || '';
        if (KPL.sonsNote) kplBanner('二级板块名单异常：' + KPL.sonsNote, '', true);
        if (back > 0) kplBanner(`今日排行尚无数据，订阅宇宙取自 ${date}`, 'ok');
        return ids;
      }
    } catch (e){ /* 单日失败继续回退 */ }
  }
  return [];
}

// ---- 渲染：左侧板块列表 ----
function kplSectorRows(){
  if (KPL.tab === 'hy'){
    if (KPL.mode === 'history') return [];
    // 表体不依赖推送（鸡生蛋）；实时列有流覆盖、无流 '--'
    const rows = [];
    for (const [pid, m] of Object.entries(KPL.plateTree || {})){
      if (!/^881\d{3}$/.test(pid)) continue;
      const it = KPL.items.get(pid);
      const nm = (it && it.name) || m.name || pid;
      rows.push({plate_id: pid, name: nm,
                 pct: it ? kq(it, KQ.PCT) : null, main_net: it ? kq(it, KQ.MAIN_NET) : null,
                 volume_ratio: it ? kq(it, KQ.VR) : null, amount: it ? kq(it, KQ.AMOUNT) : null,
                 strength: it ? kq(it, KQ.STRENGTH) : null,
                 zt: (KPL.ztCountsByPlate || {})[pid] ?? null,
                 _live: it});
    }
    const {key, dir} = KPL.sort;
    rows.sort((a, b) => {
      const va = a[key] == null ? -Infinity : a[key], vb = b[key] == null ? -Infinity : b[key];
      return (va - vb) * (dir || -1);
    });
    return rows;
  }
  if (KPL.mode === 'history') return KPL.hist.ranking;
  const base = [...(KPL.uniRows || [])];
  for (const list of Object.values(KPL.sons || {}))
    for (const r of (list || []))
      if (r && r.plate_id && !base.some(b => b.plate_id === r.plate_id)) base.push(r);
  const rows = base.map(r => {
    const it = KPL.items.get(String(r.plate_id));
    const nm = (it && it.name) || r.name;
    return {plate_id: r.plate_id, name: nm,
            pct: it ? kq(it, KQ.PCT) : (r.pct ?? null),
            main_net: it ? kq(it, KQ.MAIN_NET) : (r.main_net ?? null),
            volume_ratio: it ? kq(it, KQ.VR) : (r.volume_ratio ?? null),
            amount: it ? kq(it, KQ.AMOUNT) : (r.amount ?? null),
            strength: it ? kq(it, KQ.STRENGTH) : (r.strength ?? null),
            zt: (KPL.ztCountsByPlate || {})[r.plate_id] ?? null,
            _live: it};
  });
  const {key, dir} = KPL.sort;
  rows.sort((a, b) => {
    const va = a[key] == null ? -Infinity : a[key], vb = b[key] == null ? -Infinity : b[key];
    return (va - vb) * (dir || -1);
  });
  return rows;
}
function kplSectorBlocks(){
  // 精选页签→[{top,kids}] 块结构；行业页签全顶级
  const rows = kplSectorRows();
  if (KPL.tab === 'hy') return rows.map(r => ({top: r, kids: []}));
  const sons = KPL.mode === 'history' ? KPL.hist.sons : KPL.sons;
  const tree = KPL.plateTree;
  const byId = {}; rows.forEach(r => { byId[r.plate_id] = r; });
  const tops = [];
  rows.forEach(r => {
    const p = tree ? (tree[r.plate_id] || {}).parent : null;
    if (p && p !== '0' && byId[p]) return;
    tops.push(r);
  });
  const kids = {};
  Object.entries(sons || {}).forEach(([pid, list]) => {
    if (!byId[pid]) return;
    const live = list.map(sr => {
      if (KPL.mode !== 'live') return {...sr};
      const it = KPL.items.get(sr.plate_id);
      return {
        plate_id: sr.plate_id, name: sr.name,
        strength: it ? kq(it, KQ.STRENGTH) : sr.strength,
        pct: it ? kq(it, KQ.PCT) : sr.pct,
        main_net: it ? kq(it, KQ.MAIN_NET) : sr.main_net,
        amount: it ? kq(it, KQ.AMOUNT) : sr.amount,
        volume_ratio: it ? kq(it, KQ.VR) : sr.volume_ratio,
        zt: (KPL.ztCountsByPlate || {})[sr.plate_id] ?? null,
      };
    });
    live.sort((a, b) => (b.strength ?? -Infinity) - (a.strength ?? -Infinity));
    kids[pid] = live;
  });
  return tops.map(r => ({top: r, kids: kids[r.plate_id] || []}));
}
function kplViewportIds(){
  const tbl = $('kplSectorTable');
  const wrap = tbl && tbl.closest('.kpl-wrap');
  if (!wrap || !tbl) return [];
  const wr = wrap.getBoundingClientRect();
  const ids = [];
  for (const tr of tbl.querySelectorAll('tr[data-pid]')){
    const r = tr.getBoundingClientRect();
    if (r.bottom > wr.top && r.top < wr.bottom) ids.push(tr.getAttribute('data-pid'));
  }
  return ids;
}
let kplFaceTimer = 0;
function kplSyncFace(){
  if (KPL.mode !== 'live') return;
  clearTimeout(kplFaceTimer);
  kplFaceTimer = setTimeout(() => {
    const face = kplViewportIds();
    for (const c of (KPL.stockFace || [])) if (!face.includes(c)) face.push(c);
    for (const c of (KPL.lbFace || [])) if (!face.includes(c)) face.push(c);
    if (!face.length) return;
    const sig = face.join(',');
    if (sig === KPL.lastSubSig) return;
    KPL.lastSubSig = sig;
    jpost(KPL_API + '/subscriptions', {stock_ids: face, priority_ids: face})
      .then(r => {
        if (!r.ok){ KPL.lastSubSig = ''; kplBanner('可见页订阅被拒：' + ((r.subscriptions && r.subscriptions.reason) || '')); return; }
        if (!r.running) kplEnsureRunning();
      })
      .catch(e => { KPL.lastSubSig = ''; kplBanner('可见页订阅失败：' + (e.message || e)); });
  }, 300);
}
function kplRenderSectors(){
  const hist = KPL.mode === 'history';
  const q = ($('kplSectorSearch').value || '').trim().toLowerCase();
  const hit = r => !q || (r.name || '').toLowerCase().includes(q) || String(r.plate_id || '').includes(q);
  const valid = r => !hist || /^8\d{5}$/.test(String(r.plate_id || ''));
  let html = '<thead><tr>' + kth('#')
    + kth('名称')
    + kth('涨停', 'zt')
    + kth('强度', 'strength')
    + kth('涨幅%', 'pct')
    + kth('主力净额', 'main_net')
    + kth('量比', 'volume_ratio') + '</tr></thead><tbody>';
  const rowHtml = (r, seq, isChild) => {
    const on = KPL.selected === r.plate_id ? ' class="on"' : '';
    return `<tr${on} data-pid="${r.plate_id}" onclick="kplSelect('${r.plate_id}')"${isChild ? ' style="background:#fbfcfe"' : ''}>`
      + `<td class="kpl-uni" style="${isChild ? 'padding-left:18px' : ''}">${seq}</td>`
      + `<td${isChild ? ' style="color:var(--muted)"' : ''}>${isChild ? '<span style="color:var(--muted2)">└</span> ' : ''}${esc(r.name || '--')}</td>`
      + `<td class="kpl-uni" title="${r.zt == null
          ? (hist ? '历史日期无板块涨停数数据' : '当日曾封家数缺位（涨停池未到流/行业板块无池归属）')
          : '当日曾封家数（涨停池∪炸板池按板块聚合，含炸板回封；与 App「涨停」列同口径）'}">${r.zt == null ? '--' : r.zt}</td>`      + `<td class="kpl-uni" title="${r.strength == null ? '强度：暂未收到该板块行情' : '强度：实时板块强度值'}">${r.strength == null ? '--' : kfmtNum(r.strength, 0)}</td>`
      + `<td class="kpl-uni ${kcls(r.pct)}">${kfmtNum(r.pct) + (r.pct == null ? '' : '%')}</td>`
      + `<td class="kpl-uni ${kcls(r.main_net)}">${kfmtAmt(r.main_net)}</td>`
      + `<td class="kpl-uni">${kfmtNum(r.volume_ratio)}</td></tr>`;
  };
  // 序号：一级整数、二级 n.k；搜索命中父板块展示全部子板块
  let n = 0, shown = 0, firstId = null;
  kplSectorBlocks().forEach(b => {
    if (!valid(b.top)) return;
    const kids = (hit(b.top) ? b.kids : b.kids.filter(hit)).filter(valid);
    const topShow = hit(b.top);
    if (!topShow && !kids.length) return;
    n++;
    if (topShow){ html += rowHtml(b.top, n, false); shown++; if (firstId == null) firstId = b.top.plate_id; }
    kids.forEach((k, ki) => { html += rowHtml(k, n + '.' + (ki + 1), true); shown++; if (firstId == null) firstId = k.plate_id; });
  });
  html += '</tbody>';
  $('kplSectorTable').innerHTML = html;
  if (!shown) $('kplSectorTable').innerHTML = '<tbody><tr><td class="empty">暂无板块数据 — '
    + (KPL.tab === 'hy'
        ? kplHyEmptyNote(kplHyState()) + ' <button style="margin-left:8px" onclick="kplHyRetry()">重新引导</button>'
        : (hist ? '该日期无数据返回' : '等待实时推送（自动重试，数据到达后填充）'))
    + '</td></tr></tbody>';
  if (!KPL.selected && firstId && STATE.view === 'kpl'){
    KPL.selected = firstId;
    kplRenderSectors();
    kplLoadStocks();
  }
  kplSyncFace();
}
function kplSetTab(t){
  if (KPL.tab === t) return;
  KPL.tab = t;
  KPL.sort = t === 'hy' ? {key: 'pct', dir: -1} : {key: 'strength', dir: -1};   // 行业页签默认按涨幅
  $('kplTabJx').classList.toggle('on', t === 'jx');
  $('kplTabHy').classList.toggle('on', t === 'hy');
  kplRenderSectors();
}
function kplSetSort(key){
  if (KPL.sort.key === key) KPL.sort.dir = -KPL.sort.dir;
  else { KPL.sort.key = key; KPL.sort.dir = -1; }
  kplRenderSectors();
}

async function kplSelect(plateId){
  KPL.selected = plateId;
  kplRenderSectors();
  await kplLoadStocks();
}
function kplShiftDate(d, back){
  const t = new Date(new Date(d + 'T00:00:00').getTime() - back * 86400000);
  return t.getFullYear() + '-' + String(t.getMonth() + 1).padStart(2, '0') + '-' + String(t.getDate()).padStart(2, '0');
}
const KPL_STOCK_FETCH_SIZE = 100;
const KPL_STOCK_VIEW_SIZE = 20;
async function kplLoadStocks(){
  KPL.stockViewPage = 0;
  KPL.stockSort = {key: 'lead', dir: 1};
  KPL.stockBatch = []; KPL.stockBatchHasMore = true;
  KPL.stockSeq = (KPL.stockSeq || 0) + 1;
  await kplStockEnsureView();
}
async function kplStockPage(p){
  if (p < 0) return;
  KPL.stockViewPage = p;           // 缓冲区内翻页零请求；翻出缓冲才取下一批
  await kplStockEnsureView();
}
function kplStockEnsureView(){
  const prev = KPL.stockEnsureP || Promise.resolve();
  KPL.stockEnsureP = prev.catch(() => {}).then(() => kplStockEnsureViewRun());
  return KPL.stockEnsureP;
}
async function kplStockEnsureViewRun(){
  const plate = KPL.selected;
  const seq = KPL.stockSeq;
  if (!plate){
    $('kplStockPager').innerHTML = '';
    $('kplStockTable').innerHTML = '<tbody><tr><td class="empty">左侧点选板块查看成分股</td></tr></tbody>';
    return;
  }
  const row = (KPL.mode === 'history' ? KPL.hist.ranking : kplSectorRows()).find(r => r.plate_id === plate);
  $('kplStockTitle').textContent = (row && row.name ? row.name + ' · ' : '') + plate;
  $('kplStockPager').innerHTML = '<span class="kpl-sub">加载中…</span>';
  if (KPL.mode === 'live'){
    // 2501 实时名单订阅（App 板块详情页实时态同款）：选板块即设面；服务端
    // 3s 周期重请求自愈；推送到流后 plate_stocks 事件驱动重渲染
    jpost(KPL_API + '/plate-subscriptions',
          {plate_id: plate, plate_name: (kplSectorRows().find(r => r.plate_id === plate) || {}).name || ''})
      .then(r => { if (!r || r.ok === false)
        kplBanner('板块实时名单订阅被拒：' + ((r && r.reason) || '未知')); })
      .catch(e => kplBanner('板块实时名单订阅失败：' + (e.message || e)));
  }
  const wantKey = plate + '@' + KPL.mode + '@' + KPL.date;
  if (KPL.stockResolvedKey !== wantKey){
    if (KPL.stockResolving) return;
    KPL.stockResolving = true;
    let eff = null, lastErr = '';
    try {
      for (let back = 0; back < 7 && !eff; back++){
        const d = kplShiftDate(KPL.date, back);
        try {
          const r = await jget(`${KPL_API}/sector-stocks?plate=${encodeURIComponent(plate)}&date=${d}&page=0`);
          if (seq !== KPL.stockSeq) return;
          if (r.ok && (r.items || []).some(it => /^\d{6}$/.test(it.code || ''))){ eff = d; }
          else if (r.ok) lastErr = d + ' 无返回';
          else lastErr = (r.reason || '未知错误') + ' @ ' + d;
        } catch (e){
          if (seq !== KPL.stockSeq) return;
          lastErr = (e.message || e) + ' @ ' + d;
        }
      }
    } finally { KPL.stockResolving = false; }
    if (seq !== KPL.stockSeq) return;
    if (!eff){
      KPL.hist.stocks = null;
      KPL.stockBatch = []; KPL.stockBatchHasMore = false;
      kplBanner('成分股读取失败：' + lastErr);
      $('kplStockPager').innerHTML = '';
      kplRenderStocks();
      return;
    }
    KPL.stockEffDate = eff;
    KPL.stockResolvedKey = wantKey;
  }
  const need = (KPL.stockViewPage + 1) * KPL_STOCK_VIEW_SIZE;
  while (KPL.stockBatch.length < need && KPL.stockBatchHasMore){
    const serverPage = Math.floor(KPL.stockBatch.length / KPL_STOCK_FETCH_SIZE);
    try {
      const r = await jget(`${KPL_API}/sector-stocks?plate=${encodeURIComponent(plate)}&date=${KPL.stockEffDate}&page=${serverPage}`);
      if (seq !== KPL.stockSeq) return;
      if (!r.ok) throw new Error(r.reason || '未知错误');
      KPL.stockBatch = KPL.stockBatch.concat(r.items || []);
      KPL.stockBatchHasMore = r.has_more !== false && (r.items || []).length >= KPL_STOCK_FETCH_SIZE;
    } catch (e){
      if (seq !== KPL.stockSeq) return;
      KPL.stockBatchHasMore = false;
      kplBanner('成分股读取失败：' + (e.message || e));
      break;
    }
  }
  KPL.hist.stocks = KPL.stockBatch;
  kplBanner('');
  // 2501 实时名单在位时跳过整批 3006 代订（quotas 自带全列，不涨订阅面预算）；
  // HTTP 回退档仍照旧代订（旧档行叠实时行情的既有行为）
  if (KPL.mode !== 'live' || !(kplPlateLiveRows(plate) || []).length)
    kplSyncStockSubscription(KPL.stockBatch.map(r => r.code));
  kplRenderStocks();
}
function kplSyncStockSubscription(codes){
  KPL.stockFace = (codes || []).slice();
  kplSyncFace();
}
const KPL_STOCK_SORTS = {code: '代码', name: '名称', lead: '身位', price: '现价', pct: '涨幅%',
  turnover: '换手%', board: '连板', zt_tur: '封单', zt_time: '涨停时间', mnet: '主力净', mbuy: '主力买', msell: '主力卖',
  vr: '量比', amount: '成交额', concept: '概念'};

// 行展示值统一出口（渲染与排序共用）：WS 覆盖列合并，未到流回退层3 快照
function kplStockVals(r){
  const it = KPL.mode === 'live' ? KPL.items.get(r.code) : null;
  const q = it && it.quotas && it.quotas.length ? it.quotas : null;
  const leadPlate = (KPL.lead.map || {})[String(KPL.selected || '')] || null;
  const sr = kplStockRank(r, leadPlate);
  const ld = sr.legacy;
  const turRaw = q ? q[KQ.TURNOVER] : null;
  const bs = q ? (q[KQ.BOARD_STATE] || r.board_status || '') : (r.board_status || '');
  const ztRow = (KPL.plateLive[String(KPL.selected || '')] || {}).ztMap
    ? KPL.plateLive[String(KPL.selected || '')].ztMap[r.code] : null;
  return {code: r.code || '', name: r.name || '', leadRank: sr.rank, live: !!q,
    price: q ? kq({quotas: q}, KQ.PRICE) : r.price,
    pct: q ? kq({quotas: q}, KQ.PCT) : r.pct,
    turnover: (turRaw != null && turRaw !== '' && !isNaN(+turRaw)) ? +turRaw : r.turnover,
    boardStr: bs, boardBoards: kplBoardBoards(bs),
    zt_tur: r.zt_tur != null ? r.zt_tur : null,   // 封单唯一源=2501 页行 quotas[21]（3001 [21] 语义未定档不混用）
    zt_time: ztRow && ztRow.zt_time != null ? ztRow.zt_time : null,
    mnet: q ? kq({quotas: q}, KQ.MAIN_NET) : r.main_net,
    mbuy: q ? kq({quotas: q}, KQ.MAIN_BUY) : r.main_buy,
    msell: q ? kq({quotas: q}, KQ.MAIN_SELL) : r.main_sell,
    vr: q ? kq({quotas: q}, KQ.VR) : (r.vr != null ? r.vr : r.volume_ratio),
    amount: q ? kq({quotas: q}, KQ.AMOUNT) : r.amount,
    concept: r.concept || '', rankSource: sr.source};
}

// 无打板池编号时的龙头身位档回退提示
function kplLeadFallbackNote(){
  if (KPL.mode === 'live') return '板块池行位次尚未到流，暂用龙头身位档（三一口径）';
  if (KPL.lead.note === 'no_lead_corpus') return '历史日期，龙头身位档（三一口径）';
  if (KPL.lead.failedAt) return '龙头身位数据暂不可用';
  if (KPL.lead.date && KPL.lead.date !== (KPL.date || KPL.today)) return '';
  return '非龙头候选（当日封板∪近3日封板），无身位';
}

// 板块内身位：实时态取池按涨幅列序的服务端行位次；历史态或位次未到时取龙头身位档（三一口径）
function kplStockRank(r, leadPlate){
  const pid = String(KPL.selected || '');
  const ranked = KPL.mode === 'live' && r._live2501 && (KPL.plateLive[pid] || {}).ztRank;
  if (ranked) return {rank: ranked[r.code] != null ? +ranked[r.code] : null, legacy: null, source: 'zt_rank'};
  const ld = leadPlate ? leadPlate[r.code] : null;
  return {rank: ld ? ld.rank : null, legacy: ld, source: 'lead_corpus'};
}

function kplCnNum(n){
  const d = ['零', '一', '二', '三', '四', '五', '六', '七', '八', '九'];
  if (n < 10) return d[n];
  if (n < 20) return '十' + (n % 10 ? d[n % 10] : '');
  if (n < 100) return d[Math.floor(n / 10)] + '十' + (n % 10 ? d[n % 10] : '');
  const r = n % 100;
  return d[Math.floor(n / 100)] + '百' + (r === 0 ? '' : (r < 10 ? '零' + d[r] : kplCnNum(r)));
}

// 连板串→区间板数（仅 UI 排序；断板→0 垫后）
function kplBoardBoards(s){
  const m = /^(?:(\d+)天(\d+)板|(\d+)连板)$/.exec(String(s || ''));
  if (m) return m[2] != null ? +m[2] : +m[3];
  return String(s || '') === '首板' ? 1 : 0;
}

// epoch 秒→HH:MM（2103 涨停时间；兼容毫秒）
function kplFmtHm(sec){
  const ms = sec > 1e12 ? sec : sec * 1000;
  const d = new Date(ms);
  if (isNaN(d.getTime())) return '--';
  return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
}

function kplStockSort(key){
  const s = KPL.stockSort;
  if (s.key === key) s.dir = -s.dir;
  else { s.key = key; s.dir = 1; }
  KPL.stockViewPage = 0;
  kplRenderStocks();
}

function kplSortStockBatch(batch){
  const {key, dir} = KPL.stockSort;
  const keyOf = v => ({code: v.code, name: v.name, lead: v.leadRank, price: v.price,
    pct: v.pct, turnover: v.turnover, board: v.boardBoards, zt_tur: v.zt_tur,
    zt_time: v.zt_time, mnet: v.mnet, mbuy: v.mbuy,
    msell: v.msell, vr: v.vr, amount: v.amount, concept: v.concept})[key];
  const rows = batch.map(r => ({r, v: kplStockVals(r)}));
  rows.sort((ea, eb) => {
    const a = keyOf(ea.v), b = keyOf(eb.v);
    const missA = a == null || a === '', missB = b == null || b === '';
    if (missA && missB) return 0;
    if (missA) return 1;
    if (missB) return -1;
    const r = (typeof a === 'string' || typeof b === 'string')
      ? String(a).localeCompare(String(b), 'zh') : (a - b);
    return r * dir;
  });
  return rows.map(e => e.r);
}

// 2501 实时名单行构造（列语义=实帧逐列定档 §18.2：[0]概念串 [1]价 [2]涨幅
// [3]成交额 [17]量比 [7/8/9]主力买/卖/净 [18]连板态 [19]换手 [21]收盘封单；
// App GroupStockQuotasResp.Item 同型）
// 池全量>单页 200：按 start 升序合并已到页；服务端排序窗口随行情漂移会产生
// 跨页重复行，按 stock_id 去重（同码保留首见）；扫页未完时行数渐进增长
function kplPlateLiveRows(pid){
  const live = KPL.mode === 'live' ? KPL.plateLive[String(pid || '')] : null;
  if (!live) return null;
  const mk = it => {
    const q = it.quotas || [];
    const g = i => { const v = parseFloat(q[i]); return Number.isFinite(v) ? v : null; };
    return {code: it.stock_id, name: it.name || '', _live2501: true,
            price: g(KQ.PRICE), pct: g(KQ.PCT), amount: g(KQ.AMOUNT),
            turnover: g(KQ.TURNOVER), main_buy: g(KQ.MAIN_BUY),
            main_sell: g(KQ.MAIN_SELL), main_net: g(KQ.MAIN_NET),
            zt_tur: g(KQ.ZT_TUR), vr: g(KQ.VR),
            board_status: String(q[KQ.BOARD_STATE] || ''),
            concept: String(q[KQ.CONCEPT] || '')};
  };
  if (live.rows) return live.rows.map(mk);   // 采集端已按位次装配的显示序行
  const starts = Object.keys(live.pages || {}).map(Number).sort((a, b) => a - b);
  if (!starts.length) return null;
  const rows = [], seen = new Set();
  for (const st of starts) for (const it of live.pages[st]) {
    const sid = String(it.stock_id || '').trim();
    if (!sid || seen.has(sid)) continue;
    seen.add(sid);
    rows.push(mk(it));
  }
  return rows;
}

function kplRenderStocks(){
  kplEnsureLead();
  const sq = (($('kplSecStockSearch') || {}).value || '').trim().toLowerCase();
  // 名单源优先级（fail-visible：源语义显式透出，不静默伪装）：
  // live 模式 2501 实时名单 > HTTP 层3 档（当日盘中上游 1020 时前端回退旧日期档，
  // 该回退为旧日收盘名单，必须显式标注，不得当今日实时池展示）
  const liveRows = kplPlateLiveRows(KPL.selected);
  const srcLive = !!(liveRows && liveRows.length);
  const batch = kplSortStockBatch((srcLive ? liveRows : (KPL.stockBatch || []))
    .filter(r => kplStockHit(r.name, r.code, sq)));
  const totalViewPages = Math.max(1, Math.ceil(batch.length / KPL_STOCK_VIEW_SIZE));
  if (KPL.stockViewPage >= totalViewPages) KPL.stockViewPage = totalViewPages - 1;
  if (KPL.stockViewPage < 0) KPL.stockViewPage = 0;
  const rows = batch.slice(KPL.stockViewPage * KPL_STOCK_VIEW_SIZE, (KPL.stockViewPage + 1) * KPL_STOCK_VIEW_SIZE);
  KPL.stockFace = rows.map(r => r.code);
  kplSyncFace();
  const hasMore = KPL.stockViewPage < totalViewPages - 1 || (!srcLive && KPL.stockBatchHasMore);
  const fb = srcLive ? '实时名单（2501 推送，App 同源；按涨幅列序取前 300 只）'
    : KPL.mode === 'live'
      ? '今日实时名单未到流 · 显示 ' + (KPL.stockEffDate || '?') + ' 收盘档（非今日实时池）'
      : (KPL.stockEffDate && KPL.stockEffDate !== KPL.date ? '已回退 ' + KPL.stockEffDate : '当日快照');
  $('kplStockPager').innerHTML = (!KPL.selected || (KPL.stockViewPage <= 0 && !hasMore)) ? '' :
    `<button ${KPL.stockViewPage <= 0 ? 'disabled' : ''} onclick="kplStockPage(${KPL.stockViewPage - 1})">上一页</button>`
    + `<span class="kpl-sub kpl-uni" title="${esc(fb)}；每页 ${KPL_STOCK_VIEW_SIZE} 行；共 ${batch.length} 只">第 ${KPL.stockViewPage + 1} / ${totalViewPages}${(!srcLive && KPL.stockBatchHasMore) ? '+' : ''} 页</span>`
    + `<button ${hasMore ? '' : 'disabled'} onclick="kplStockPage(${KPL.stockViewPage + 1})">下一页</button>`;
  if (!rows.length){
    $('kplStockTable').innerHTML = '<tbody><tr><td class="empty">'
      + (!KPL.selected ? '左侧点选板块查看成分股'
        : sq ? '无匹配成分股（搜索词无命中）'
        : KPL.mode === 'live' ? '今日实时名单未到流（2501 订阅中，到流后自动填充）；历史回看请切顶部日期'
        : '该板块暂无成分股返回（盘中可能尚未生成，稍后刷新或回看历史日）')
      + '</td></tr></tbody>';
    return;
  }
  const s = KPL.stockSort;
  const th = k => `<th class="sortable" onclick="kplStockSort('${k}')" title="点击排序">${esc(KPL_STOCK_SORTS[k])}${s.key === k ? (s.dir === 1 ? ' ▲' : ' ▼') : ''}</th>`;
  let html = '<thead><tr>' + Object.keys(KPL_STOCK_SORTS).map(th).join('') + '</tr></thead><tbody>';
  const leadPlate = (KPL.lead.map || {})[String(KPL.selected || '')] || null;
  for (const r of rows){
    const v = kplStockVals(r);
    const price = v.price, pct = v.pct, amount = v.amount;
    const mbuy = v.mbuy, msell = v.msell, mnet = v.mnet;
    const turnover = v.turnover, boardStatus = v.boardStr;
    const ztTur = v.zt_tur, ztTime = v.zt_time;   // 封单=2501 quotas[21]；涨停时间=2103 当日池行（未封股缺位）
    const liveMark = v.live ? ' title="实时推送行情"' : '';
    const sr = kplStockRank(r, leadPlate), ld = sr.legacy;
    const leadTitle = sr.source === 'zt_rank'
      ? (v.leadRank != null ? '身位：板块池按「涨幅」列排序的行位次（与 App 同序）' : '非当日涨停或曾涨停股，无身位')
      : ld
      ? `龙头身位 ${ld.label}（空间龙一：${ld.leader_basis === 'space_main' ? '主板' : ld.leader_basis === 'space_growth' ? '双创' : '—'}；` +
        `高度${ld.height ?? '?'}板 · 10日涨幅${ld.gain10 == null ? '无数据' : ld.gain10 + '%'}${ld.sealed_today ? '' : '；断板反包候选（今日未封）'}）`
      : kplLeadFallbackNote();
    html += `<tr><td class="kpl-uni">${esc(r.code)}</td><td>${esc(r.name)}</td>`
      + `<td><span class="badge b-purple"${leadTitle ? ` title="${esc(leadTitle)}"` : ''}>${esc(sr.source === 'zt_rank' ? (v.leadRank != null ? '龙' + kplCnNum(v.leadRank) : '--') : (ld ? ld.label : '--'))}</span></td>`
      + `<td class="kpl-uni"${liveMark}>${kfmtNum(price)}</td>`
      + `<td class="kpl-uni ${kcls(pct)}">${kfmtNum(pct) + (pct == null ? '' : '%')}</td>`
      + `<td class="kpl-uni">${kfmtNum(turnover, 1)}</td>`
      + `<td>${esc(boardStatus || '--')}</td>`
      + `<td class="kpl-uni" title="收盘封单额（2501 实时）">${kfmtAmt(ztTur)}</td>`
      + `<td class="kpl-uni" title="涨停时间（打板池当日行；未封股无此列）">${ztTime != null ? kplFmtHm(ztTime) : '--'}</td>`
      + `<td class="kpl-uni ${kcls(mnet)}">${kfmtAmt(mnet)}</td>`
      + `<td class="kpl-uni ${kcls(mbuy)}">${kfmtAmt(mbuy)}</td>`
      + `<td class="kpl-uni ${kcls(msell)}">${kfmtAmt(msell)}</td>`
      + `<td class="kpl-uni" title="量比（对比昨日同时段）">${kfmtNum(v.vr)}</td>`
      + `<td class="kpl-uni">${kfmtAmt(amount)}</td>`
      + `<td class="kpl-sub">${esc(v.concept.slice(0, 24))}</td></tr>`;
  }
  html += '</tbody>';
  $('kplStockTable').innerHTML = html;
}

function kplEnsureLead(){
  const d = KPL.date || KPL.today;
  if (!d) return;
  const m = KPL.lead;
  const now = Date.now();
  if (m.date === d && now - m.at < 45000) return;
  if (m.date === d && m.failedAt && now - m.failedAt < 45000) return;
  m.date = d; m.at = now; m.failedAt = null;
  jget(KPL_API + '/daban-lead?date=' + encodeURIComponent(d))
    .then(r => {
      if (!r || r.ok === false){
        m.map = {}; m.note = r && r.reason || 'no_lead_corpus'; m.failedAt = Date.now();
      } else {
        const map = {};
        for (const [pid, b] of Object.entries(r.lead_boards || {})){
          const byCode = {};
          for (const it of (b.items || [])) byCode[it.code] = it;
          map[pid] = byCode;
        }
        m.map = map; m.note = '';
      }
      kplRenderStocks();
    })
    .catch(() => { m.failedAt = Date.now(); m.note = '请求失败'; });
}

