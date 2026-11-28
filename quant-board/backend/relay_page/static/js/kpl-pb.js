// KPL 板块竞价（App PlateBiddingChangeFragment + PlateBiddingActivity PC 复刻）
// 数据源：/api/kpl/plate-bidding（三段异动，App GetBKJJ_W36）+
//         /api/kpl/plate-bidding-stocks（板块个股，App GetBKJJBL）。
// App 合同：页面可见期 3s 定时重请求（MVPTimerTask 3000ms，滚动暂停/静止恢复）；
// 历史日期=单发不轮询；左表排序为客户端三列切换（竞价爆量[2]/异动金额[3]/主力净额[5]），
// 右表排序为服务端合同（Type/Order 参数，App 表头点击同款）。
const PB = {sections: [], day: null, state: null, mode: 'realtime', error: null, seq: 0,
            loading: false, pollTimer: null, pollLast: 0, fetchedAt: 0,
            sel: '', selName: '', filter: 1,
            sort: {type: 1, order: 1},   // 右表服务端排序：默认竞价量比(Type=1) Order=1
            secSort: {col: 2, dir: -1},  // 左表客户端排序：默认竞价爆量降序（App 同款）
            stocks: [], stockCount: 0, hasMore: false, stockLoading: false, stockSeq: 0,
            stocksKey: '', stocksStale: false, lastStockErrorLogged: '',
            vipLocked: false, stockError: null, stockSource: '', stockArchivedAt: ''};
const PB_COL_NAMES = {2: '竞价爆量', 3: '异动金额', 5: '主力净额'};
// 右表列定义：key=字段名 label=列名 serverType=服务端排序列（资产 PlateBiddingDynamicQuota）
const PB_STOCK_COLS = [
  ['bid_ratio', '竞价量比', 1], ['bid_amount', '竞价金额', 3], ['bid_pct', '竞价涨幅', 4],
  ['pct', '实时涨幅', 6], ['bid_net', '竞价净额', 5], ['bid_turnover', '竞价换手', 7],
  ['real_float', '实际流通', 2], ['plate', '所属板块', 0], ['boards', '连板', 0]];
