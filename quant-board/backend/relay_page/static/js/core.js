// 捕获面：onerror/资源错误/unhandledrejection/console.warn/error；渲染全程 textContent
(function(){
  const ENTRIES = [], CAP = 500;
  const $id = id => document.getElementById(id);
  function fmt(v){
    if (v == null) return String(v);
    if (typeof v === 'string') return v;
    if (v instanceof Error) return v.message + (v.stack ? '\n' + v.stack.split('\n').slice(1, 4).join('\n') : '');
    try { return JSON.stringify(v); } catch (e) { return String(v); }
  }
  function render(){
    const counts = {error: 0, warn: 0, info: 0};
    for (const e of ENTRIES) if (counts[e.level] != null) counts[e.level]++;
    const c = $id('sbCounts');
    if (c) c.innerHTML =
      (counts.error ? '<span class="sb-badge err">✖ ' + counts.error + '</span>' : '')
      + (counts.warn ? '<span class="sb-badge warn">⚠ ' + counts.warn + '</span>' : '')
      + (counts.info ? '<span class="sb-badge info">ℹ ' + counts.info + '</span>' : '');
    const list = $id('sbList');
    if (list){
      list.textContent = '';
      for (const e of ENTRIES.slice().reverse()){
        const line = document.createElement('div'); line.className = 'sb-line';
        const t = document.createElement('span'); t.className = 'sb-t'; t.textContent = e.t;
        const lv = document.createElement('span'); lv.className = 'sb-lv ' + e.level; lv.textContent = e.level;
        const m = document.createElement('span'); m.className = 'sb-msg'; m.textContent = e.msg;
        line.append(t, lv, m); list.appendChild(line);
      }
    }
  }
  const THROTTLE_MS = 5 * 60 * 1000;   // 5 分钟内同级别同文本折叠 ×N
  const lastByKey = {};
  function sbLog(level, msg){
    const now = Date.now();
    const t = new Date().toLocaleTimeString('zh-CN', {hour12: false});
    let e = ENTRIES.find(x => x.level === level && x.msg === msg);
    if (e && now - (lastByKey[level + '\n' + msg] || 0) < THROTTLE_MS){
      e.n = (e.n || 1) + 1; e.t = t;
    } else {
      e = {level, msg, t, n: 1};
      ENTRIES.unshift(e); if (ENTRIES.length > CAP) ENTRIES.length = CAP;
    }
    lastByKey[level + '\n' + msg] = now;
    render();
    if (level === 'error' || level === 'warn'){
      const last = $id('sbLast');
      if (last){ last.textContent = (e.n > 1 ? '×' + e.n + ' ' : '') + msg;
        last.classList.remove('sb-flash'); void last.offsetWidth; last.classList.add('sb-flash'); }
    }
  }
  window.sbLog = sbLog;
  window.sbToggle = function(){ $id('sbBar').classList.toggle('sb-open');
    $id('sbToggle').textContent = $id('sbBar').classList.contains('sb-open') ? '▼ 收起' : '▲ 日志';
    if ($id('sbBar').classList.contains('sb-open')) render(); };
  window.sbClear = function(){ ENTRIES.length = 0; render(); $id('sbLast').textContent = ''; };
  // console.warn/error 拦截（保留原行为）
  for (const lv of ['warn', 'error']){
    const orig = console[lv].bind(console);
    console[lv] = function(){ sbLog(lv, Array.prototype.map.call(arguments, fmt).join(' ')); orig.apply(console, arguments); };
  }
  window.addEventListener('error', ev => {
    if (ev.message) sbLog('error', (ev.message || '') + ' @' + (ev.filename || '').split('/').pop() + ':' + ev.lineno + ':' + ev.colno);
    else if (ev.target && ev.target !== window) sbLog('error', '资源加载失败：' + (ev.target.tagName || '') + ' ' + (ev.target.src || ev.target.href || ''));
  }, true);
  window.addEventListener('unhandledrejection', ev => {
    const r = ev.reason;
    sbLog('error', '未处理 Promise 拒绝：' + fmt(r && r.message ? r.message : r));
  });
})();
const $ = id => document.getElementById(id);
const STATE = { series: [], day: null, slots: [], rawSlots: [], eod: null, labels: null, dieban: null,
  rise: null,
  tlData: { loading: false, error: null, doc: null, rows: [] },
                        // 题材龙头台账：区间内全部龙头-日
  labelEntries: [], labelUi: { openKey: null, mode: 'detail', q1: '', q2: '' },
  // tlUi=筛选/展开/分页，tlSort=表头排序，tlNarr=语料懒拉缓存
  tlUi: { q: '', board: '', choice: '', stage: '',
          outcome: '', cycle: '', cont: '', head: '', openKey: null, page: 1,
          // 明细卡 mode=详细/原始JSON；q1/q2=请求/响应筛选
          mode: 'detail', q1: '', q2: '' },
  tlSort: { key: 'date', dir: -1 },
  tlNarr: {},           // code→{narrative,questionsRaw} 懒拉缓存（null=请求中）
  alData: { loading: false, error: null, doc: null, rows: [] },
  alUi: { q: '', openKey: null, page: 1, mode: 'detail', q1: '', q2: '',
          board: [], boardDDOpen: false, source: [], sourceDDOpen: false,
          choice: [], choiceDDOpen: false, evid: [], evidDDOpen: false,
          shape: [], shapeDDOpen: false, carry: [], carryDDOpen: false,
          hard: [], hardDDOpen: false, outcome: [], outcomeDDOpen: false,
          openVs: [], openVsDDOpen: false,
          absorb: [], absorbDDOpen: false, follow: [], followDDOpen: false },
  alSort: { key: 'max', dir: -1 },
  alNarr: {},
  alSeries: {},   // [date]→{loading}|{doc}|{error} 缓存
  diebanEntries: [], diebanUi: { openKey: null },
  riseEntries: [], riseUi: { openKey: null },
  slotEntries: [], relayEntries: [],
  detailUi: { slot: { openKey: null, mode: 'detail', q1: '', q2: '' }, relay: { openKey: null, mode: 'detail', q1: '', q2: '' } },
  relayDocs: {},  // date→当日连板指数完整存档（展开懒拉）
                  // 三态：undefined=未拉；{__err:true}=失败可重试；对象/null=已拉（null=无档）
  rerunBusy: null,       // 重跑中的 entry key；非 null 全局禁用重跑（防并发）
  rerunMsg: null,
  bandRefresh: null,     // 分带表刷新任务态（零模型调用，页面轮询）
  bandRefreshTimer: null,
  labelFilter: { q: '', board: '', height: '', driver: '', depth: '', fresh: '', buy: '', scope: 'zt' },
  diebanFilter: { q: '', board: '', scope: 'neg', streak: '', draw: '' },
  riseFilter: { q: '', board: '', scope: 'neg', streak: '' },
  relayFilter: { phase: '', momentum: '', wzs: '', ladder: '', money: '', zone: '' },
  relayFocus: null,
  hitFilter: 'toxic',
  view: 'overview', relayView: 'phase',   // 当前一级视图/连板指数子视图
  phaseRange: null,   // 相位分线局部日期区间（仅相位分线页消费）
  relayBack: null,    // 预设回退点（再点恢复上次区间）
  relayPreset: null,
  relaySort: { key: 'date', dir: -1 },
  relayPage: 1,
  nodesData: null, nodesUi: { node: '', q: '', open: {} },
  cycleData: null,
  labelSort: { key: 'lead', dir: -1 },
  diebanSort: { key: 'pctChange', dir: 1 },
  riseSort: { key: 'pctChange', dir: -1 } };

