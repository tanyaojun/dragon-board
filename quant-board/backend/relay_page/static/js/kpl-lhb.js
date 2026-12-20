async function kplLhbEnter(){
  kplLhbRefresh();
  // 日期归口全局：顶部日期变更后进页需对齐（rt=今日预测名单 / his=历史实际上榜）
  if (KPL.lhb.selDate !== kplSelDate()) kplLhbDateChange();
  else {
    if (!KPL.lhb.sale) kplLhbSaleLoad(kplLhbLhbDate());
    kplLhbDayLoad(kplLhbLhbDate());
    kplLhbBoardLoad(kplLhbLhbDate());
  }
  if (!KPL.lhbPoll){
    KPL.lhbPoll = setInterval(() => {
      if (STATE.view !== 'kpllhb'){ clearInterval(KPL.lhbPoll); KPL.lhbPoll = null; return; }
      kplLhbFetchSnap();
    }, 5000);
  }
}
function kplLhbLeave(){
  if (KPL.lhbPoll){ clearInterval(KPL.lhbPoll); KPL.lhbPoll = null; }
}
async function kplLhbRefresh(){ kplLhbFetchSnap(); }
async function kplLhbFetchSnap(){
  let msgs = [];
  for (const [key, path] of [['fc', '/lhb-forecast'], ['rt', '/lhb-realtime']]){
    try {
      const resp = await fetch(KPL_API + path);
      const r = await resp.json().catch(() => ({ok: false, reason: 'HTTP ' + resp.status}));
      if (r.ok){
        KPL.lhb[key] = r;
        if (key === 'fc' && !(r.items || []).length && (r.total || 0) === 0)
          msgs.push('预测列表暂空（09:35 前属正常时段）');
      } else {
        msgs.push((key === 'fc' ? '预测' : '实时') + '：' + (r.reason || '读取失败') + (r.note ? '（' + r.note + '）' : ''));
      }
    } catch (e){
      msgs.push((key === 'fc' ? '2112 预测' : '3004 实时') + '请求失败：' + (e.message || e));
    }
  }
  KPL.lhb.rtMsgs = msgs;
  kplLhbRender();
}
function kplLhbBannerUpdate(){
  const msgs = [];
  if (KPL.lhb.view === 'rt' && (KPL.lhb.rtMsgs || []).length) msgs.push(...KPL.lhb.rtMsgs);
  if (KPL.lhb.view === 'his' && KPL.lhb.hisMsg) msgs.push(KPL.lhb.hisMsg);
  kplLhbBanner(msgs.join('；'));
}
function kplLhbMktLabel(code){
  const c = String(code || '');
  if (/^68/.test(c)) return '科';
  if (/^30/.test(c)) return '创';
  if (/^(43|83|87|92)/.test(c)) return '北';
  if (/^60/.test(c)) return '沪';
  if (/^00/.test(c)) return '深';
  return '--';
}
function kplFmtAmt(v){                    // 元→亿/万自适应；非数 '--'
  const s = String(v ?? '');
  if (!/^-?\d+(\.\d+)?$/.test(s)) return '--';
  const n = parseFloat(s);
  if (!Number.isFinite(n)) return '--';
  const a = Math.abs(n);
  if (a >= 1e8) return (n / 1e8).toFixed(2) + '亿';
  if (a >= 1e4) return (n / 1e4).toFixed(2) + '万';
  return String(n);
}
function kplLhbMktFilter(code){
  const c = String(code || '');
  if (/^60/.test(c)) return 'sh';
  if (/^00/.test(c)) return 'sz';
  if (/^30/.test(c)) return 'cy';
  if (/^68/.test(c)) return 'kc';
  if (/^(43|83|87|92)/.test(c)) return 'bj';
  return '';
}
function kplNum2(v, suffix){
  const s = String(v ?? '');
  if (!/^-?\d+(\.\d+)?%?$/.test(s)) return '--';   // 容忍百分号尾缀（涨幅列）
  const n = parseFloat(s);
  return Number.isFinite(n) ? n.toFixed(2) + (suffix || '') : '--';
}
function kplFmtPct(v){
  const s = String(v ?? '');
  return /^-?\d+(\.\d+)?$/.test(s) ? parseFloat(s).toFixed(2) + '%' : '--';
}
function kplTone(v){
  const n = parseFloat(v);
  return Number.isFinite(n) ? (n > 0 ? 'kpl-up' : n < 0 ? 'kpl-down' : '') : '';
}
function kplLhbLhbDate(){ return KPL.lhb.view === 'his' ? KPL.lhb.hisDate : kplLhbToday(); }
function kplLhbStockRows(){
  if (KPL.lhb.view === 'his'){
    return (((KPL.lhb.his || {}).stocks || {}).rows || []).map(r => {
      const raw = Array.isArray(r.raw) ? r.raw : [];
      return { code: r.stock_id, name: r.stock_name, plate: r.plate,
        price: raw[3] ?? r.price, zf: raw[4] ?? r.zf,
        tur: raw[5], amount: raw[6],
        net: r.main_net_amount, buy: r.main_buy, sell: r.main_sell, reason: r.reason || '' };
    });
  }
  const brows = ((KPL.lhb.board || {}).rows) || [];
  const rtMap = {};
  for (const it of ((KPL.lhb.rt || {}).items || [])) rtMap[String(it.stock_id)] = it.quotas || [];
  const fcMap = {};
  for (const it of ((KPL.lhb.fc || {}).items || [])) fcMap[String(it.stock_id)] = it;
  const dayMap = {};
  for (const s of (((KPL.lhb.day || {}).stocks) || [])) dayMap[String(s.code)] = s;
  const dqMap = ((KPL.lhb.day || {}).day_quotes) || {};
  if (brows.length){
    return brows.map(r => {
      const rtq = rtMap[String(r.code)] || [];
      const gq = i => (rtq.length > i && rtq[i] !== '') ? rtq[i] : null;
      const fc = fcMap[String(r.code)] || {};
      const ds = dayMap[String(r.code)] || {};
      const dq = dqMap[String(r.code)] || {};
      return { code: r.code, name: r.name,
        plate: gq(0) || fc.plate || '',
        price: gq(1) ?? dq.price ?? fc.price ?? '',
        zf: r.increase_amount ?? gq(2) ?? dq.zf ?? fc.zf ?? '',
        tur: r.turnover_ratio ?? gq(19) ?? dq.tur ?? fc.tur_rate ?? '',
        amount: r.turnover ?? gq(3) ?? fc.tur ?? '',
        net: r.buy_in ?? ds.net ?? '',
        buy: ds.buy ?? '', sell: ds.sell ?? '',   // 总买入/总卖出来自东财席位聚合
        reason: gq(18) || fc.reason || dq.reason || '' };
    });
  }
  return ((KPL.lhb.fc || {}).items || []).map(it => ({
    code: it.stock_id, name: it.stock_name, plate: it.plate,
    price: it.price, zf: it.zf, tur: it.tur_rate, amount: it.tur,
    net: it.main_net_amount, buy: it.main_buy, sell: it.main_sell, reason: it.reason || '' }));
}
function kplLhbRender(){
  if (KPL.lhb.tab === 'sale') kplLhbSaleTableRender();
  else kplLhbStockListRender();
  kplLhbBannerUpdate();
}
function kplLhbSetTab(t){
  if (KPL.lhb.tab === t) return;
  KPL.lhb.tab = t;
  $('kplLhbTabStock').classList.toggle('on', t === 'stock');
  $('kplLhbTabSale').classList.toggle('on', t === 'sale');
  $('kplLhbTabTitle').textContent = t === 'sale' ? '营业部成交榜' : '龙虎榜 · 个股';
  $('kplLhbStockWrap').style.display = t === 'stock' ? '' : 'none';
  $('kplLhbSaleWrap').style.display = t === 'sale' ? '' : 'none';
  if (t === 'sale' && !KPL.lhb.sale) kplLhbSaleLoad(kplLhbLhbDate());
  kplLhbRender();
  if (t === 'stock' && KPL.lhb.selCode) kplLhbSelectStock(KPL.lhb.selCode);
}
function kplLhbStockListRender(){
  const all = kplLhbStockRows();
  const day = KPL.lhb.day, dayCodes = day ? new Set((day.stocks || []).map(s => String(s.code))) : null;
  const f = KPL.lhb.sFilter;
  let rows = all;
  if (f.q) rows = rows.filter(r =>
    (r.name || '').toLowerCase().includes(f.q) || String(r.code || '').includes(f.q)
    || (r.plate || '').toLowerCase().includes(f.q) || (r.reason || '').toLowerCase().includes(f.q));
  if (f.mkt) rows = rows.filter(r => kplLhbMktFilter(r.code) === f.mkt);
  const s = KPL.lhb.sSort;
  const kv = { zf: r => parseFloat(r.zf), price: r => parseFloat(r.price), tur: r => parseFloat(r.tur),
    amount: r => parseFloat(r.amount), net: r => parseFloat(r.net), buy: r => parseFloat(r.buy),
    sell: r => parseFloat(r.sell) };
  if (kv[s.key]){
    rows = rows.slice().sort((a, b) => {
      const na = kv[s.key](a), nb = kv[s.key](b);
      const okA = Number.isFinite(na), okB = Number.isFinite(nb);
      return (okA && okB ? na - nb : okA ? -1 : okB ? 1 : 0) * s.dir;
    });
  }
  const codes = new Set(rows.map(r => String(r.code)));
  const changed = !codes.has(KPL.lhb.selCode);
  if (changed) KPL.lhb.selCode = rows.length ? String(rows[0].code) : '';
  const th = (label, key, title) => '<th' + (key ? ' class="sortable" onclick="kplLhbSSort(\'' + key + '\')"' : '')
    + (title ? ' title="' + title + '"' : '') + '>' + label + (key ? sortMark(s, key) : '') + '</th>';
  const head = '<tr><th>#</th><th>市场</th><th>代码</th><th>名称</th>'
    + th('涨幅', 'zf') + th('价格', 'price') + th('换手率%', 'tur') + th('金额', 'amount')
    + th('净买入', 'net')
    + th('总买入', 'buy', '当日实时=东财席位聚合（正值）；回看=KPL 口径卖出记负')
    + th('总卖出', 'sell', '当日实时=东财席位聚合（正值）；回看=KPL 口径卖出记负（负值原样展示）')
    + '<th title="涨停与涨幅≥5%名单、预测池合并；缺失显示 --">所属概念</th>'
    + '<th title="连板原因与预测池合并；缺失时用交易所公开原因">上榜原因</th></tr>';
  $('kplLhbStockTable').innerHTML = rows.length
    ? head + rows.map((r, i) => {
        const on = String(r.code) === KPL.lhb.selCode ? ' class="on"' : '';
        return '<tr data-code="' + esc(String(r.code)) + '"' + on
          + ' onclick="kplLhbSelectStock(\'' + esc(String(r.code)) + '\')">'
          + '<td class="num">' + (i + 1) + '</td>'
          + '<td>' + kplLhbMktLabel(r.code) + '</td>'
          + '<td>' + esc(String(r.code || '--')) + '</td><td>' + esc(r.name || '--') + '</td>'
          + '<td class="num ' + kplTone(r.zf) + '">' + kplNum2(r.zf, '%') + '</td>'
          + '<td class="num">' + kplNum2(r.price) + '</td>'
          + '<td class="num">' + kplNum2(r.tur, '%') + '</td>'
          + '<td class="num">' + kplFmtAmt(r.amount) + '</td>'
          + '<td class="num ' + kplTone(r.net) + '">' + kplFmtAmt(r.net) + '</td>'
          + '<td class="num">' + kplFmtAmt(r.buy) + '</td>'
          + '<td class="num ' + kplTone(r.sell) + '">' + kplFmtAmt(r.sell) + '</td>'
          + '<td>' + esc(r.plate || '--') + '</td>'
          + '<td>' + esc(r.reason || '--') + '</td></tr>';
      }).join('')
    : '<tr><td colspan="13" style="color:var(--muted)">--（当前筛选无匹配；可放宽市场筛选或清筛选）</td></tr>';
  const cnt = $('kplLhbSCnt');
  if (cnt) cnt.textContent = rows.length + ' / ' + all.length + ' 只'
    + (dayCodes && dayCodes.size ? ' · 席位榜 ' + dayCodes.size + ' 只' : '')
    + (KPL.lhb.board && KPL.lhb.board.effective_date
      ? ' · 榜日期 ' + KPL.lhb.board.effective_date
        + (KPL.lhb.board.effective_date !== KPL.lhb.board.requested_date ? '（已回退）' : '')
      : '');
  if (changed && KPL.lhb.selCode) kplLhbSelectStock(KPL.lhb.selCode);
}
function kplLhbSelectStock(code){
  KPL.lhb.selCode = String(code);
  KPL.lhb.seatMode = 'stock';
  for (const tr of $('kplLhbStockTable').querySelectorAll('tr[data-code]'))
    tr.classList.toggle('on', tr.getAttribute('data-code') === KPL.lhb.selCode);
  const eff = (KPL.lhb.board && KPL.lhb.board.effective_date) || kplLhbLhbDate();
  kplLhbSeatLoad(KPL.lhb.selCode, eff);
}
function kplLhbSelectBranch(name){
  KPL.lhb.branchName = String(name);
  KPL.lhb.seatMode = 'branch';
  for (const tr of $('kplLhbSaleTable').querySelectorAll('tr[data-name]'))
    tr.classList.toggle('on', tr.getAttribute('data-name') === KPL.lhb.branchName);
  const eff = (KPL.lhb.sale && KPL.lhb.sale.effective_date) || kplLhbLhbDate();
  kplLhbBranchLoad(eff, KPL.lhb.branchName);
}
async function kplLhbBranchLoad(d, name){
  KPL.lhb.branchDate = d; KPL.lhb.branchMsg = '';
  kplLhbSeatRender();
  try {
    const resp = await fetch('/api/market/lhb-branch-detail?date=' + encodeURIComponent(d)
      + '&name=' + encodeURIComponent(name));
    const r = await resp.json().catch(() => ({ok: false, message: 'HTTP ' + resp.status}));
    if (KPL.lhb.branchDate !== d || KPL.lhb.branchName !== name) return;
    if (!r.ok){
      KPL.lhb.branchMsg = r.message || r.reason || '读取失败';
      if (window.sbLog) sbLog('warn', '[营业部反查] ' + name + ' ' + d + ' ' + KPL.lhb.branchMsg);
    } else {
      KPL.lhb.branch = r;
    }
    kplLhbSeatRender();
  } catch (e){
    if (KPL.lhb.branchName !== name) return;
    KPL.lhb.branchMsg = '请求失败：' + (e.message || e);
    kplLhbSeatRender();
  }
}
function kplLhbSSet(k, v){
  if (k === 'q') KPL.lhb.sFilter.q = (v || '').trim().toLowerCase();
  else KPL.lhb.sFilter[k] = v || '';
  kplLhbStockListRender();
}
function kplLhbSClear(){
  KPL.lhb.sFilter = {q: '', mkt: ''};
  $('kplLhbSq').value = '';
  const sels = $('kplLhbSFilter').querySelectorAll('select');
  if (sels[0]) sels[0].value = '';
  if (sels[1]) sels[1].value = 'on';
  kplLhbStockListRender();
}
function kplLhbSSort(key){
  const s = KPL.lhb.sSort;
  if (s.key === key) s.dir = -s.dir; else { s.key = key; s.dir = -1; }
  kplLhbStockListRender();
}
function kplLhbBoardLoad(d){
  if (KPL.lhb.boardDate === d && (KPL.lhb.board || KPL.lhb.boardMsg)){ kplLhbStockListRender(); return; }
  KPL.lhb.board = null; KPL.lhb.boardDate = d; KPL.lhb.boardMsg = '';
  fetch(KPL_API + '/lhb-stock-board?date=' + encodeURIComponent(d))
    .then(r => r.json().catch(() => ({ok: false, note: 'HTTP ' + r.status})))
    .then(r => {
      if (KPL.lhb.boardDate !== d) return;
      if (r.ok){
        KPL.lhb.board = r;
        if (!(r.rows || []).length) KPL.lhb.boardMsg = '当日上榜名单为空（~17:00 盘后生成/非交易日，非降级）';
      } else {
        KPL.lhb.boardMsg = r.note || '读取失败';
        if (window.sbLog) sbLog('warn', '[龙虎榜] 实际上榜名单 ' + d + ' ' + KPL.lhb.boardMsg);
      }
      kplLhbStockListRender();
    })
    .catch(e => {
      if (KPL.lhb.boardDate !== d) return;
      KPL.lhb.boardMsg = '请求失败：' + (e.message || e);
      kplLhbStockListRender();
    });
}
function kplLhbDayLoad(d){
  if (KPL.lhb.dayDate === d && (KPL.lhb.day || KPL.lhb.dayMsg)){ kplLhbStockListRender(); return; }
  KPL.lhb.day = null; KPL.lhb.dayDate = d; KPL.lhb.dayMsg = '';
  fetch('/api/market/lhb-day-detail?date=' + encodeURIComponent(d))
    .then(r => r.json().catch(() => ({ok: false, message: 'HTTP ' + r.status})))
    .then(r => {
      if (KPL.lhb.dayDate !== d) return;
      if (r.ok){
        KPL.lhb.day = r;
        if (!(r.stocks || []).length) KPL.lhb.dayMsg = '当日席位榜为空（~17:30 盘后生成/非交易日，非降级）';
      } else {
        KPL.lhb.dayMsg = r.message || r.reason || '读取失败';
        if (window.sbLog) sbLog('warn', '[龙虎榜] 当日席位 ' + d + ' ' + KPL.lhb.dayMsg);
      }
      kplLhbStockListRender();
    })
    .catch(e => {
      if (KPL.lhb.dayDate !== d) return;
      KPL.lhb.dayMsg = '请求失败：' + (e.message || e);
      kplLhbStockListRender();
    });
}
function kplLhbToday(){
  if (!KPL.today){
    const d = new Date();
    KPL.today = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0')
      + '-' + String(d.getDate()).padStart(2, '0');
  }
  return KPL.today;
}
function kplLhbDateChange(){
  const d = kplSelDate();
  if (d === kplLhbToday()){
    KPL.lhb.view = 'rt'; KPL.lhb.his = null; KPL.lhb.hisMsg = '';
  } else {
    KPL.lhb.view = 'his';
    kplLhbHisLoad(d);
  }
  KPL.lhb.selCode = '';
  KPL.lhb.selDate = d;
  const date = kplLhbLhbDate();
  kplLhbSaleLoad(date);
  kplLhbDayLoad(date);
  kplLhbBoardLoad(date);
  if (KPL.lhb.seatMode === 'branch' && KPL.lhb.branchName)
    kplLhbBranchLoad(date, KPL.lhb.branchName);
  kplLhbRender();
}
// 顶部日期归口全局：顶部日期变更时经 kplGlobalDateRefresh 路由到此（今日→rt / 历史日→his）
async function kplLhbSaleLoad(d){
  KPL.lhb.saleDate = d;
  KPL.lhb.saleLoading = true;
  kplLhbSaleTableRender();
  try {
    const resp = await fetch(KPL_API + '/lhb-sale?date=' + encodeURIComponent(d));
    const r = await resp.json().catch(() => ({ok: false, reason: 'HTTP ' + resp.status}));
    if (!r.ok){
      KPL.lhb.sale = null;
      KPL.lhb.saleMsg = '营业部 ' + d + ' 读取失败：' + (r.reason || '') + (r.note ? '（' + r.note + '）' : '');
      if (window.sbLog) sbLog('warn', '[龙虎榜] ' + KPL.lhb.saleMsg);
      KPL.lhb.saleLoading = false;
      kplLhbSaleTableRender();
      return;
    }
    KPL.lhb.sale = r;
    KPL.lhb.saleMsg = r.note || '';
    KPL.lhb.saleLoading = false;
    kplLhbSaleTableRender();
  } catch (e){
    KPL.lhb.saleMsg = '营业部 ' + d + ' 请求失败：' + (e.message || e);
    if (window.sbLog) sbLog('warn', '[龙虎榜] ' + KPL.lhb.saleMsg);
    KPL.lhb.saleLoading = false;
    kplLhbSaleTableRender();
  }
}
function kplLhbSaleTableRender(){
  const s = KPL.lhb.sale, d = KPL.lhb.saleDate;
  const rows = (s && s.rows) || [];
  if (rows.length && rows[0].name && !rows.some(r => r.name && r.name === KPL.lhb.branchName)){
    kplLhbSelectBranch(rows[0].name);
    return;
  }
  if ((!rows.length || !rows.some(r => r.name)) && KPL.lhb.branchName){
    KPL.lhb.branchName = ''; KPL.lhb.branch = null;
    kplLhbSeatRender();
  }
  $('kplLhbSaleTable').innerHTML = !s
    ? '<tr><td style="color:var(--muted)">--（' + (KPL.lhb.saleLoading ? '加载中…' : '读取失败；见状态栏说明') + '）</td></tr>'
    : rows.length
      ? '<tr><th>#</th><th>营业部</th><th>买入</th><th>卖出</th><th title="净额 = 买入 − 卖出">净额</th><th>参与次数</th></tr>'
        + rows.map((r, i) => {
            const nb = parseFloat(r.buy), ns = parseFloat(r.sell);
            const net = (Number.isFinite(nb) && Number.isFinite(ns)) ? nb - ns : null;
            return '<tr data-name="' + esc(r.name || '') + '"'
              + (r.name && r.name === KPL.lhb.branchName ? ' class="on"' : '')
              + ' onclick="kplLhbSelectBranch(this.getAttribute(\'data-name\'))" title="点击查看该营业部当日买卖个股明细">'
              + '<td class="num">' + (i + 1) + '</td><td>' + esc(r.name || '--') + '</td>'
              + '<td class="num">' + kplFmtAmt(r.buy) + '</td>'
              + '<td class="num">' + kplFmtAmt(r.sell) + '</td>'
              + '<td class="num ' + kplTone(net) + '">' + kplFmtAmt(net) + '</td>'
              + '<td class="num">' + kplFmtVal(r.join_num) + '</td></tr>';
          }).join('')
      : '<tr><td colspan="6" style="color:var(--muted)">--（该日无数据；榜约 17:00 盘后生成，非降级）</td></tr>';
}
async function kplLhbSeatLoad(code, d){
  code = String(code || '');
  if (!code){ KPL.lhb.seat = null; KPL.lhb.seatCode = ''; KPL.lhb.seatMsg = ''; kplLhbSeatRender(); return; }
  KPL.lhb.seatCode = code; KPL.lhb.seatDate = d; KPL.lhb.seatLatest = '';
  KPL.lhb.seat = null; KPL.lhb.seatMsg = '';
  kplLhbSeatRender();
  try {
    const resp = await fetch('/api/market/lhb-seat-detail?code=' + encodeURIComponent(code)
      + '&date=' + encodeURIComponent(d));
    const r = await resp.json().catch(() => ({ok: false, reason: 'HTTP ' + resp.status}));
    if (KPL.lhb.seatCode !== code || KPL.lhb.seatDate !== d) return;
    if (!r.ok){
      KPL.lhb.seatMsg = (r.message || r.reason || '读取失败');
      if (window.sbLog) sbLog('warn', '[席位前五] ' + code + ' ' + d + ' ' + KPL.lhb.seatMsg);
      kplLhbSeatRender();
      return;
    }
    KPL.lhb.seat = r;
    if (!(r.buy || []).length && !(r.sell || []).length){
      // 空态：该股该日不在榜→查最近上榜日提示
      kplLhbSeatDatesLoad(code);
    }
    kplLhbSeatRender();
  } catch (e){
    if (KPL.lhb.seatCode !== code) return;
    KPL.lhb.seatMsg = '请求失败：' + (e.message || e);
    if (window.sbLog) sbLog('warn', '[席位前五] ' + code + ' ' + KPL.lhb.seatMsg);
    kplLhbSeatRender();
  }
}
async function kplLhbSeatDatesLoad(code){
  try {
    const resp = await fetch('/api/market/lhb-seat-dates?code=' + encodeURIComponent(code));
    const r = await resp.json().catch(() => ({ok: false}));
    if (KPL.lhb.seatCode === code && r.ok && (r.dates || []).length){
      KPL.lhb.seatLatest = r.dates[0];
      kplLhbSeatRender();
    }
  } catch (e){ /* 空态提示失败仅注记 */ }
}
function kplLhbSeatGoto(d){
  if (KPL.lhb.seatCode) kplLhbSeatLoad(KPL.lhb.seatCode, d);
}
function kplLhbSeatRender(){
  const rows = kplLhbStockRows();
  const nameOf = code => { const r = rows.find(x => String(x.code) === String(code)); return r ? r.name : ''; };
  if (KPL.lhb.seatMode === 'branch'){
    const br = KPL.lhb.branch;
    const noMatch = br && !br.matched && (br.candidates || []).length
      ? ' · 未匹配东财（候选：' + br.candidates.slice(0, 2).join('；') + '）' : '';
    $('kplLhbSeatStock').textContent = KPL.lhb.branchName
      ? ('营业部：' + KPL.lhb.branchName + ' · ' + (KPL.lhb.branchDate || '') + ' 当日席位明细' + noMatch)
      : '';
    $('kplLhbSeatMeta').textContent = br
      ? ('买 ' + (br.buy || []).length + ' 股 / 卖 ' + (br.sell || []).length + ' 股'
         + (br.matched ? ' · 东财匹配：' + br.matched : ''))
      : '';
    $('kplLhbSeatBuyTitle').textContent = '该营业部买入个股';
    $('kplLhbSeatSellTitle').textContent = '该营业部卖出个股';
    const brRow = (x, side) => '<tr><td class="num">' + (x.code || '--') + '</td>'
      + '<td>' + esc(x.name || nameOf(x.code) || '--') + '</td>'
      + '<td class="num">' + kplFmtAmt(side === 'buy' ? x.buy : x.sell) + '</td>'
      + '<td class="num ' + kplTone(x.net) + '">' + kplFmtAmt(x.net) + '</td></tr>';
    const brTable = (list, side) => (list || []).length
      ? '<tr><th>代码</th><th>名称</th><th>' + (side === 'buy' ? '买入' : '卖出') + '</th>'
        + '<th>净额</th></tr>' + list.map(x => brRow(x, side)).join('')
      : '<tr><td colspan="4" style="color:var(--muted)">--（无数据）</td></tr>';
    $('kplLhbSeatBuyTable').innerHTML = br ? brTable(br.buy, 'buy')
      : '<tr><td colspan="4" style="color:var(--muted)">--（' + esc(KPL.lhb.branchMsg || '点击左侧营业部行…') + '）</td></tr>';
    $('kplLhbSeatSellTable').innerHTML = br ? brTable(br.sell, 'sell')
      : '<tr><td colspan="4" style="color:var(--muted)">--</td></tr>';
    return;
  }
  const seat = KPL.lhb.seat, code = KPL.lhb.seatCode;
  const srow = rows.find(r => String(r.code) === code);
  const reasons = seat ? [...new Set([].concat(seat.buy || [], seat.sell || []).map(r => r.reason).filter(Boolean))] : [];
  $('kplLhbSeatStock').textContent = code
    ? ((srow && srow.name ? srow.name + '（' + code + '）' : code)
       + (seat ? ' · ' + seat.date + ' 上榜明细' : ' · ' + (KPL.lhb.seatDate || ''))
       + (reasons.length ? ' · ' + reasons.join('；') : ''))
    : '';
  $('kplLhbSeatMeta').textContent = seat
    ? ('买 ' + (seat.buy || []).length + ' / 卖 ' + (seat.sell || []).length + ' 席')
    : '';
  $('kplLhbSeatBuyTitle').textContent = '买入金额最大前5名';
  $('kplLhbSeatSellTitle').textContent = '卖出金额最大前5名';
  const seatRow = (r, side) => {
    const amt = side === 'buy' ? r.buy : r.sell;
    const ratio = side === 'buy' ? r.buy_ratio : r.sell_ratio;
    return '<tr><td class="num">' + (r.rank ?? '--') + '</td>'
      + '<td>' + esc(r.name || '--') + '</td>'
      + '<td class="num">' + kplFmtAmt(amt) + '</td>'
      + '<td class="num">' + (ratio == null ? '--' : kplFmtPct(ratio)) + '</td></tr>';
  };
  const seatTable = (list, side) => (list || []).length
    ? '<tr><th>#</th><th>营业部名称</th><th>' + (side === 'buy' ? '买入金额' : '卖出金额') + '</th>'
      + '<th title="占该股当日总成交额比例">占总成交比例</th></tr>'
      + list.map(r => seatRow(r, side)).join('')
    : '<tr><td colspan="4" style="color:var(--muted)">--（无数据）</td></tr>';
  const emptyRow = !seat ? null
    : (!seat.buy.length && !seat.sell.length
        ? '<tr><td colspan="4" style="color:var(--muted)">该股 ' + esc(seat.date)
          + ' 不在龙虎榜（结构化空态）'
          + (KPL.lhb.seatLatest && KPL.lhb.seatLatest !== seat.date
             ? '；最近上榜 <a href="javascript:void(0)" onclick="kplLhbSeatGoto(\'' + esc(KPL.lhb.seatLatest) + '\')"><b>' + esc(KPL.lhb.seatLatest) + '</b></a>（点击查看）'
             : '') + '</td></tr>'
        : null);
  $('kplLhbSeatBuyTable').innerHTML = seat
    ? ((seat.buy.length ? seatTable(seat.buy, 'buy') : emptyRow)
       || '<tr><td colspan="4" style="color:var(--muted)">--（无数据）</td></tr>')
    : '<tr><td colspan="4" style="color:var(--muted)">--（' + esc(KPL.lhb.seatMsg || '等待选中个股…') + '）</td></tr>';
  $('kplLhbSeatSellTable').innerHTML = seat
    ? ((seat.sell.length ? seatTable(seat.sell, 'sell')
        : (emptyRow || '<tr><td colspan="4" style="color:var(--muted)">--（无数据）</td></tr>')))
    : '<tr><td colspan="4" style="color:var(--muted)">--</td></tr>';
}