function pbIsToday(){
  const sel = ($('pbDate').value || '').trim();
  if (!sel) return true;
  const n = new Date();
  const today = n.getFullYear() + '-' + String(n.getMonth() + 1).padStart(2, '0')
    + '-' + String(n.getDate()).padStart(2, '0');
  return sel === today;
}
// App=页面可见期 3s；PC：交易时段 3s，页面隐藏/非交易时段 60s 心跳（历史日不轮询）
function pbPollInterval(){
  if (!pbIsToday()) return 0;
  if (document.hidden) return 60000;
  const n = new Date(), hm = n.getHours() * 60 + n.getMinutes();
  const inSession = (hm >= 9 * 60 && hm < 11 * 60 + 35) || (hm >= 12 * 60 + 55 && hm < 15 * 60 + 35);
  return inSession ? 3000 : 60000;
}
function pbEnter(){
  pbLoad();
  pbLoadStocks();
  if (!PB.pollTimer) PB.pollTimer = setInterval(pbPollTick, 1000);
  kplFitHeight('#tab-kplpb .kpl-layout');
}
function pbLeave(){ if (PB.pollTimer){ clearInterval(PB.pollTimer); PB.pollTimer = null; } }
function pbPollTick(){
  if (STATE.view !== 'kplpb'){ pbLeave(); return; }
  const iv = pbPollInterval();
  if (!iv) return;
  const now = Date.now();
  if (now - PB.pollLast < iv) return;
  PB.pollLast = now;
  if (!PB.loading) pbLoad();
  if (!PB.stockLoading && PB.sel) pbLoadStocks();
}
function pbDateChange(){
  // 选「今天」=实时语义（App 日期切换仅历史日，上游对 Day=今天拒答）：归一化回实时
  const v = ($('pbDate').value || '').trim();
  if (v && pbIsToday()) $('pbDate').value = '';
  PB.sel = ''; PB.selName = ''; PB.stocks = [];
  PB.stockError = null; PB.hasMore = false; PB.stocksKey = ''; PB.stocksStale = false;
  pbLoad(true);
}
function pbBackToLatest(){ $('pbDate').value = ''; PB.sel = ''; PB.selName = ''; PB.stocks = []; pbLoad(true); }
async function pbLoad(force){
  // force=true：用户切日期/回最新强制重拉（在途旧响应靠 seq 丢弃，不静默吞掉切日请求）
  if (PB.loading && !force) return;
  PB.loading = true;
  const seq = ++PB.seq;
  const date = ($('pbDate').value || '').trim();
  let r = null;
  try { r = await jget(KPL_API + '/plate-bidding' + (date ? '?date=' + encodeURIComponent(date) : '')); }
  catch (e){ r = {ok: false, degraded: true, reason: '读口失败：' + (e && e.message ? e.message : e)}; }
  if (seq !== PB.seq) return;
  PB.loading = false;
  PB.sections = (r && r.sections) || [];
  PB.day = (r && r.day) || null;
  PB.state = (r && r.state) != null ? r.state : null;
  PB.mode = (r && r.mode) || (date ? 'history' : 'realtime');
  PB.error = (r && (r.ok === false || r.degraded)) ? (r.reason || '数据暂不可用') : null;
  PB.fetchedAt = Date.now();
  if (PB.sel && !pbFindPlate(PB.sel)){ PB.sel = ''; PB.selName = ''; PB.stocks = []; }
  pbRender();
  if (PB.sel) pbLoadStocks();
}
function pbFindPlate(pid){
  for (const s of PB.sections)
    for (const it of (s.items || []))
      if (it.plate_id === pid) return it;
  return null;
}
// 左表列排序（App PlateChangeStockListAdapter 客户端排序同款：2/3/5 三列切换）
function pbSetSecSort(col){
  if (PB.secSort.col === col) PB.secSort.dir = -PB.secSort.dir;
  else { PB.secSort.col = col; PB.secSort.dir = -1; }
  pbRender();
}
function pbNum(v){ const n = parseFloat(v); return Number.isFinite(n) ? n : null; }
// 竞价爆量：上游 raw="4"，App 同屏显示「4倍」（数值补倍后缀，非数值原样）
function pbBurstLabel(v){ const n = pbNum(v); return n == null ? String(v ?? '--') : n + '倍'; }
function pbSecSortCompare(a, b){
  const k = PB.secSort.col, d = PB.secSort.dir;
  const key = k === 2 ? 'bid_burst' : k === 3 ? 'change_amount' : 'main_net';
  const va = k === 2 ? pbNum(a.bid_burst) : a[key];
  const vb = k === 2 ? pbNum(b.bid_burst) : b[key];
  if (va == null && vb == null) return String(a.name).localeCompare(String(b.name), 'zh');
  if (va == null) return 1;
  if (vb == null) return -1;
  return d * ((va - vb) || String(a.name).localeCompare(String(b.name), 'zh'));
}
function pbSelect(pid, name){
  if (PB.sel === pid){ PB.sel = ''; PB.selName = ''; PB.stocks = []; }
  else {
    PB.sel = pid; PB.selName = name || pid;
    // 切板块先清旧板块行（防在途/历史模式下旧数据挂新标题），再强制重拉
    PB.stocks = []; PB.stockError = null; PB.hasMore = false; PB.stocksKey = ''; PB.stocksStale = false;
  }
  pbRender();
  pbLoadStocks(false, true);
}
function pbRender(){
  if (STATE.view !== 'kplpb') return;
  const q = ($('pbPlateSearch').value || '').trim().toLowerCase();
  const heads = '<thead><tr><th>#</th><th>板块</th>'
    + Object.entries(PB_COL_NAMES).map(([col, label]) => {
        const mark = PB.secSort.col === Number(col) ? (PB.secSort.dir > 0 ? ' ▲' : ' ▼') : '';
        return `<th style="cursor:pointer" onclick="pbSetSecSort(${col})">${label}${mark}</th>`;
      }).join('') + '</tr></thead>';
  let pn = 0, rowsN = 0, html = '';
  const emptyRow = (span, msg) => `<tr><td class="empty" colspan="${span}">${esc(msg)}</td></tr>`;
  for (const s of PB.sections){
    html += `<tr class="pb-sec"><td colspan="5">${esc(s.title)}</td></tr>`;
    let items = (s.items || []).slice();
    if (q) items = items.filter(it => String(it.name || '').toLowerCase().includes(q)
      || String(it.plate_id || '').includes(q));
    items.sort(pbSecSortCompare);
    if (!items.length){
      html += emptyRow(5, q ? '无匹配板块（过滤词无命中）' : (s.empty || '暂无任何信息'));
      continue;
    }
    for (const it of items){
      pn++;
      const on = PB.sel === it.plate_id ? ' class="on"' : '';
      const mn = pbNum(it.main_net);
      html += `<tr${on} onclick="pbSelect('${js(it.plate_id)}', '${js(it.name)}')">`
        + `<td class="kpl-uni">${pn}</td>`
        + `<td>${esc(it.name || '--')}<div class="kpl-sub kpl-uni">${esc(it.plate_id || '')}</div></td>`
        + `<td class="kpl-uni">${esc(pbBurstLabel(it.bid_burst))}</td>`
        + `<td class="kpl-uni">${it.change_amount != null ? kfmtAmt(it.change_amount) : '--'}</td>`
        + `<td class="kpl-uni ${kcls(mn)}">${mn != null ? kfmtAmt(mn) : '--'}</td></tr>`;
      rowsN++;
    }
  }
  $('pbPlateTable').innerHTML = PB.sections.length
    ? heads + '<tbody>' + html + '</tbody>'
    : '<tbody>' + emptyRow(5, PB.error ? '数据暂不可用：' + PB.error : '等待板块竞价数据') + '</tbody>';
  if (PB.error && window.sbLog) sbLog('error', '[板块竞价] ' + PB.error);
  pbRenderStocks();   // 日期切换/降级后同步重渲染右表（防选中态残留旧个股）
  kplFitHeight('#tab-kplpb .kpl-layout');
}
function pbSetFilter(v){
  PB.filter = v;
  PB.stocks = []; PB.stockError = null; PB.hasMore = false; PB.stocksKey = ''; PB.stocksStale = false;
  pbLoadStocks(false, true);
}
function pbSortStock(type){
  if (!type) return;
  if (PB.sort.type === type) PB.sort.order = PB.sort.order === 1 ? 0 : 1;
  else { PB.sort.type = type; PB.sort.order = 1; }
  PB.stocks = []; PB.stockError = null; PB.hasMore = false; PB.stocksKey = ''; PB.stocksStale = false;
  pbLoadStocks(false, true);
}
// 右表请求维度（同键才可在降级时保留旧快照，不同键必清防串板）
function pbStocksKey(){
  const date = ($('pbDate').value || '').trim();
  return [PB.sel, PB.filter, PB.sort.type, PB.sort.order, date].join('|');
}
async function pbLoadStocks(append, force){
  // force=true：用户切板块/金额档/排序强制重拉（在途旧响应靠 stockSeq 丢弃，不静默吞掉）
  if (!PB.sel || (PB.stockLoading && !force)) return;
  PB.stockLoading = true;
  const seq = ++PB.stockSeq;
  const date = ($('pbDate').value || '').trim();
  const index = append ? PB.stocks.length : 0;
  const key = pbStocksKey();
  const qs = `plate=${encodeURIComponent(PB.sel)}&filter=${PB.filter}&type_=${PB.sort.type}`
    + `&order_=${PB.sort.order}&index=${index}&count=30`
    + (date ? `&date=${encodeURIComponent(date)}` : '');
  let r = null;
  try { r = await jget(KPL_API + '/plate-bidding-stocks?' + qs); }
  catch (e){ r = {ok: false, degraded: true, reason: '读口失败：' + (e && e.message ? e.message : e)}; }
  if (seq !== PB.stockSeq) return;
  PB.stockLoading = false;
  PB.stockError = (r && (r.ok === false || r.degraded)) ? (r.reason || '数据暂不可用') : null;
  PB.vipLocked = !!(r && r.vip_locked);
  PB.stockSource = (r && r.source) || '';
  PB.stockArchivedAt = (r && r.archived_at) || '';
  if (PB.stockError && window.sbLog && PB.lastStockErrorLogged !== PB.stockError){
    sbLog('error', '[板块竞价·个股] ' + PB.stockError);
    PB.lastStockErrorLogged = PB.stockError;
  }
  if (append){
    const seen = new Set(PB.stocks.map(x => x.stock_id));
    for (const it of (r.items || [])) if (!seen.has(it.stock_id)) PB.stocks.push(it);
  } else if (PB.stockError && PB.stocksKey === key && PB.stocks.length){
    PB.stocksStale = true;   // 同请求维度降级：保留上次快照（标题标注），不清空已展示数据
  } else {
    PB.stocks = (r && r.items) || [];
    PB.stocksKey = key;
    PB.stocksStale = false;
    PB.lastStockErrorLogged = '';
  }
  PB.hasMore = !!(r && (r.items || []).length >= (r.count || 30));
  PB.fetchedAt = Date.now();
  pbRenderStocks();
}
function pbLoadMore(){ pbLoadStocks(true); }
function pbRenderStocks(){
  if (STATE.view !== 'kplpb') return;
  // 状态栏固定页名；错误/降级/VIP 锁经底部日志条与右表标题披露
  $('pbStats').textContent = '板块竞价';
  $('pbMoreBtn').style.display = PB.sel && PB.hasMore && !PB.stockLoading ? '' : 'none';
  const lock = PB.vipLocked || PB.state === 0;
  const hist = !pbIsToday();
  const archTag = hist && PB.stockSource === 'archive' && PB.stockArchivedAt
    ? ` · 归档 ${String(PB.stockArchivedAt).slice(11, 16)}`
    : (hist && PB.stockSource === 'upstream' ? ' · 上游无历史归档' : '');
  $('pbStockTitle').textContent = (PB.sel ? `${PB.selName} · 竞价个股` : '点左侧板块查看竞价个股')
    + (lock ? ' · VIP锁(State=0)' : '')
    + (PB.stocksStale ? ' · 刷新失败，展示上次快照' : '')
    + archTag;
  const sq = ($('pbStockSearch').value || '').trim().toLowerCase();
  let rows = PB.stocks.slice();
  if (sq) rows = rows.filter(r => kplStockHit(r.name, r.stock_id, sq)
    || String(r.plate || '').toLowerCase().includes(sq));
  let html = '<thead><tr><th>代码</th><th>名称</th>'
    + PB_STOCK_COLS.map(([k, label, st]) => {
        if (!st) return `<th>${label}</th>`;
        const mark = PB.sort.type === st ? (PB.sort.order === 1 ? ' ▼' : ' ▲') : '';
        return `<th style="cursor:pointer" onclick="pbSortStock(${st})">${label}${mark}</th>`;
      }).join('') + '</tr></thead><tbody>';
  for (const r of rows){
    const tags = [];
    if (pbNum(r.label_type)) tags.push('<span class="badge" style="background:#fee2e2;color:#b91c1c" title="融资标的（labelType≠0）">融</span>');
    for (const t of String(r.gang_name || '').split(/[、,，\s]+/))
      if (t) tags.push(`<span class="badge" style="background:#fef9c3;color:#a16207">${esc(t)}</span>`);
    html += `<tr>`
      + `<td class="kpl-uni">${esc(r.stock_id || '--')}</td>`
      + `<td>${esc(r.name || '--')}${tags.length ? ' ' + tags.join(' ') : ''}</td>`
      + `<td class="kpl-uni">${r.bid_ratio != null ? kfmtNum(r.bid_ratio) : '--'}</td>`
      + `<td class="kpl-uni">${r.bid_amount != null ? kfmtAmt(r.bid_amount) : '--'}</td>`
      + `<td class="kpl-uni ${kcls(r.bid_pct)}">${r.bid_pct != null ? kfmtNum(r.bid_pct) + '%' : '--'}</td>`
      + `<td class="kpl-uni ${kcls(r.pct)}">${r.pct != null ? kfmtNum(r.pct) + '%' : '--'}</td>`
      + `<td class="kpl-uni ${kcls(r.bid_net)}">${r.bid_net != null ? kfmtAmt(r.bid_net) : '--'}</td>`
      + `<td class="kpl-uni">${r.bid_turnover != null ? kfmtNum(r.bid_turnover) + '%' : '--'}</td>`
      + `<td class="kpl-uni">${r.real_float != null ? kfmtAmt(r.real_float) : '--'}</td>`
      + `<td class="kpl-sub">${esc(String(r.plate || '').trim().replace(/\n|、/g, ' · ').slice(0, 24) || '--')}</td>`
      + `<td class="kpl-uni">${esc(r.boards || '--')}</td></tr>`;
  }
  const emptyMsg = !PB.sel ? '点左侧板块查看竞价个股'
    : PB.stockLoading && !rows.length ? '加载中…'
    : PB.stockError ? '数据暂不可用：' + PB.stockError
    : lock ? 'VIP 锁（State=0，上游仅回模糊名单）'
    : (rows.length ? ''
    : hist && PB.stockSource === 'upstream' ? '该日无自建归档（上游不提供历史个股，归档由盘中累积）'
    : (sq ? '无匹配个股（搜索词无命中）' : '该板块暂无竞价个股（金额档过滤或竞价未开始）'));
  $('pbStockTable').innerHTML = rows.length ? html + '</tbody>'
    : `<tbody><tr><td class="empty">${esc(emptyMsg)}</td></tr></tbody>`;
}