// 个股搜索首字母匹配：代码→拼音首字母映射惰性拉取 ：8000 /api/stocks/initials
// （单一源 stock_names.pinyinInitials，名称派生字段）；取数失败 60s 内不重试。
// 映射缺席该股/未就绪 → 退回名称/代码匹配，不伪装命中；映射就绪后重绘当前视图。
const STK_INI = { map: null, loading: false, failedAt: 0 };
function stkIniEnsure(){
  if (STK_INI.map || STK_INI.loading) return;
  if (Date.now() - STK_INI.failedAt < 60000) return;
  STK_INI.loading = true;
  fetch('http://127.0.0.1:8000/api/stocks/initials')
    .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
    .then(j => {
      STK_INI.map = (j && j.map) || {}; STK_INI.loading = false;
      stkIniRepaint();
    })
    .catch(() => { STK_INI.loading = false; STK_INI.failedAt = Date.now(); });
}
function stkIniRepaint(){
  if (typeof STATE === 'undefined') return;
  if (STATE.view === 'kplstock') kplDabanRender(KPL.dabanView);
  else if (STATE.view === 'kpl') kplRenderStocks();
  else if (STATE.view === 'kpltrial') atRender();
  else if (STATE.view === 'kplfk') fkRender();
  else if (STATE.view === 'kpllive') kplLiveRender();
  else if (STATE.view === 'relay' && STATE.relayView === 'auction') alRenderRows();
}
// 个股行搜索统一出口：名称/代码包含外，拉丁字母词命中拼音首字母（含子串）
function kplStockHit(name, code, q){
  if (!q) return true;
  const cd = String(code || '');
  if (String(name || '').toLowerCase().includes(q) || cd.toLowerCase().includes(q)) return true;
  if (!/[a-z]/.test(q)) return false;
  stkIniEnsure();
  const ini = STK_INI.map ? STK_INI.map[cd.slice(-6)] : null;
  return !!(ini && ini.includes(q));
}

