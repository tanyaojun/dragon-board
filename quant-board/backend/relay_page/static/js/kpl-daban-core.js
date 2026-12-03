// ════ KPL 行情 · 个股行情（六模式页内切换） ════
// 数据链：collector 订阅 2103×6（pidType 8/0/6/1/2/3）→快照→/daban-list 透传；REST 4s+WS 即时覆盖
const DABAN_PAGES = {
  kplbid: {
    pid: 8, title: '集合竞价', p: 'kplStock',
    // pid=8 无 plate_id（pos21 仅涨停池下发），左表无强度/量比列
    sumCols: ['bidding_net', 'bidding_amount'],   // 左表板块聚合合计列
  },
  kplsoon: {
    pid: 0, title: '即将涨停', p: 'kplStock',
    // 即将涨停页签列序（17,4,5,11,12,13,14,15）
    cols: [
      {key: 'price', label: '现价', fmt: 'num'},
      {key: 'pct', label: '涨幅', fmt: 'pct'},
      {key: 'speed', label: '涨速', fmt: 'num'},
      {key: 'plate', label: '板块', fmt: 'plate'},
      {key: 'main_net', label: '主力净额', fmt: 'amt'},
      {key: 'amount', label: '成交额', fmt: 'amt'},
      {key: 'real_turnover', label: '实际换手', fmt: 'pct'},
      {key: 'real_float', label: '实际流通', fmt: 'amt'},
    ],
    sumCols: ['main_net', 'amount'],
  },
  kplvane: {
    pid: 6, title: '风向标', p: 'kplStock',
    cols: [
      {key: 'pct', label: '涨幅', fmt: 'pct'},
      {key: 'speed', label: '涨速', fmt: 'pct'},
      {key: 'plate', label: '板块', fmt: 'plate'},
      {key: 'main_net', label: '主力净额', fmt: 'amt'},
      {key: 'amount', label: '成交额', fmt: 'amt'},
      {key: 'real_turnover', label: '实际换手', fmt: 'pct'},
      {key: 'real_float', label: '实际流通', fmt: 'amt'},
    ],
    sumCols: ['main_net', 'amount'],
  },
  kplzt: {
    pid: 1, title: '涨停池', p: 'kplStock',
    aggKey: 'zt_reason',
  },
  kplzb: {
    pid: 2, title: '炸板池', p: 'kplStock',
    sumCols: ['main_net', 'amount'],
    sumLabels: {main_net: '主力净额', amount: '成交额'},
    plateExact: true,
  },
  kpldt: {
    pid: 3, title: '跌停池', p: 'kplStock',
    sumCols: ['main_net', 'amount'],
    sumLabels: {main_net: '主力净额', amount: '成交额'},
    plateExact: true,
  },
};
let kplDabanPoll = null;

// 个股列表分页：六模式共用一张表，页态按 view 记忆（切模式/筛选/选板/排序/回实时回 0）
const KPL_DABAN_STOCK_PAGE_SIZE = 20;
function kplDabanPaginate(view, rows){
  const totalPages = Math.max(1, Math.ceil(rows.length / KPL_DABAN_STOCK_PAGE_SIZE));
  let page = KPL.dabanStockPage[view] || 0;
  if (page >= totalPages) page = totalPages - 1;
  if (page < 0) page = 0;
  KPL.dabanStockPage[view] = page;
  const pager = $('kplDabanStockPager');
  if (pager) pager.innerHTML = (rows.length <= KPL_DABAN_STOCK_PAGE_SIZE) ? ''
    : `<button ${page <= 0 ? 'disabled' : ''} onclick="kplDabanPageGo('${view}',${page - 1})">上一页</button>`
      + `<span class="kpl-sub kpl-uni">第 ${page + 1} / ${totalPages} 页</span>`
      + `<button ${page >= totalPages - 1 ? 'disabled' : ''} onclick="kplDabanPageGo('${view}',${page + 1})">下一页</button>`;
  return rows.slice(page * KPL_DABAN_STOCK_PAGE_SIZE, (page + 1) * KPL_DABAN_STOCK_PAGE_SIZE);
}
function kplDabanPageGo(view, p){
  KPL.dabanStockPage[view] = Math.max(0, p);
  kplDabanRender(view);
}
function kplDabanPageReset(view){ KPL.dabanStockPage[view] = 0; }