async function kplLhbHisLoad(d){
  KPL.lhb.hisDate = d;
  try {
    const resp = await fetch(KPL_API + '/lhb-history?date=' + d);
    const r = await resp.json().catch(() => ({ok: false, reason: 'HTTP ' + resp.status}));
    if (!r.ok){
      KPL.lhb.his = null;
      KPL.lhb.hisMsg = '回看 ' + d + ' 读取失败：' + (r.reason || '') + (r.note ? '（' + r.note + '）' : '');
      kplLhbRender();
      return;
    }
    KPL.lhb.his = r;
    const gl = (r.list && r.list.groups || []).length;
    const sr = (r.stocks && r.stocks.rows || []).length;
    KPL.lhb.hisMsg = (!gl && !sr && r.list && r.list.order_sign && r.list.order_sign.length)
      ? ('回看 ' + d + '：当日分组榜单为空（info=[]；上游 orderSign=' + r.list.order_sign.length
         + ' 组，当日未生成属结构化空态，非降级）') : '';
    kplLhbRender();
  } catch (e){
    KPL.lhb.hisMsg = '回看 ' + d + ' 请求失败：' + (e.message || e);
    kplLhbRender();
  }
}
// 当前池过滤生效时的并集披露（页缺口通道无 current_ids → 不过滤也不披露）
function kplDabanPoolNote(view){
  const snap = KPL.daban[(DABAN_PAGES[view] || {}).pid] || {};
  if (!snap.current_ids || KPL.dabanMode[view] === 'history') return '';
  const uni = (snap.items || []).length;
  const cur = (snap.current_ids || []).length;
  return uni > cur ? ` · 全日曾入池 ${uni} 只（已掉出 ${uni - cur} 只不列示）` : '';
}
// ST 股判定：*ST / ST / S*ST / SST 四种前缀变体（仅前缀命中，不误伤含字母的正常名称）
function kplIsSTName(name){
  const s = String(name || '').trim();
  return !!s && (/\*ST/i.test(s) || /^(ST|SST)/i.test(s));
}
function kplDabanRows(view, all){
  const conf = DABAN_PAGES[view];
  let rows = ((KPL.daban[conf.pid] || {}).items) || [];
  // 当前池过滤：存档 items=全日曾入池成员并集；读口提供 current_ids（最后一次
  // 完整 burst 的在池成员集，页缺口 burst 不覆写）且非历史模式时，只列当前在池
  // 成员（与 App 当前池同口径）；并集规模由状态栏 kplDabanPoolNote 披露
  const snap = KPL.daban[conf.pid] || {};
  if (snap.current_ids && KPL.dabanMode[view] !== 'history'){
    const cur = new Set(snap.current_ids.map(String));
    rows = rows.filter(r => cur.has(String(r.stock_id)));
  }
  // 涨停/炸板/跌停池不列示 ST 股：左表家数/板块或原因聚合与右表个股列表同口径（展示层过滤，快照原始数据不动）
  if (view === 'kplzt' || view === 'kplzb' || view === 'kpldt') rows = rows.filter(r => !kplIsSTName(r.name));
  if (view === 'kplbid') kplDabanEnrichBidRatio(rows);
  if (!all){
    const q = ($(conf.p + 'Search').value || '').trim().toLowerCase();
    const selKey = KPL.dabanPlate[view] || '';
    if (q) rows = rows.filter(r => kplStockHit(r.name, r.stock_id, q));
    if (selKey){
      // 板块：选中名对原 plate 串 includes；原因：整串精确匹配
      // 空原因→「（无原因）」（左表可点选右表能命中）
      if (conf.aggKey) rows = rows.filter(r => ztKey(r) === selKey);
      else if (conf.plateExact) rows = rows.filter(r => kplPlateSegs(r.plate).includes(selKey));   // 池页：精确段匹配（家数/行数一致）
      else rows = rows.filter(r => String(r.plate || '').includes(selKey));
    }
  }
  const s = KPL.dabanSort[view];
  if (s && s.key){
    rows = rows.slice().sort((a, b) => {
      const va = a[s.key], vb = b[s.key];
      const na = knumUnit(va);
      const nb = knumUnit(vb);   // 亿/万单位串可解析（parseFloat 对「4.08亿」只取 4.08）
      const okA = Number.isFinite(na), okB = Number.isFinite(nb);
      return (okA && okB ? na - nb : okA ? -1 : okB ? 1 : String(va ?? '').localeCompare(String(vb ?? ''))) * (s.dir || -1);
    });
  }
  return rows;
}
// 竞价成交量(手)=竞价成交额/(竞价价×100)；竞价价=昨收×(1+竞价涨幅/100)
// 2103 不含量列，由成交额/涨幅/昨收派生；昨收/昨量=daban-prev-day-basis
function kplDabanEnrichBidRatio(rows){
  const snap = KPL.daban[DABAN_PAGES.kplbid.pid];
  const entry = snap && snap.date ? KPL.dabanBasis[snap.date] : null;
  for (const r of rows){
    r.ratio_prev_vol = null;
    if (!entry) continue;
    const b = entry.map[r.stock_id];
    const amt = knumUnit(r.bidding_amount);
    const pct = knumUnit(r.bidding_pct);
    if (!b || !Number.isFinite(amt) || !Number.isFinite(pct) || !(b.prev_close > 0) || !(b.prev_volume_shou > 0)) continue;
    const bidPrice = b.prev_close * (1 + pct / 100);
    if (!(bidPrice > 0)) continue;
    r.ratio_prev_vol = (amt / (bidPrice * 100)) / b.prev_volume_shou * 100;
  }
}
async function kplDabanEnsureBasis(snap, view){
  const date = snap && snap.date;
  const items = (snap && snap.items) || [];
  if (!date || !items.length) return;
  const entry = KPL.dabanBasis[date] || (KPL.dabanBasis[date] = {map: {}, failed: {}, loading: false});
  const codes = [...new Set(items.map(i => i.stock_id).filter(Boolean))];
  const need = codes.filter(c => !(c in entry.map)
    && (!(c in entry.failed) || Date.now() - entry.failed[c] > 600000));
  if (!need.length || entry.loading) return;
  entry.loading = true;
  try {
    const resp = await fetch(KPL_API + '/daban-prev-day-basis?date=' + date + '&codes=' + need.join(','));
    const j = await resp.json().catch(() => ({ok: false}));
    if (j.ok) Object.assign(entry.map, j.basis || {});
    (j.missing || []).forEach(c => { entry.failed[c] = Date.now(); });   // 缺股 10 分钟内不重复拉
  } catch (e){ /* 原料异常：竞昨比列保持 '--'，随下轮快照重试 */ }
  entry.loading = false;
  if (dabanOn(view)) kplDabanRender(view);
}
// conf.aggKey 指定它字段时分组名用 conf.aggLabel
function kplPlateSegs(plate){
  const v = String(plate || '').trim();
  return v ? v.split(/\n|、/).map(x => x.trim()).filter(Boolean) : [];
}
// 「全部」行按个股去重求合计（板块分组一股多概念重复计）
function kplDabanAllSums(view, sumKeys){
  const rows = kplDabanRows(view, true);
  const sums = {}, sumN = {};
  for (const c of (sumKeys || [])){
    sums[c] = 0; sumN[c] = 0;
    for (const r of rows){
      const v = knumUnit(r[c]);
      if (Number.isFinite(v)){ sums[c] += v; sumN[c]++; }
    }
  }
  return {n: rows.length, sums, sumN};
}
function kplDabanPlateAgg(view){
  const conf = DABAN_PAGES[view];
  const rows = kplDabanRows(view, true);
  const field = conf.aggKey || 'plate';
  const agg = new Map();
  for (const r of rows){
    let keys;
    if (field === 'plate'){
      const segs = kplPlateSegs(r.plate);
      keys = segs.length ? segs : ['（无板块）'];
    } else {
      const v = String(r[field] || '').trim();
      keys = [v || '（无' + (conf.aggLabel || field) + '）'];
    }
    for (const key of keys){
      const a = agg.get(key) || {name: key, n: 0, sums: {}, sumN: {}};
      a.n++;
      for (const c of conf.sumCols){
        const v = knumUnit(r[c]);
        a.sums[c] = (a.sums[c] || 0) + (Number.isFinite(v) ? v : 0);
        if (Number.isFinite(v)) a.sumN[c] = (a.sumN[c] || 0) + 1;
      }
      agg.set(key, a);
    }
  }
  return [...agg.values()].sort((x, y) => y.n - x.n || x.name.localeCompare(y.name, 'zh'));
}
function kthDaban(label, view, key){
  const s = KPL.dabanSort[view] || {};
  const mark = (key && s.key === key) ? (s.dir > 0 ? ' ▲' : ' ▼') : '';
  return `<th${key ? ` style="cursor:pointer" onclick="kplDabanSetSort('${view}','${key}')"` : ''}>${label}${mark}</th>`;
}
// 数据源=kpl_daban_pool reg_ 日档（/regulatory）；五组表+池行 badge
// 仅池生效日有档才渲染 badge；读口失败不阻断池渲染