function kfmtDaban(v, fmt){
  if (v == null || v === '') return '--';
  if (typeof v === 'number'){
    if (fmt === 'amt') return kfmtAmt(v);
    if (fmt === 'pct') return v.toFixed(2) + '%';
    if (fmt === 'pctn') return v.toFixed(1) + '%';   // 中性百分比（竞昨比不涨红绿跌）
    if (fmt === 'num') return kfmtNum(v);
    return String(v);
  }
  return String(v);   // 带单位字符串（亿/万）原样展示，不猜换算
}
function kclsDaban(v){
  const n = typeof v === 'number' ? v : parseFloat(v);
  return Number.isFinite(n) ? (n > 0 ? 'kpl-up' : n < 0 ? 'kpl-down' : '') : '';
}
function kplDabanSetSort(view, key){
  const s = KPL.dabanSort[view] || (KPL.dabanSort[view] = {key: null, dir: -1});
  if (s.key === key) s.dir = -s.dir;
  else { s.key = key; s.dir = -1; }
  kplDabanPageReset(view);
  kplDabanRender(view);
}
function kplDabanSelect(view, plate){
  KPL.dabanPlate[view] = (plate && KPL.dabanPlate[view] !== plate) ? plate : '';
  kplDabanPageReset(view);
  kplDabanRender(view);
}
async function kplDabanEnter(view){
  KPL.dabanView = view;
  kplDabanReportVisible();   // 2026-12-03 daban_refresh 单页可见：进页/切模式上报可见页
  // 日期归口全局：进页按顶部日期对齐实时/历史（切子模式同样重对齐，口径一致）
  const sel = kplSelDate();
  KPL.dabanMode[view] = sel === KPL.today ? 'live' : 'history';
  KPL.dabanDate[view] = sel === KPL.today ? '' : sel;
  kplStockChrome();
  kplDabanRender(view);      // 先用已有快照渲染（切模式即时响应）
  kplDabanFetch(view);
  if (!kplDabanPoll){
    kplDabanPoll = setInterval(() => {
      if (STATE.view !== DABAN_PAGE){ clearInterval(kplDabanPoll); kplDabanPoll = null; return; }
      kplDabanReportVisible();   // 30s 心跳维持可见页上报 TTL
      if (KPL.dabanMode[KPL.dabanView] !== 'live') return;
      kplDabanFetch(KPL.dabanView);
    }, 4000);
  }
}
let kplDabanVisibleLast = {pid: null, ts: 0};
function kplDabanReportVisible(pidOpt){
  // daban_refresh 单页可见（2026-12-03）：上报当前可见 2103 页签 → collector
  // POST /api/kpl/daban-visible {pid}。个股行情页不传参（取当前模式），
  // 竞价试盘页传 8。静默失败不影响页面（采集侧有轮转兑底）。
  let pid = pidOpt;
  if (pid == null){
    const conf = DABAN_PAGES[KPL.dabanView];
    if (!conf || STATE.view !== DABAN_PAGE) return;
    pid = conf.pid;
  }
  const now = Date.now();
  if (kplDabanVisibleLast.pid === pid && now - kplDabanVisibleLast.ts < 25000) return;
  kplDabanVisibleLast = {pid, ts: now};
  jpost('/api/kpl/daban-visible', {pid}).catch(() => {});
}
const DABAN_ARCHIVE_VIEWS = ['kplzt', 'kplbid', 'kplzb', 'kpldt'];
function kplStockChrome(){
  const view = KPL.dabanView;
  const conf = DABAN_PAGES[view];
  if (!conf) return;
  const btns = $('kplStockModeBtns');
  if (btns){
    btns.innerHTML = DABAN_VIEWS.map(v => `<button class="kpl-modebtn${v === view ? ' on' : ''}"`
      + ` title="${esc(DABAN_PAGES[v].title)}"`
      + ` onclick="kplStockSetMode('${v}')">${esc(DABAN_PAGES[v].title)}</button>`).join('');
  }
  // 数据源/回退日标注由 kplDabanModeLabel 承载（右表标题）
}
function kplStockSetMode(mode){
  if (!DABAN_PAGES[mode] || KPL.dabanView === mode) return;
  KPL.dabanView = mode;
  for (const id of ['kplStockPlateSearch', 'kplStockSearch']){
    const el = $(id); if (el) el.value = '';
  }
  kplDabanPageReset(mode);
  kplRenderMarketKpi();
  kplDabanEnter(mode);
  kplFitHeight('#tab-kplstock .kpl-layout');
}
function kplDabanModeLabel(view){
  if (KPL.dabanMode[view] === 'history') return '历史 ' + (KPL.dabanDate[view] || '');
  const fb = KPL.dabanFallback[view];
  if (fb && !fb.miss && fb.date) return '实时无快照·回退存档 ' + fb.date;
  return '实时';
}
async function kplDabanFetch(view){
  const conf = DABAN_PAGES[view];
  const hist = KPL.dabanMode[view] === 'history';
  if (DABAN_ARCHIVE_VIEWS.includes(view) && hist) return kplDabanArchiveHistory(view, KPL.dabanDate[view] || KPL.today);
  if (KPL.dabanFetching[view]) return;
  KPL.dabanFetching[view] = true;
  const url = hist
    ? KPL_API + '/daban-list-history?date=' + KPL.dabanDate[view] + '&pid_type=' + conf.pid
    : KPL_API + '/daban-list?pid_type=' + conf.pid;
  try {
    const resp = await fetch(url);
    const r = await resp.json().catch(() => ({ok: false, reason: 'HTTP ' + resp.status}));
    if (r.ok){
      KPL.daban[conf.pid] = r;
      KPL.dabanFallback[view] = null;
    } else if (!hist){
      // 实时无 2103 快照→回退本地存档（不空白）
      await kplDabanLiveFallback(view, r);
    }
    if (dabanOn(view)) kplDabanRender(view);
    if (r.ok && view === 'kplbid') kplDabanEnsureBasis(r, view);
    kplDabanBanner(view, r.ok ? (hist && r.note ? r.note : '') : (r.reason || '读取失败') + (r.error ? '：' + r.error : '') + (r.note ? '：' + r.note : ''));
  } catch (e){
    if (dabanOn(view)) kplDabanRender(view);
    kplDabanBanner(view, (hist ? '历史' : '快照') + '请求失败：' + (e.message || e));
  } finally {
    KPL.dabanFetching[view] = false;
  }
}
async function kplDabanLiveFallback(view, r){
  if (!DABAN_ARCHIVE_VIEWS.includes(view)) return;
  const fb = KPL.dabanFallback[view];
  const snap = KPL.daban[DABAN_PAGES[view].pid];
  if (!fb && snap && snap.ok && !snap.fromArchive) return;
  if (fb && Date.now() - fb.at < 60000) return;
  await kplDabanArchiveHistory(view, KPL.today, {fallback: true, reason: (r && r.reason) || 'no_live_snapshot'});
  if (dabanOn(view)) kplStockChrome();
}
function kplDabanDateChange(view){
  const conf = DABAN_PAGES[view];
  const v = kplSelDate();
  if (v === KPL.today){ kplDabanBackToLive(view); return; }
  KPL.dabanMode[view] = 'history';
  KPL.dabanDate[view] = v;
  kplDabanPageReset(view);
  kplStockChrome();
  kplRenderMarketKpi();
  if (DABAN_ARCHIVE_VIEWS.includes(view)){ kplDabanArchiveHistory(view, v); return; }
  kplDabanFetch(view);
}
function kplDabanBackToLive(view){
  // 实时态就地恢复（仅内部调用：进页/日期归一时）
  KPL.dabanMode[view] = 'live';
  KPL.dabanDate[view] = '';
  kplDabanPageReset(view);
  kplStockChrome();
  kplRenderMarketKpi();
  kplDabanFetch(view);
}
function kplDabanBanner(view, msg){
  if (!msg) return;
  const key = view + '|' + msg;
  const at = KPL.dabanBannerAt[key] || 0;
  if (Date.now() - at >= 60000){
    KPL.dabanBannerAt[key] = Date.now();
    if (window.sbLog) sbLog('error', '[涨停复盘] ' + msg);
  }
}

function kplLhbBanner(msg){
  if (msg && window.sbLog) sbLog('warn', '[龙虎榜] ' + msg);
}
function kplFmtYi(v){                     // 元→亿（只接受纯数值串，防预格式化串错量级）
  const s = String(v);
  if (!/^-?\d+(\.\d+)?$/.test(s)) return '--';
  const n = parseFloat(s);
  return Number.isFinite(n) ? (n / 1e8).toFixed(2) + '亿' : '--';
}
function kplFmtVal(v, suf){
  if (v === null || v === undefined || v === '') return '--';
  return esc(String(v)) + (suf || '');
}
