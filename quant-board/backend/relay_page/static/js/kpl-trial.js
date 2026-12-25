const KPL_BID_TRIO_STATE = {in_pool_matched:'留池·撮合公布', in_pool_pre_match:'留池·窗内未公布',
  dropped_pre_match:'掉池·未收到公布', dropped_post_match:'掉池·已收到公布',
  not_in_auction_pool:'不在竞价榜', no_mbl_series_day:'历史日·无帧档回退'};
const KPL_BID_TRIO_SRC = {mbl_terminal:'竞价撮合公布值', tencent_open:'腾讯开盘价补充', mbl_postmatch:'撮合公布值', mbl_frozen:'撮合冻结值', bid_frozen:'竞价推送终值',
  series_postmatch:'竞价公布值', mbl_col10_virtual:'窗内推算值', mbl_col10_preexit:'掉池前观测值',
  bid_virtual:'窗内推算值', bid_preexit_virtual:'掉池前观测值',
  series_virtual:'窗内推算值', series_preexit_virtual:'掉池前观测值',
  derived_cap:'推算＝成交额÷流通市值×100', tencent_auction:'腾讯竞价实测'};
function kplBidTrioTip(r, field){
  if (!r || !r.trio_state) return '';
  const parts = [KPL_BID_TRIO_STATE[r.trio_state] || r.trio_state];
  if (field === 'net'){
    parts.push(r.bidding_net_state === 'published' ? '净额为公布值' : '净额未公布');
  } else if (field === 'tur'){
    const s = KPL_BID_TRIO_SRC[r.bidding_turnover_src];
    parts.push(r.bidding_turnover == null ? '换手无数据' : (s ? '换手=' + s : '换手'));
    if (r.bidding_turnover_src === 'derived_cap' && r.float_cap != null) parts.push('流通市值 ' + kfmtAmt(r.float_cap));
  } else {
    const s = KPL_BID_TRIO_SRC[r.bidding_amount_src];
    parts.push(r.bidding_amount == null ? '成交额无数据' : (s ? '额=' + s : '额'));
    if (r.amount_ts) parts.push('时点 ' + r.amount_ts);
  }
  const RSN = {no_float_cap:'无流通市值，换手未推算', exit_at_pub_frame:'恰在撮合公布时点掉池', amount_mismatch_bid_frozen:'推送终值与公布金额不一致', net_pub_pending:'净额尚未公布', pub_values_equal_virtual:'公布值与推算值一致', no_mbl_series_day:'当日无竞价榜单历史', no_pub_beacon:'未收到撮合公布', bid_frozen_stale_diff:'推送终值与公布值不一致'};
  const rs = (r.trio_reasons || []).map(x => RSN[x] || (String(x).startsWith('read_failed') ? '部分数据读取失败' : '')).filter(Boolean);
  if (rs.length) parts.push('注:' + rs.join('，'));
  return parts.join(' · ');
}
function kplBidSetAggSort(key){
  const s = KPL.bidAggSort;
  if (s.key === key) s.dir = -s.dir;
  else { s.key = key; s.dir = -1; }
  kplDabanPageReset('kplbid');
  kplBidRender();
}
function kplBidSelect(name){
  KPL.dabanPlate.kplbid = (name && KPL.dabanPlate.kplbid !== name) ? name : '';
  kplDabanPageReset('kplbid');
  kplBidRender();
}
function kplBidRender(){
  const conf = DABAN_PAGES.kplbid;
  if (!dabanOn('kplbid')) return;
  const snap = KPL.daban[conf.pid];
  const q = ($(conf.p + 'PlateSearch').value || '').trim().toLowerCase();
  const sort = KPL.bidAggSort;
  const agg = kplDabanPlateAgg('kplbid');
  agg.sort((a, b) => {
    if (sort.key === 'name') return String(a.name).localeCompare(String(b.name), 'zh') * (sort.dir || -1);
    const va = sort.key === 'n' ? a.n : (a.sums[sort.key] || 0);
    const vb = sort.key === 'n' ? b.n : (b.sums[sort.key] || 0);
    return ((va - vb) * (sort.dir || -1)) || String(a.name).localeCompare(String(b.name), 'zh');
  });
  let sel = KPL.dabanPlate.kplbid || '';
  if (sel && agg.length && !agg.some(a => a.name === sel)){
    KPL.dabanPlate.kplbid = sel = '';
  }
  const bh = (label, key) => {
    const mark = (sort.key === key) ? (sort.dir > 0 ? ' ▲' : ' ▼') : '';
    return `<th${key ? ` style="cursor:pointer" onclick="kplBidSetAggSort('${key}')"` : ''}>${label}${mark}</th>`;
  };
  let ph = '<thead><tr>' + bh('#') + bh('板块', 'name') + bh('家数', 'n')
    + bh('竞价净额', 'bidding_net') + bh('竞价成交额', 'bidding_amount') + '</tr></thead><tbody>';
  const allSum = kplDabanAllSums('kplbid', ['bidding_net', 'bidding_amount']);
  const allCovTip = (c, label) => `${label}合计：已公布 ${allSum.sumN[c] || 0}/${allSum.n} 只，其余不计入`;
  if (!q){
    ph += `<tr${sel ? '' : ' class="on"'} onclick="kplBidSelect('')">`
      + `<td class="kpl-uni">--</td><td>全部</td>`
      + `<td class="kpl-uni" title="按个股去重合计">${allSum.n}</td>`
      + `<td class="kpl-uni ${kcls(allSum.sums.bidding_net)}" title="${esc(allCovTip('bidding_net', '竞价净额'))}">${allSum.sumN.bidding_net ? kfmtAmt(allSum.sums.bidding_net) : '--'}</td>`
      + `<td class="kpl-uni" title="${esc(allCovTip('bidding_amount', '竞价成交额'))}">${allSum.sumN.bidding_amount ? kfmtAmt(allSum.sums.bidding_amount) : '--'}</td></tr>`;
  }
  let pn = 0;
  for (const a of agg){
    if (q && !a.name.toLowerCase().includes(q)) continue;
    pn++;
    const on = sel === a.name ? ' class="on"' : '';
    ph += `<tr${on} onclick="kplBidSelect('${js(a.name)}')">`
      + `<td class="kpl-uni">${pn}</td>`
      + `<td>${esc(a.name)}</td>`
      + `<td class="kpl-uni">${a.n}</td>`
      + `<td class="kpl-uni ${kcls(a.sums.bidding_net)}" title="竞价净额合计：已公布 ${a.sumN.bidding_net || 0}/${a.n} 只，其余不计入">${a.sumN.bidding_net ? kfmtAmt(a.sums.bidding_net) : '--'}</td>`
      + `<td class="kpl-uni" title="竞价成交额合计：已公布 ${a.sumN.bidding_amount || 0}/${a.n} 只，其余不计入">${a.sumN.bidding_amount ? kfmtAmt(a.sums.bidding_amount) : '--'}</td></tr>`;
  }
  $(conf.p + 'PlateTable').innerHTML = (pn || (!q && allSum.n))
    ? ph + '</tbody>' : '<tbody><tr><td class="empty">' + (q ? '无匹配板块（过滤词无命中）' : '暂无板块（等待推送）') + '</td></tr></tbody>';
  $(conf.p + 'StockTitle').textContent = sel ? sel + ' · 竞价个股'
    : '全部 · 竞价个股';
  const rows = kplDabanRows('kplbid');
  const pageRows = kplDabanPaginate('kplbid', rows);
  let html = '<thead><tr><th>代码</th><th>名称</th>'
    + kthDaban('竞价涨幅%', 'kplbid', 'bidding_pct')
    + kthDaban('竞价净额', 'kplbid', 'bidding_net')
    + kthDaban('竞价换手%', 'kplbid', 'bidding_turnover')
    + kthDaban('竞价成交额', 'kplbid', 'bidding_amount')
    + kthDaban('竞昨比', 'kplbid', 'ratio_prev_vol')
    + kthDaban('涨停委买额', 'kplbid', 'zt_buy_amount')
    + kthDaban('实时涨幅%', 'kplbid', 'pct')
    + kthDaban('连板', 'kplbid', 'state')
    + '<th>概念</th>'
    + '</tr></thead><tbody>';
  for (const r of pageRows){
    html += `<tr><td class="kpl-uni">${esc(r.stock_id || '--')}</td>`
      + `<td>${esc(r.name || '--')}</td>`
      + `<td class="kpl-uni ${kcls(knumUnit(r.bidding_pct))}">${kfmtNum(knumUnit(r.bidding_pct)) + (r.bidding_pct == null ? '' : '%')}</td>`
      + `<td class="kpl-uni ${kcls(knumUnit(r.bidding_net))}" title="${esc(kplBidTrioTip(r, 'net'))}">${kfmtAmt(knumUnit(r.bidding_net))}</td>`
      + `<td class="kpl-uni" title="${esc(kplBidTrioTip(r, 'tur'))}">${kfmtNum(knumUnit(r.bidding_turnover), 1)}</td>`
      + `<td class="kpl-uni" title="${esc(kplBidTrioTip(r, 'amt'))}">${kfmtAmt(knumUnit(r.bidding_amount))}</td>`
      + `<td class="kpl-uni" title="竞昨比＝竞价成交量÷昨日成交量×100%；无数据显 --">${kfmtNum(r.ratio_prev_vol) + (r.ratio_prev_vol == null ? '' : '%')}</td>`
      + `<td class="kpl-uni">${kfmtAmt(knumUnit(r.zt_buy_amount))}</td>`
      + `<td class="kpl-uni ${kcls(knumUnit(r.pct))}" title="${KPL.dabanMode.kplbid === 'history' ? '历史日期为收盘态值' : '实时涨幅'}">${kfmtNum(knumUnit(r.pct)) + (r.pct == null ? '' : '%')}</td>`
      + `<td title="连板状态（仅连板股提供）">${esc(r.state || '--')}</td>`
      + `<td class="kpl-sub">${esc(String(r.plate || '').trim().replace(/\n|、/g, ' · ').slice(0, 24) || '--')}</td></tr>`;
  }
  $(conf.p + 'StockTable').innerHTML = rows.length ? html + '</tbody>'
    : '<tbody><tr><td class="empty">'
      + (snap ? (snap.ok
            ? '该板块暂无成分（快照为空或已切换，稍后自动刷新）'
            : (snap.reason === 'no_archive' || snap.reason === 'no_archive_7d'
                ? '该日无本地集合竞价存档（存档自 2026-11-08 起积累；已逐日回退仍无档）'
                : '数据暂不可用：' + (snap.reason || '')))
           : '等待当日数据（打开页签自动加载）') + '</td></tr></tbody>';
  if (snap && snap.pages_missing && snap.pages_missing.length && window.sbLog)
    sbLog('warn', `[${conf.title}] 页缺口 ${snap.pages_missing.join(',')}`);
  // 非「实时」档（历史/回退存档）标注在右表标题
  const mode = kplDabanModeLabel('kplbid');
  if (mode !== '实时') $(conf.p + 'StockTitle').textContent += '（' + mode + '）';
  const tc = snap && snap.trioCensus;
  if (tc && window.sbLog)
    sbLog('warn', `[集合竞价] 撮合公布 ${tc.matched_n}/虚拟 ${tc.virtual_n}/掉池前观测 ${tc.preexit_n}/净额缺位 ${tc.net_missing_n}`);
}

// 数据源=market_overview/zd_stat socket 事件+/api/market/overview 指数
const KPI_MKT = {mo: null, zd: null, zb: null, head: null, headByDate: {}, idxHistByDate: {}, breadthHistByDate: {}, index: null, indexAt: 0};
function kplRenderMarketKpi(){
  const el = $('kplMarketKpi');
  if (!el) return;
  const mo = KPI_MKT.mo, zd = KPI_MKT.zd, ix = KPI_MKT.index;
  const card = (k, v, sub) => `<div class="kpi"><div class="k">${k}</div><div class="v">${v}</div>${sub ? `<div class="s">${sub}</div>` : ''}</div>`;
  const kpiDate = kplKpiDate();
  const hist = kpiDate && kpiDate !== KPL.today;
  const idxRow = it => it ? `<div class="kpl-uni" style="font-size:12px;line-height:1.5"><b>${esc(it.name)}</b> ${kfmtNum(it.price)} <span class="${kcls(it.changePct)}">${(it.changePct > 0 ? '+' : '')}${(it.changePct * 1).toFixed(2)}%</span></div>` : '';
  let idxV = '<span style="font-size:13px;color:var(--muted2)">--</span>';
  let idxSub = '';
  if (hist){
    const idxHist = KPI_MKT.idxHistByDate[kpiDate];
    if (idxHist && idxHist.ok){
      const m = {}; for (const it of (idxHist.items || [])) m[it.code] = {name: it.name, price: it.close, changePct: it.pct};
      idxV = (idxRow(m['sh000001']) || '') + (idxRow(m['sz399001']) || '') + (idxRow(m['sz399006']) || '');
      idxSub = '历史收盘 · ' + kpiDate;
    } else if (!idxHist){
      kplFetchIndexHist(kpiDate);
    } else {
      idxSub = '指数历史不可用：' + (idxHist.reason || '');
    }
  } else if (ix && ix.items){
    const m = {}; for (const it of ix.items) m[it.code] = it;
    idxV = (idxRow(m['sh000001']) || '') + (idxRow(m['sz399001']) || '') + (idxRow(m['sz399006']) || '');
  }
  const fmoney = mo ? (mo.forecast_money || '--') : '--';
  const fz = mo && mo.forecast_zf ? `<span class="${kcls(parseFloat(mo.forecast_zf))}">${mo.forecast_zf}</span>` : '';
  const rd = (v, cls) => `<span class="${cls}">${v == null ? '--' : v}</span>`;
  let zdV = zd ? `${rd(zd.zd_stat.rise, 'kpl-up')} / ${rd(zd.zd_stat.down, 'kpl-down')}` : '--';
  let zdSub = zd ? `涨跌停 ${rd(zd.zd_stat.zt, 'kpl-up')}:${rd(zd.zd_stat.dt, 'kpl-down')}（实际 ${rd(zd.zd_stat.real_zt, 'kpl-up')}:${rd(zd.zd_stat.real_dt, 'kpl-down')}）` : '';
  if (hist){
    const br = KPI_MKT.breadthHistByDate[kpiDate];
    if (br && br.ok){
      zdV = `${rd(br.rise, 'kpl-up')} / ${rd(br.down, 'kpl-down')}`;
      zdSub = '历史收盘 · ' + kpiDate;
    } else if (!br){
      zdV = '--'; zdSub = '';
      kplFetchBreadthHist(kpiDate);
    } else {
      zdV = '--';
      zdSub = '无当日历史来源（上游仅最近交易日；本地逐日累积中）';
    }
  }
  const head = hist ? (KPI_MKT.headByDate[kpiDate] || null) : KPI_MKT.head;
  if (hist && !head) kplFetchHead(kpiDate);
  const ztToday = hist ? (head && head.today_zt != null ? head.today_zt : null)
                       : (zd ? zd.zd_stat.real_zt : null);
  const dtToday = hist ? (head && head.today_dt != null ? head.today_dt : null)
                       : (zd ? zd.zd_stat.real_dt : null);
  const sealToday = hist ? (head && head.today_fb != null ? head.today_fb : null)
                         : ((KPI_MKT.zb != null) ? Math.max(0, 100 - KPI_MKT.zb) : null);
  const fPct = v => (v == null || !Number.isFinite(v)) ? '--' : Math.round(v) + '%';
  const pairSub = hist ? `${kpiDate.slice(5)} / 前一交易日` : '今日 / 昨日';
  const histNote = hist ? ' · 历史模式' : '';
  el.innerHTML = card('大盘指数（沪/深/创）', idxV, idxSub)
    + card('沪深京预测量能' + (hist ? '（盘前实时专用）' : ''), hist ? '--' : fmoney, hist ? '' : fz)
    + card('涨跌家数', zdV, zdSub)
    + card('涨停板（今/昨）',
           `<span class="kpl-up">${ztToday == null ? '--' : ztToday}</span> / <span class="kpl-up">${head && head.yesterday_zt != null ? head.yesterday_zt : '--'}</span>`,
           '封住家数 · ' + pairSub + histNote)
    + card('封板率（今/昨）',
           `<span class="kpl-up">${fPct(sealToday)}</span> / <span class="kpl-up">${head && head.yesterday_fb != null ? fPct(head.yesterday_fb) : '--'}</span>`,
           '封住/曾涨停 · ' + pairSub + histNote)
    + card('跌停股（今/昨）',
           `<span class="kpl-down">${dtToday == null ? '--' : dtToday}</span> / <span class="kpl-down">${head && head.yesterday_dt != null ? head.yesterday_dt : '--'}</span>`,
           '封住家数 · ' + pairSub + histNote);
}
function kplKpiDate(){
  if (STATE.view === 'kpl') return KPL.mode === 'history' ? KPL.date : KPL.today;
  if (STATE.view === 'kpltrial') return (AT.doc && AT.doc.tradingDate) || kplSelDate();
  if (STATE.view === 'kplfk') return (FK.doc && FK.doc.day) || kplSelDate();
  if (STATE.view === DABAN_PAGE){
    const v = KPL.dabanView;
    return KPL.dabanMode[v] === 'history' ? (KPL.dabanDate[v] || KPL.today) : KPL.today;
  }
  return KPL.today;
}
let kplHeadFetchAt = {};
async function kplFetchHead(date){
  if (KPI_MKT.headByDate[date]) { kplRenderMarketKpi(); return; }
  const now = Date.now();
  if (kplHeadFetchAt[date] && now - kplHeadFetchAt[date] < 55000) return;
  kplHeadFetchAt[date] = now;
  try {
    const resp = await fetch(KPL_API + '/daban-head?date=' + date);
    const h = await resp.json().catch(() => ({ok: false}));
    if (h.ok){
      const n = (h.raw && h.raw.nums) || {};
      // nums.tFengBan/lFengBan=float 封板率%；t=查询日、l=前一交易日
      KPI_MKT.headByDate[date] = {
        today_zt: n.tZhangTing != null ? Number(n.tZhangTing) : null,
        today_fb: n.tFengBan != null ? Number(n.tFengBan) : null,
        today_dt: n.tDieTing != null ? Number(n.tDieTing) : null,
        yesterday_zt: n.lZhangTing != null ? Number(n.lZhangTing) : null,
        yesterday_fb: n.lFengBan != null ? Number(n.lFengBan) : null,
        yesterday_dt: n.lDieTing != null ? Number(n.lDieTing) : null,
      };
      kplRenderMarketKpi();
    }
  } catch (e){ }
}
async function kplFetchIndex(){
  if (Date.now() - KPI_MKT.indexAt < 55000) return;
  KPI_MKT.indexAt = Date.now();
  try {
    const r = await jget('http://127.0.0.1:8000/api/market/overview');
    KPI_MKT.index = r; kplRenderMarketKpi();
  } catch (e){ /* 指数读口异常：卡片保持 '--'，不阻断 */ }
  const kd = kplKpiDate();
  if (kd && kd !== KPL.today) kplFetchHead(kd);
}
let kplIdxHistAt = {}, kplBreadthHistAt = {};
async function kplFetchIndexHist(date){
  if (KPI_MKT.idxHistByDate[date]){ kplRenderMarketKpi(); return; }
  const now = Date.now();
  if (kplIdxHistAt[date] && now - kplIdxHistAt[date] < 60000) return;
  kplIdxHistAt[date] = now;
  try {
    const resp = await fetch('http://127.0.0.1:8000/api/market/index-history?date=' + date);
    const r = await resp.json().catch(() => ({ok: false, reason: 'HTTP ' + resp.status}));
    KPI_MKT.idxHistByDate[date] = r.ok ? r : {miss: true, reason: r.reason || ('HTTP ' + resp.status)};
  } catch (e){ KPI_MKT.idxHistByDate[date] = {miss: true, reason: e.message || 'fetch error'}; }
  kplRenderMarketKpi();
}
async function kplFetchBreadthHist(date){
  if (KPI_MKT.breadthHistByDate[date]){ kplRenderMarketKpi(); return; }
  const now = Date.now();
  if (kplBreadthHistAt[date] && now - kplBreadthHistAt[date] < 60000) return;
  kplBreadthHistAt[date] = now;
  try {
    const resp = await fetch('http://127.0.0.1:8000/api/market/breadth-history?date=' + date);
    const r = await resp.json().catch(() => ({ok: false, reason: 'HTTP ' + resp.status}));
    KPI_MKT.breadthHistByDate[date] = r.ok ? r : {miss: true, reason: r.reason || ('HTTP ' + resp.status), note: r.note || ''};
  } catch (e){ KPI_MKT.breadthHistByDate[date] = {miss: true, reason: e.message || 'fetch error'}; }
  kplRenderMarketKpi();
}

// jj_percent=09:25 开盘涨幅终值权威（撮合后冻结快照）
// circulated_value 流通值≠bid 通道 real_float，禁止跨源派生
// 成交消耗率/剩余封单读接口字段 consume_pct/residual_queue（与龙头读口同实现）
// 剩余封单占实际流通≥1% 红；全程在池（end_time=09:25:00）黄；其他黑
// 「只看MBL在池」默认关；竞价成交额>3000万/最终额>2000万筛选默认关
const AT = {doc: null, dates: [], nameMiss: 0, boardMiss: 0, boardMeta: null, unmapped: [], rootMeta: null,
            nodesRows: {}, nodesFb: null, auctionRows: {}, auctionState: null, auctionDegraded: null,
            prevPctMiss: 0, priceMiss: 0, trialState: null,
            loading: false, error: null, fb: null, seq: 0, pollTimer: null,
            sel: '', stockPage: 0, tabFilter: [], boardSel: [], amtOnly: false, lastOnly: false,
            accBands: [], openBands: [], lbBands: [], srcSel: [],
            ddOpen: {board: false, tab: false, acc: false, open: false, lb: false, src: false},
            listView: 'trial', boardSort: {key: 'amt', dir: -1}, stockSort: {key: 'maxN', dir: -1},
            codeBoards: {}, codeBoardsAll: {}, jy: {doc: null, error: null, fb: null},
            picks: {}, serverPicks: {}, picksDirty: false, pickBusy: false, pickMsg: null, sourceChips: {},
            readStale: null, lastGoodAt: null, docReqDay: null};
function atCode6(c){ const m = String(c || '').match(/(\d{6})\s*$/); return m ? m[1] : ''; }
// 板块名归一已由读口后端单源完成（fields[].name 标准名/原名留 rawName），客户端不再查表
function atCanonical(n){ return String(n || '').trim(); }
function atIsEventBucket(n){ const b = (AT.rootMeta && AT.rootMeta.eventBuckets) || []; return b.includes(String(n || '').trim()); }
// 事件桶判定：读口 isEventBucket 字段优先（主数据实体域单源），缺字段回落词表（旧档兼容）
function atFieldIsEventBucket(f, cname){
  if (f && (f.isEventBucket === true || f.isEventBucket === false)) return f.isEventBucket;
  return atIsEventBucket(cname);
}
function atEnter(){
  atLoad();
  if (!AT.pollTimer) AT.pollTimer = setInterval(atPollTick, 3000);   // 3s 心跳，间隔自适应（atPollInterval）
  atLiveEnter();   // 竞价实时过程区（socket 直采 pid=8，5s 本机轮询，零 KPL 外呼）
  kplDabanReportVisible(8);   // daban_refresh 单页可见：试盘页可见 → pid=8 上报
  kplFitHeight('#tab-kpltrial .kpl-layout');
}
// 窗口外 60s（读口全量重派生秒级耗时，固定 3s 空转）
// 在途跳过防慢派生堆积
let atPollLast = 0;
function atPollInterval(){
  const phase = atLiveWindow();
  return ((phase === 'live' || phase === 'frozen') && atLiveIsToday()) ? 3000 : 60000;
}
function atPollTick(){
  if (STATE.view !== 'kpltrial'){ clearInterval(AT.pollTimer); AT.pollTimer = null; return; }
  atChainStaleRender();   // 滞留横幅复估挂 3s 心跳（atLive 定时器窗后自清，挂它横幅会在窗后挂死）
  kplDabanReportVisible(8);   // 可见页心跳（内部 25s 节流）：驻留期续期上报，页离停跳 TTL 自愈
  const now = Date.now();
  if (now - atPollLast < atPollInterval()) return;
  atPollLast = now;
  if (!AT.loading) atLoad();
}
function atLeave(){ if (AT.pollTimer){ clearInterval(AT.pollTimer); AT.pollTimer = null; } atLiveLeave(); }

AT.live = {timer: null, data: null, err: null, fetching: false, seq: 0};
function atLiveWindow(){
  const now = new Date();
  const hm = now.getHours() * 60 + now.getMinutes();
  if (hm < 9 * 60 + 10) return 'pre';
  if (hm < 9 * 60 + 25) return 'live';
  if (hm < 9 * 60 + 35) return 'frozen';
  return 'ended';
}
function atLiveEnter(){
  atLiveTick();
  if (!AT.live.timer) AT.live.timer = setInterval(atLiveTick, 5000);
}
function atLiveLeave(){ if (AT.live.timer){ clearInterval(AT.live.timer); AT.live.timer = null; } }
// 竞价序列滞留横幅（B 修复：断流从「安静显示旧时间戳」变显式暴露）：
// 当日 09:15:30-09:35（应帧时段）内，pid=8 快照内容时刻距今超阈即亮横幅；
// 数据源=实时过程表同源快照 content_ts（最后一次非空回包），与采集侧
// status daban_refresh.chain_stale 同因异口（页侧看内容年龄，采集侧看帧到达）
const AT_CHAIN_STALE_S = 20;   // App 3s 节奏×6 + 采集落库裕量
function atChainStaleRender(){
  const el = $('atChainStale');
  if (!el) return;
  const now = new Date();
  const hm = now.getHours() * 60 + now.getMinutes();
  const inFrameHours = (hm > 9 * 60 + 15 || (hm === 9 * 60 + 15 && now.getSeconds() >= 30)) && hm < 9 * 60 + 35;
  const weekday = now.getDay() >= 1 && now.getDay() <= 5;   // 周末采集门控不建连，无帧属正常（法定假日无法前端判，误报以横幅文案指引 status 兑底）
  const r = AT.live.data;
  const cts = r && Number.isFinite(r.content_ts) ? r.content_ts : null;
  const age = cts != null ? Date.now() / 1000 - cts : null;
  const stale = atLiveIsToday() && weekday && inFrameHours && (age == null || age > AT_CHAIN_STALE_S);
  if (!stale){ el.style.display = 'none'; el.innerHTML = ''; return; }
  el.style.display = '';
  el.innerHTML = '● 竞价序列滞留 ' + (age == null ? '未到帧' : Math.round(age) + 's')
    + ' ——采集链 pid=8 无帧到流（查 :8002 status daban_refresh.chain_stale / 采集进程会话）'
    + '；列表为末次到帧时的快照，非实时';
}
function atLiveIsToday(){
  const sel = kplSelDate();
  if (!sel) return true;
  return sel === kplTodayKey();
}
async function atLiveTick(){
  const phase = atLiveWindow();
  if (STATE.view !== 'kpltrial') return;
  if (phase === 'ended'){ atLiveLeave(); }
  if (!atLiveIsToday()){ atLiveRender(); return; }
  if (AT.live.fetching) return;
  AT.live.fetching = true;
  const seq = ++AT.live.seq;
  try {
    let r = null;
    try { r = await jget('/api/kpl/daban-list?pid_type=8', 35000); }
    catch (e){ r = {ok: false, degraded: true, reason: '读口失败：' + (e && e.message ? e.message : e)}; }
    if (seq !== AT.live.seq) return;
    AT.live.data = r;
    AT.live.err = (r && (r.ok === false || r.degraded)) ? (r.reason || r.error || '数据暂不可用') : null;
    atLiveRender();
  } finally {
    AT.live.fetching = false;
  }
}
function atSetView(v){
  AT.listView = v;
  const trial = v === 'trial';
  $('atViewTrial').classList.toggle('on', trial);
  $('atViewLive').classList.toggle('on', !trial);
  $('atStockCtrls').style.display = trial ? 'flex' : 'none';
  const pickBar = $('atPickBar');
  if (pickBar) pickBar.style.display = trial ? 'inline-flex' : 'none';
  const pagerFloat = $('atPagerFloat');
  if (pagerFloat) pagerFloat.style.display = trial ? '' : 'none';
  $('atStockTable').style.display = trial ? '' : 'none';
  $('atLiveTable').style.display = trial ? 'none' : '';
  $('atLiveHead').style.display = trial ? 'none' : 'flex';
  if (trial){
    // 股表在 live 视图隐藏期间渲染跳过测宽，切回试盘视图补测
    frzPin($('atPlateTable'), [0, 1]);
    frzPin($('atStockTable'), [0, 1, 2]);
  } else atLiveTick();
}
function atLiveRender(){
  if (AT.listView !== 'live' || STATE.view !== 'kpltrial') return;
  const phase = atLiveWindow();
  const r = AT.live.data;
  const tbl = $('atLiveTable');
  const emptyRow = msg => { tbl.innerHTML = '<tbody><tr><td class="empty">' + msg + '</td></tr></tbody>'; };
  if (!atLiveIsToday()){
    $('atLivePhase').textContent = '';
    $('atLiveMeta').textContent = '';
    emptyRow('实时过程仅当日有效（当前查看历史日档）');
    return;
  }
  const phaseCn = {pre: '等待 09:15 集合竞价', live: '● 竞价进行中（09:25 冻结）',
                   frozen: '已冻结（09:25）· 最终竞价态', ended: '已收场'}[phase] || '';
  $('atLivePhase').textContent = phaseCn;
  if (!r || r.ok === false || r.degraded){
    $('atLiveMeta').textContent = '数据暂不可用：' + (AT.live.err || '未知');
    emptyRow('数据暂不可用：' + (AT.live.err || '未知'));
    return;
  }
  const items = (r.items || []).slice();
  // bidding_pct 降序；缺值后置
  items.sort((a, b) => (atNum(b.bidding_pct) ?? -Infinity) - (atNum(a.bidding_pct) ?? -Infinity));
  // 20分后委买额=试盘行 amt0920（09:20 撤单截止后首观测帧）
  const todayKey = (() => { const n = new Date(); return n.getFullYear() + '-' + String(n.getMonth() + 1).padStart(2, '0') + '-' + String(n.getDate()).padStart(2, '0'); })();
  const amt0920Map = {};
  if (AT.doc && AT.doc.tradingDate === todayKey){
    for (const [k, v] of Object.entries((AT.doc && AT.doc.rows) || {})) amt0920Map[atCode6(k)] = v.amt0920;
  }
  const fmtYi = v => { const n = atNum(v); if (n == null) return '--';
    if (Math.abs(n) >= 1e8) return (n / 1e8).toFixed(2) + '亿';
    const w = n / 1e4;
    return (Math.abs(w - Math.round(w)) < 1e-9 ? String(Math.round(w)) : w.toFixed(1)) + '万'; };
  const fmtNum = v => { const n = atNum(v); return n == null ? '--' : String(n); };
  const fmtPct = v => { const n = atNum(v); return n == null ? '--' : n.toFixed(2) + '%'; };
  const cls = v => { const n = atNum(v); return n == null ? '' : (n > 0 ? 'kpl-up' : (n < 0 ? 'kpl-down' : '')); };
  const HS = [
    ['代码', ''], ['名称', ''], ['竞价涨幅', ''], ['竞价成交额', ''],
    ['竞价换手', '竞价期间累计换手率（%）（竞价页披露值）'],
    ['竞价净额', ''], ['委买额', ''],
    ['20分后委买额', '09:20 撤单截止后首个观测帧的委买额（申报不可撤后的承接读数；09:20 前或序列缺席显 --）'],
    ['板块', ''], ['实际流通', '实际流通市值（竞价页披露口径，≠总流通市值）'],
  ];
  let html = '<thead><tr>'
    + HS.map(([h, tip]) => `<th${tip ? ` title="${tip}"` : ''}>${h}</th>`).join('')
    + '</tr></thead><tbody>';
  for (const it of items){
    const c6 = String(it.stock_id || '').slice(-6);
    html += `<tr>`
      + `<td>${esc(c6)}</td>`
      + `<td>${esc(it.name || '')}</td>`
      + `<td class="${cls(it.bidding_pct)}">${fmtPct(it.bidding_pct)}</td>`
      + `<td>${fmtYi(it.bidding_amount)}</td>`
      + `<td>${fmtPct(it.bidding_turnover)}</td>`
      + `<td>${fmtYi(it.bidding_net)}</td>`
      + `<td>${fmtYi(it.zt_buy_amount)}</td>`
      + `<td>${fmtYi(amt0920Map[c6])}</td>`
      + `<td>${esc(it.plate || '--')}</td>`
      + `<td>${fmtYi(it.real_float)}</td>`
      + `</tr>`;
  }
  html += items.length ? '</tbody>'
    : '<tr><td class="empty" colspan="10">暂无个股试盘单（竞价未开始或推送缺席）</td></tr></tbody>';
  tbl.innerHTML = html;
  const now = new Date();
  const mm = String(now.getMinutes()).padStart(2, '0'), ss = String(now.getSeconds()).padStart(2, '0');
  $('atLiveMeta').textContent = `${items.length} 只 · 更新于 ${now.getHours()}:${mm}:${ss}`
    + (r.cached ? ' · 盘后缓存回放（collector 快照缺席）' : '')
    + (phase === 'live' ? ' · 距冻结 ' + Math.max(0, (9 * 60 + 25) - (now.getHours() * 60 + now.getMinutes())) + ' 分' : '');
}
function atDateChange(force){ AT.sel = ''; AT.picks = {}; AT.serverPicks = {}; AT.picksDirty = false; AT.pickMsg = null; AT.lastDecorated = []; atLoad(force); kplRenderMarketKpi(); }
function atRows(){
  const rows = (AT.doc && AT.doc.rows) || {};
  return Object.entries(rows).map(([code, r]) => ({...r, code: String(code), code6: atCode6(code)}));
}
function atBoardModel(){
  const fields = (AT.jy.doc && AT.jy.doc.fields) || [];
  const rows = atRows();
  const byCode = {};
  for (const r of rows) byCode[r.code6] = r;
  const boards = [];
  const covered = new Set();
  const groupNames = new Set();   // 韭研分组名集合（下拉与兜底组区分用）
  AT.codeBoards = {};
  AT.codeBoardsAll = {};   // 实体多归属全集（悬停披露用，不进筛选下拉）
  AT.codeDisp = {};   // 展示板块（master：韭研分组名 > 链顶实体 boardDisplay；legacy 不用）
  const master = rows.some(r => 'boardDisplay' in r);
  for (const f of fields){
    const cname = atCanonical(f.name);
    if (atFieldIsEventBucket(f, cname)) continue;
    const members = [];
    for (const s of (f.stocks || [])){
      const c6 = atCode6(s.code);
      const row = byCode[c6];
      if (!row) continue;
      members.push({...row, jyName: s.name || null});
      covered.add(c6);
      (AT.codeBoards[c6] = AT.codeBoards[c6] || []).push(cname);
      AT.codeDisp[c6] = AT.codeDisp[c6] || cname;
    }
    boards.push({name: cname, jyCount: f.count != null ? f.count : (f.stocks || []).length, members});
    groupNames.add(cname);
  }
  const boardByName = {};
  for (const b of boards) boardByName[b.name] = b;
  if (!master){
    for (const r of rows){
      if (covered.has(r.code6)) continue;
      const bn = r.board;
      if (!bn) continue;
      let b = boardByName[bn];
      if (!b){ b = {name: bn, jyCount: null, members: []}; boardByName[bn] = b; boards.push(b); }
      b.members.push({...r});
      (AT.codeBoards[r.code6] = AT.codeBoards[r.code6] || []).push(bn);
    }
    for (const r of rows){
      // 多归属全集：读口 boardsAll[]（实体归属，主归属首位）优先；缺字段回落 board∪bridge∪hist（旧档兼容）
      const extra = Array.isArray(r.boardsAll) && r.boardsAll.length
        ? r.boardsAll
        : [].concat(Array.isArray(r.boardBridge) ? r.boardBridge : [],
                    Array.isArray(r.boardHist) ? r.boardHist : []);
      for (const bn of extra){
        if (!bn) continue;
        if ((AT.codeBoards[r.code6] || []).includes(bn)) continue;
        let b = boardByName[bn];
        if (!b){ b = {name: bn, jyCount: null, members: []}; boardByName[bn] = b; boards.push(b); }
        b.members.push({...r});
        (AT.codeBoards[r.code6] = AT.codeBoards[r.code6] || []).push(bn);
      }
    }
  } else {
    for (const r of rows){
      // 实体多归属全集：只供悬停披露；筛选下拉/检索与展示归属同口径，
      // 不再展开全集（master 实体全集 334 名，下拉 16 页不可用）
      const extra = Array.isArray(r.boardsAll) ? r.boardsAll : [];
      for (const bn of extra){
        if (!bn) continue;
        if ((AT.codeBoardsAll[r.code6] || []).includes(bn)) continue;
        (AT.codeBoardsAll[r.code6] = AT.codeBoardsAll[r.code6] || []).push(bn);
      }
      if (!AT.codeDisp[r.code6]) AT.codeDisp[r.code6] = r.boardDisplay || null;
    }
    for (const r of rows){
      if (covered.has(r.code6)) continue;
      const bn = r.boardDisplay;
      if (!bn) continue;
      let b = boardByName[bn];
      if (!b){ b = {name: bn, jyCount: null, members: []}; boardByName[bn] = b; boards.push(b); }
      b.members.push({...r});
      if (!(AT.codeBoards[r.code6] || []).includes(bn))
        (AT.codeBoards[r.code6] = AT.codeBoards[r.code6] || []).push(bn);
    }
  }
  const unboarded = master
    ? rows.filter(r => !AT.codeDisp[r.code6])   // 无分组且链顶无实体：主数据未解析，不伪装归属
    : rows.filter(r => !(AT.codeBoards[r.code6] || []).length);
  return {boards, unboarded, master, groupNames: new Set(groupNames)};
}
function atNum(v){ const n = typeof v === 'number' ? v : parseFloat(v); return Number.isFinite(n) ? n : null; }
// 竞价冻结节点（sector-nodes auction）：9:27 定档，当日档有值时优先于 T-1 收盘节点
// 展示；unknown 显式「不可判」并透出原因；缺档回落 T-1，不冒充
const AUCTION_NODE_CN = { auction_wzs: '竞价先手', auction_ice: '竞价冰点', auction_strong: '竞价强承接', unknown: '不可判' };
const AUCTION_NODE_BADGE = { auction_wzs: 'b-green', auction_ice: 'b-red', auction_strong: 'b-blue', unknown: 'b-gray' };
const AUCTION_NODE_ORD = { auction_wzs: 0, auction_ice: 1, auction_strong: 2, unknown: 9 };
// 板块节点单元格：优先竞价冻结节点（当日 9:27 定档，tooltip 带判据）；否则 T-1 收盘定档（同连板行情口径）
function atNodeCellHtml(name){
  const ar = AT.auctionRows[name];
  if (ar && ar.node && AUCTION_NODE_CN[ar.node]){
    const tips = [].concat(Array.isArray(ar.basis) ? ar.basis : [], Array.isArray(ar.notes) ? ar.notes : []).join('；');
    const prevTxt = ar.prevNode ? (NODE_CN[ar.prevNode] || ar.prevNode) : '';
    return `<span class="badge ${AUCTION_NODE_BADGE[ar.node] || 'b-gray'}" title="${esc('竞价冻结节点（9:27 定档）' + (prevTxt ? ' · 昨日 ' + prevTxt : '') + (tips ? ' · ' + tips : ''))}">${esc(AUCTION_NODE_CN[ar.node] || ar.node)}</span>`;
  }
  const nr = AT.nodesRows[name];
  const pNode = lbPrevNodeOf(nr, AT.nodesFb);
  if (!nr) return '<span style="color:var(--muted2)" title="当日板块节点池无该板块">--</span>';
  if (!pNode) return '<span style="color:var(--muted2)" title="昨日（T-1）节点不可考：档案无该板块昨日节点">--</span>';
  return `<span class="badge ${NODE_BADGE[pNode] || 'b-gray'}" title="${esc((NODE_TIP[pNode] || '') + (AT.nodesFb ? ' · 实际档期 ' + AT.nodesFb.served : ''))}">${esc(NODE_CN[pNode] || pNode)}</span>`;
}
// 冻结列：渲染后按实际列宽写 left；表隐藏（offsetWidth=0 不可测）时跳过，
// 切回视图后由 atSetView 补测；cols=冻结列序号数组
function frzPin(tbl, cols){
  if (!tbl || tbl.offsetParent === null) return;
  const r0 = tbl.rows[0];
  if (!r0) return;
  let acc = 0;
  for (let k = 0; k < cols.length; k++){
    const c0 = r0.cells[cols[k]];
    if (!c0) return;
    const off = acc;
    acc += c0.offsetWidth;
    for (const tr of tbl.rows){
      const c = tr.cells[cols[k]];
      if (!c) continue;
      c.classList.add('frz');
      if (k === cols.length - 1) c.classList.add('frz-end');
      c.style.left = off + 'px';
    }
  }
}
// 在池判定只看 end_time（≥09:25 归一 09:25:00=在池至撮合；早于=掉池时刻）
function atMblInPool(r){ return String(r.end_time || '') === '09:25:00'; }
// App 同款五页签（PidType）：默认不勾=显示多页签并集全集；勾选=只显示所选页签跟踪的个股。
const MBL_TAB_DEFS = [
  {id: 0, label: '涨停委买'},
  {id: 1, label: '撮合成交>2000w'},
  {id: 2, label: '近期热门股'},
  {id: 3, label: '主力净额>1000w'},
  {id: 4, label: '竞价砸盘'},
];
// 多选下拉：不勾＝全部（并集语义）；渲染按 markup 签名跳过未变化重建，避免轮询打断打开中的弹层
function atDDHtml(key, label, opts, sel, allDisabled){
  const btn = `<button type="button" class="at-dd-btn${sel.length ? ' on' : ''}" onclick="atDDToggle('${key}', event)">${sel.length ? `${label} · 已选 ${sel.length}` : `${label} · 全部`} ▾</button>`;
  const items = opts.map(o =>
    `<label class="at-dd-item${allDisabled ? ' disabled' : ''}"${o.title ? ` title="${esc(o.title)}"` : ''}><input type="checkbox" ${sel.includes(o.v) ? 'checked' : ''} ${allDisabled ? 'disabled' : ''} onchange="atDDPick('${key}', '${o.v}', this.checked)">${esc(o.label)}${o.cnt == null ? '' : `<span class="at-dd-cnt kpl-uni">${o.cnt}</span>`}</label>`
  ).join('');
  return btn + `<div class="at-dd-menu${AT.ddOpen[key] ? ' open' : ''}">${items}</div>`;
}
function atDDMount(key, elId, label, opts, sel, allDisabled){
  const el = $(elId); if (!el) return;
  const html = atDDHtml(key, label, opts, sel, allDisabled);
  if (el.dataset.h !== html){ el.dataset.h = html; el.innerHTML = html; }
}
function atDDToggle(key, e){
  e.stopPropagation();
  AT.ddOpen[key] = !AT.ddOpen[key];
  atRenderDD(key);
}
function atDDArr(key){ return key === 'acc' ? AT.accBands : key === 'open' ? AT.openBands : key === 'lb' ? AT.lbBands : key === 'board' ? AT.boardSel : AT.srcSel; }
function atDDSetArr(key, arr){ if (key === 'acc') AT.accBands = arr; else if (key === 'open') AT.openBands = arr; else if (key === 'lb') AT.lbBands = arr; else if (key === 'board') AT.boardSel = arr; else AT.srcSel = arr; }
function atDDPick(key, v, on){
  const cur = key === 'tab' ? AT.tabFilter.map(String) : atDDArr(key);
  const s = new Set(cur);
  if (on) s.add(v); else s.delete(v);
  if (key === 'tab') AT.tabFilter = [...s].map(Number);
  else atDDSetArr(key, [...s]);
  AT.stockPage = 0; atRender();
}
function atRenderDD(key){
  if (key === 'board') atRenderBoardFilter();
  else if (key === 'tab') atRenderTabFilters();
  else if (key === 'acc') atRenderAccFilter();
  else if (key === 'open') atRenderOpenFilter();
  else if (key === 'lb') atRenderLbFilter();
  else atRenderSrcFilter();
}
if (!window.atTabDDOutsideBound){   // 点击任一下拉外部收起全部弹层
  window.atTabDDOutsideBound = true;
  document.addEventListener('click', e => {
    if (e.target.closest && e.target.closest('.at-dd')) return;
    let changed = false;
    for (const k of Object.keys(AT.ddOpen)) if (AT.ddOpen[k]){ AT.ddOpen[k] = false; changed = true; }
    if (changed) for (const k of Object.keys(AT.ddOpen)) atRenderDD(k);
  });
}
function atRenderTabFilters(){
  const counts = (AT.doc && AT.doc.mblTabCounts) || {};
  const has = Object.keys(counts).length > 0;
  if (!has && AT.tabFilter.length) AT.tabFilter = [];   // 无成员数据日重置勾选，防禁用态下过滤器吞全量
  const opts = MBL_TAB_DEFS.map(t => {
    const n = counts[t.id];
    return {v: String(t.id), label: t.label, cnt: has ? (n == null ? 0 : n) : null,
            title: has ? '勾选只显示该页签跟踪的个股；不勾选=显示全部页签并集' : '当日无页签成员数据（历史帧未采集页签）'};
  });
  atDDMount('tab', 'atTabDD', '页签', opts, AT.tabFilter.map(String), !has);
}
function atRenderBoardFilter(){
  // 板块归属多选：一股属多板块各计一次；未分板块（无归属）单列一档。
  // master 下兜底组（链顶实体名，非韭研分组）家数达到门槛才进下拉，
  // 分组名始终保留；被滤掉的股仍可在「全部」与左列表看到（板块列不变）
  const model = atBoardModel();
  const FALLBACK_BOARD_MIN = 5;   // 兑底组进下拉的最小家数门槛
  const cnt = {};
  for (const r of atRows()){
    const bs = AT.codeBoards[r.code6] || [];
    if (!bs.length) cnt['__noboard__'] = (cnt['__noboard__'] || 0) + 1;
    else for (const b of bs) cnt[b] = (cnt[b] || 0) + 1;
  }
  const isGroup = (v) => !model.master || model.groupNames.has(v);
  const vals = Object.keys(cnt).sort((a, b) => a === '__noboard__' ? 1 : b === '__noboard__' ? -1
    : (cnt[b] - cnt[a]) || a.localeCompare(b, 'zh'))
    .filter(v => v === '__noboard__' || isGroup(v) || cnt[v] >= FALLBACK_BOARD_MIN);
  if (AT.boardSel.length) AT.boardSel = AT.boardSel.filter(v => vals.includes(v));   // 换日后已无该板块时剔除
  const opts = vals.map(v => ({v, label: v === '__noboard__' ? '--（未分板块）' : v, cnt: cnt[v] || 0,
                              title: '按板块归属筛选个股（一股属多板块，命中任一即入选）；与左侧板块点选可叠加（取交集）'}));
  atDDMount('board', 'atBoardDD', '板块', opts, AT.boardSel, false);
}
function atAccBandOf(r){
  const a = atNum(r.consume_pct);
  return a == null ? 'na' : a < 20 ? 'lt20' : a < 50 ? '20_50' : a < 80 ? '50_80' : 'ge80';
}
function atOpenBandOf(r){
  const v = atNum(r.pct0925);
  return v == null ? 'na' : v < 0 ? 'lt0' : v < 3 ? '0_3' : v < 6 ? '3_6' : v < 9 ? '6_9' : 'ge9';
}
function atRenderAccFilter(){
  const cnt = {lt20: 0, '20_50': 0, '50_80': 0, ge80: 0, na: 0};
  for (const r of atRows()) cnt[atAccBandOf(r)]++;
  const opts = [
    {v: 'lt20', label: '<20%', cnt: cnt.lt20},
    {v: '20_50', label: '20%~50%', cnt: cnt['20_50']},
    {v: '50_80', label: '50%~80%', cnt: cnt['50_80']},
    {v: 'ge80', label: '≥80%', cnt: cnt.ge80},
    {v: 'na', label: '无数据', cnt: cnt.na},
  ];
  const tip = '成交消耗率＝竞价成交额÷撮合时涨停委买额×100%；无数据＝撮合时涨停委买额或竞价成交额缺失，仅出现在「无数据」档';
  atDDMount('acc', 'atAccDD', '成交消耗率', opts.map(o => ({...o, title: tip})), AT.accBands, false);
}
function atRenderOpenFilter(){
  const cnt = {lt0: 0, '0_3': 0, '3_6': 0, '6_9': 0, ge9: 0, na: 0};
  for (const r of atRows()) cnt[atOpenBandOf(r)]++;
  const opts = [
    {v: 'lt0', label: '<0%（低开）', cnt: cnt.lt0},
    {v: '0_3', label: '0%~3%', cnt: cnt['0_3']},
    {v: '3_6', label: '3%~6%', cnt: cnt['3_6']},
    {v: '6_9', label: '6%~9%', cnt: cnt['6_9']},
    {v: 'ge9', label: '≥9%', cnt: cnt.ge9},
    {v: 'na', label: '无数据', cnt: cnt.na},
  ];
  const tip = '开盘涨幅＝09:25 开盘涨幅；无数据＝无 09:25 价格档，仅出现在「无数据」档';
  atDDMount('open', 'atOpenDD', '开盘涨幅', opts.map(o => ({...o, title: tip})), AT.openBands, false);
}
function atRenderLbFilter(){
  const vals = Array.from(new Set(atRows().map(r => String(kplBoardBoards(r.state))))).sort((a, b) => Number(b) - Number(a));
  if (AT.lbBands.length) AT.lbBands = AT.lbBands.filter(v => vals.includes(v));   // 换日后原档位无此板数时剔除
  const cnt = {};
  for (const r of atRows()){ const b = String(kplBoardBoards(r.state)); cnt[b] = (cnt[b] || 0) + 1; }
  const opts = vals.map(v => ({v, label: v === '0' ? '--（无连板串）' : v + '板', cnt: cnt[v] || 0}));
  const tip = '连板数取连板串板数（如 3天4板→4）；无连板串个股在「--」档';
  atDDMount('lb', 'atLbDD', '连板', opts.map(o => ({...o, title: tip})), AT.lbBands, false);
}
function atRenderSrcFilter(){
  const cnt = {};
  for (const r of atRows()){
    const chips = (AT.sourceChips || {})[r.code6] || [];
    if (!chips.length) cnt['--'] = (cnt['--'] || 0) + 1;
    else for (const c of chips) cnt[c] = (cnt[c] || 0) + 1;
  }
  const order = ['直播', '手动', '机会', '--'];
  const vals = Object.keys(cnt).sort((a, b) => (order.indexOf(a) + 99) - (order.indexOf(b) + 99) || a.localeCompare(b, 'zh'));
  if (AT.srcSel.length) AT.srcSel = AT.srcSel.filter(v => vals.includes(v));   // 换日后已无该来源时剔除
  const opts = vals.map(v => ({v, label: v === '--' ? '--（无来源）' : (AT_SRC_CN[v] || v), cnt: cnt[v] || 0,
                              title: '竞价龙头选股源命中（播＝09:15 竞价看龙头直播推送；手动＝已勾选；机＝盘前机会早知道文章；明＝KPL 热点话题「明天炒什么」；首＝昨日涨停首板；连＝昨日连板）'}));
  atDDMount('src', 'atSrcDD', '来源', opts, AT.srcSel, false);
}
// 来源徽章显示精简映射：筛选值/后端芯片保持注册表徽章原文案（语料与读口不变），仅展示层缩短
const AT_SRC_CN = { '直播': '播', '机会': '机' };
function atSetAmtFilter(v){
  AT.amtOnly = v === 'amt' || v === 'both';
  AT.lastOnly = v === 'last' || v === 'both';
  AT.stockPage = 0; atRender();
}
function atClearFilters(){
  AT.tabFilter = []; AT.boardSel = []; AT.amtOnly = false; AT.lastOnly = false;
  AT.accBands = []; AT.openBands = []; AT.lbBands = []; AT.srcSel = [];
  const amtSel = $('atAmtSel'); if (amtSel) amtSel.value = '';
  AT.stockPage = 0; atRender();
}
function atAcceptCls(v, r){
  if (v == null) return '';
  if (atNum(r.residual_float_pct) >= 1) return 'kpl-up';
  if (atMblInPool(r)) return 'at-accept-inpool';
  return '';
}
function atPct(v){ const n = atNum(v); return n == null ? '--' : kfmtNum(n) + '%'; }
function atOpenTip(r){
  const src = r.openSrc === 'mbl_terminal' ? '当前源=MBL 撮合终值'
    : r.openSrc === 'tencent_open' ? '当前源=腾讯 gate 终值补源（榜外股）'
    : r.openSrc === 'tencent_live' ? '当前源=腾讯窗内实时快照（双源缺位股，非终值，与撮合终值存在撮合前漂移）'
    : r.openSrc === 'series_last' ? '当前源=序列末帧竞价涨幅（gate 终值档落库前的窗内过程口径，随流实时刷新）'
    : '当前源=缺位（无可用数据）';
  return '开盘涨幅＝09:25 撮合开盘涨幅（终值链 mbl_terminal＞tencent_open＞tencent_live；窗内过程值带 * 标记）。' + src
    + (r.openPrN != null ? '（开盘价 ' + r.openPrN + '）' : '');
}
function atAgg(members){
  const pcts = members.map(m => atNum(m.jj_percent)).filter(v => v != null);
  const turs = members.map(m => atNum(m.jj_turnover)).filter(v => v != null);
  const amts = members.map(m => atNum(m.jj_amount)).filter(v => v != null);
  return {
    pct: pcts.length ? pcts.reduce((a, b) => a + b, 0) / pcts.length : null,
    tur: turs.length ? turs.reduce((a, b) => a + b, 0) / turs.length : null,
    amt: amts.length ? amts.reduce((a, b) => a + b, 0) : null,
  };
}
function atBoardSortBy(key){ lbSortToggle(AT.boardSort, key); atRender(); }
function atStockSortBy(key){ lbSortToggle(AT.stockSort, key); atRender(); }
// 翻页=本地切片；全量排序后切片，越界回缩
const AT_STOCK_PAGE_SIZE = 20;
function atStockPageGo(p){ AT.stockPage = Math.max(0, p); atRender(); }
// 浮动翻页窗（同竞价龙头 alPager：上一页/跳页下拉/下一页/共 N 页；固定视口右下角）
function atPagerHtml(page, total){
  const nav = total > 1
    ? `<button ${page <= 0 ? 'disabled' : ''} onclick="atStockPageGo(${page - 1})">‹ 上一页</button>`
      + `<select class="n" title="跳页" onchange="atStockPageGo(parseInt(this.value,10)-1)">`
      + Array.from({length: total}, (_, i) => `<option value="${i + 1}"${page === i ? ' selected' : ''}>第 ${i + 1} / ${total} 页</option>`).join('')
      + `</select>`
      + `<button ${page >= total - 1 ? 'disabled' : ''} onclick="atStockPageGo(${page + 1})">下一页 ›</button>`
    : '';
  return '<span class="pager">' + nav + `<span class="cnt">共 ${total} 页</span></span>`;
}
function atSelect(name){ AT.sel = (name && AT.sel !== name) ? name : ''; AT.stockPage = 0; atRender(); }
function atPickHeadToggle(){
  if (AT.pickBusy) return;
  const rows = AT.lastDecorated || [];
  if (!rows.length) return;
  const all = rows.every(r => (AT.picks || {})[r.code6]);
  for (const r of rows){
    if (all) delete AT.picks[r.code6];   // 全选态再点＝反选
    else AT.picks[r.code6] = {code: r.code6, name: r.name};
  }
  AT.picksDirty = true;
  atRender();
}
function kplNowHms(){
  const n = new Date();
  return n.getHours() + ':' + String(n.getMinutes()).padStart(2, '0') + ':' + String(n.getSeconds()).padStart(2, '0');
}
// 读口降级横幅：同请求域保留上次好档时披露（换日空态无此横幅）；成功刷新后清除
function atRenderReadStale(){
  const el = $('atReadStale');
  if (!el) return;
  if (!AT.readStale){ el.style.display = 'none'; el.innerHTML = ''; return; }
  el.style.display = '';
  // 代理 502 路径 reason=「读口失败：HTTP 502」，展示层去前缀避免叠语
  const why = esc(String(AT.error || '未知').replace(/^读口失败：/, ''));
  el.innerHTML = '● 本次刷新读口失败（' + why + '），仍展示上次成功刷新（'
    + esc(AT.lastGoodAt || '--') + '）的数据；列表非实时，下轮心跳自动重试';
}
async function atLoad(force){
  if (AT.loading && !force) return;
  AT.loading = true;
  const seq = ++AT.seq;
  try {
    const sel = kplSelDate();
    const date = sel === kplTodayKey() ? '' : sel;   // 今天=最新语义（不传日期参）
    const qs = date ? '?date=' + encodeURIComponent(date) : '';
    let r = null, jy = null;
    try { r = await jget('/api/hotlist-jev/auction-trial' + qs, 25000); }
    catch (e) { r = {ok: false, degraded: true, reason: '读口失败：' + (e && e.message ? e.message : e)}; }
    try { jy = await jget('/api/hotlist-jev/jiuyan-action' + qs, 25000); }
    catch (e) { jy = {ok: false, degraded: true, reason: '读口失败：' + (e && e.message ? e.message : e)}; }
    try {
      // 节点档请求恒带选中日 date：选中日档缺时读口回退至更早最新档并带
      // dateFallback（served≠选中日同按回退档守卫），T-1 节点取档内 node；
      // 不带 date 则取最新档且无回退标记，prevNode 分支会取到 T-2 档期
      const nr = await jget('/api/hotlist-jev/sector-nodes?days=5&date=' + encodeURIComponent(sel), 25000);
      AT.nodesRows = {};
      for (const row of ((nr.doc && nr.doc.rows) || [])) AT.nodesRows[row.board] = row;
      AT.nodesFb = (nr && (nr.dateFallback
        || ((nr.doc && nr.doc.tradingDate && nr.doc.tradingDate !== sel)
          ? {requested: sel, served: nr.doc.tradingDate} : null))) || null;
    } catch (e) { if (seq === AT.seq){ AT.nodesRows = {}; AT.nodesFb = null; } }
    try {
      const an = await jget('/api/hotlist-jev/auction-sector-nodes' + (date ? '?date=' + encodeURIComponent(date) : ''), 25000);
      AT.auctionRows = {};
      for (const row of ((an.doc && an.doc.rows) || [])) AT.auctionRows[row.board] = row;
      AT.auctionState = an.state || null;
      AT.auctionError = (an.ok === false || an.degraded) ? (an.reason || an.error || '数据暂不可用') : null;
      // 整档原料缺（快照缺/宇宙缺）→ 竞价口径当日不存在，整列回落 T-1 收盘定档；
      // 「不可判」仅限 ok 档内个别板块真不可判，两态不混用
      AT.auctionDegraded = (an.doc && an.doc.degraded)
        ? ((an.doc.meta && (an.doc.meta.snapshotMissing || an.doc.meta.promPoolError)) || '原料缺') : null;
      if (AT.auctionDegraded) AT.auctionRows = {};
    } catch (e) {
      if (seq === AT.seq){
        AT.auctionRows = {}; AT.auctionState = null; AT.auctionDegraded = null;
        AT.auctionError = '读口失败：' + (e && e.message ? e.message : e);
      }
    }
    if (seq !== AT.seq) return;
    // 试盘日档读口降级：同请求域（未换日）保留上次好档不清屏，横幅披露降级原因
    // 与数据时刻；换日/无档不保留，空态如实（不冒充其它日数据）
    const keepStale = !(r && r.doc) && !!AT.doc && (AT.docReqDay || '') === (date || '');
    if (keepStale){
      AT.error = (r && (r.reason || r.error)) || '数据暂不可用';
      AT.readStale = true;
    } else {
      AT.readStale = null;
      AT.dates = (r && r.dates) || [];
      AT.doc = (r && r.doc) || null;
      AT.docReqDay = date || '';
      if (AT.doc) AT.lastGoodAt = kplNowHms();
      AT.nameMiss = (r && r.nameMissCount) || 0;
      AT.boardMiss = (r && r.boardMissCount) || 0;
      AT.boardMeta = (r && r.boardMeta) || null;
      AT.unmapped = (r && r.bridgeUnmapped) || [];
      AT.rootMeta = (r && r.rootMeta) || null;
      AT.prevPctMiss = (r && r.prevPctMissCount) || 0;
      AT.priceMiss = (r && r.priceMissCount) || 0;
      AT.fb = (r && r.dateFallback) || null;
      AT.trialState = (r && r.trialState) || null;
      AT.error = (r && (r.ok === false || r.degraded)) ? (r.reason || r.error || '数据暂不可用') : null;
    }
    AT.jy.doc = (jy && jy.doc) || null;
    AT.jy.fb = (jy && jy.dateFallback) || null;
    AT.jy.error = (jy && (jy.ok === false || jy.degraded)) ? (jy.reason || jy.error || '数据暂不可用') : null;
    // 手动选股名单 + 来源芯片（多源选股）：服务端权威态回读；本地未提交勾选
    // （AT.picksDirty）不被轮询覆写。在途期保持 loading，防 3s 轮询并发旧包覆写。
    const atDay = (AT.doc && AT.doc.tradingDate) || date || '';
    if (atDay){
      try {
        const pk = await jget('/api/hotlist-jev/auction-leaders/picks?date=' + encodeURIComponent(atDay), 25000);
        if (seq !== AT.seq) return;
        if (pk && pk.ok === false) throw new Error(pk.reason || '名单读口降级');
        const server = {};
        for (const p of ((pk && pk.picks) || [])) server[p.code] = p;
        AT.serverPicks = server;
        AT.sourceChips = (pk && pk.sourceChips) || {};
        if (!AT.picksDirty){
          AT.picks = {};   // 无本地脏增量 → 勾选态=服务端权威
          for (const k of Object.keys(server)) AT.picks[k] = server[k];
        }
      } catch (e) {
        if (seq === AT.seq){
          AT.serverPicks = {};
          AT.sourceChips = {};
          if (!AT.picksDirty) AT.picks = {};
          if (window.sbLog) sbLog('warn', '[竞价试盘] 手动选股名单读失败：' + (e && e.message ? e.message : e));
        }
      }
    } else {
      AT.serverPicks = {}; AT.sourceChips = {};
      if (!AT.picksDirty) AT.picks = {};
    }
    // 服务日只进 tooltip：回写会把「最新」态钉成历史日，轮询随后按历史日取数
    // 服务日只经 KPI 日期条展示（kplKpiDate）
    if (AT.sel){
      const names = atBoardModel().boards.map(b => b.name);
      if (AT.sel !== '__noboard__' && !names.includes(AT.sel)) AT.sel = '';
    }
    atRender();
  } finally {
    // 在途标记 finally 兜底：读口慢/挂死不再永久停摆自动刷新心跳；
    // 旧调用不触碰新调用在途标记（seq 守卫）
    if (seq === AT.seq) AT.loading = false;
  }
}
const AT_PCT_TIP = '竞价涨幅＝试盘结束时点的匹配涨幅：09:25 结束为撮合冻结值；09:20 前结束为撤单前的时点值。';
function atRender(){
  if (STATE.view !== 'kpltrial') return;
  atRenderReadStale();
  atRenderTabFilters();
  atRenderAccFilter();
  atRenderOpenFilter();
  atRenderLbFilter();
  atRenderSrcFilter();
  const clearBtn = $('atClearBtn');
  if (clearBtn) clearBtn.style.display =
    (AT.tabFilter.length || AT.boardSel.length || AT.amtOnly || AT.lastOnly || AT.accBands.length || AT.openBands.length || AT.lbBands.length || AT.srcSel.length) ? '' : 'none';
  const model = atBoardModel();
  atRenderBoardFilter();   // 依赖 atBoardModel 刷新后的 AT.codeBoards 归属计数
  const q = String(($('atPlateSearch') || {}).value || '').trim().toLowerCase();
  const sq = String(($('atStockSearch') || {}).value || '').trim().toLowerCase();
  const sel = AT.sel;
  let ph = '<thead><tr><th>#</th>'
    + lbThSort('板块', 'name', AT.boardSort, 'atBoardSortBy')
    + lbThSort('节点', 'node', AT.boardSort, 'atBoardSortBy', '当日 9:27 竞价冻结节点优先（先手/冰点/强承接，tooltip 带判据；原料闭合下个别板块缺 → 不可判）；未冻结/原料缺/无竞价档时回落昨日（T-1）收盘定档节点，与连板行情板块列表同口径同源。')
    + lbThSort('试盘', 'n', AT.boardSort, 'atBoardSortBy')
    + lbThSort('开盘涨幅均值', 'pct', AT.boardSort, 'atBoardSortBy', '开盘涨幅均值＝板块成员 09:25 开盘涨幅的平均（缺值不计入）；与右表 09:15 竞价涨幅不同时点。')
    + lbThSort('竞价成交额合计', 'amt', AT.boardSort, 'atBoardSortBy')
    + lbThSort('竞价换手均值', 'tur', AT.boardSort, 'atBoardSortBy')
    + '</tr></thead><tbody>';
  const aggRow = (name, members, extra) => {
    const a = atAgg(members);
    return `<tr${sel === name ? ' class="on"' : ''} onclick="atSelect('${js(name)}')">`
      + `<td class="kpl-uni">${extra.idx}</td><td>${extra.label}</td><td>${extra.node}</td>`
      + `<td class="kpl-uni" title="试盘家数＝该板块竞价试盘的个股数量（一股属多板块各计一次${name === '' ? '；全部行按个股去重' : ''}）。">${members.length}</td>`
      + `<td class="kpl-uni ${kcls(a.pct)}">${atPct(a.pct)}</td>`
      + `<td class="kpl-uni">${a.amt != null ? kfmtAmt(a.amt) : '--'}</td>`
      + `<td class="kpl-uni">${atPct(a.tur)}</td></tr>`;
  };
  let pn = 0;
  if (!q) pn++, ph += aggRow('', atRows(), {idx: '--', label: esc('全部'), node: '<span style="color:var(--muted2)">--</span>'});
  const nodeOrdOf = b => { const ar = AT.auctionRows[b.name]; if (ar && ar.node && AUCTION_NODE_ORD[ar.node] != null) return AUCTION_NODE_ORD[ar.node]; const p = lbPrevNodeOf(AT.nodesRows[b.name], AT.nodesFb); return p != null && NODE_ORD[p] != null ? NODE_ORD[p] : null; };
  let bsort = [...model.boards];
  bsort.sort((a, b) => {
    const k = AT.boardSort.key, d = AT.boardSort.dir;
    const va = k === 'name' ? a.name : k === 'n' ? a.members.length
      : k === 'node' ? nodeOrdOf(a)
      : k === 'pct' ? atAgg(a.members).pct : k === 'amt' ? atAgg(a.members).amt
      : atAgg(a.members).tur;
    const vb = k === 'name' ? b.name : k === 'n' ? b.members.length
      : k === 'node' ? nodeOrdOf(b)
      : k === 'pct' ? atAgg(b.members).pct : k === 'amt' ? atAgg(b.members).amt
      : atAgg(b.members).tur;
    if (k !== 'name') {
      if (va == null && vb == null) return a.name.localeCompare(b.name, 'zh');
      if (va == null) return 1;
      if (vb == null) return -1;
    }
    return k === 'name' ? d * String(va).localeCompare(String(vb), 'zh') : d * ((va > vb ? 1 : va < vb ? -1 : 0) || a.name.localeCompare(b.name, 'zh'));
  });
  for (const b of bsort){
    if (q && !b.name.toLowerCase().includes(q)) continue;
    pn++;
    ph += aggRow(b.name, b.members, {idx: pn, label: esc(b.name), node: atNodeCellHtml(b.name)});
  }
  if (model.unboarded.length && (!q || '未分板块'.includes(q))){
    pn++;
    const bm = AT.boardMeta || {};
    const tip = model.master
      ? '主数据未解析（韭研产业树与 KPL 题材均无此股归属）且未入当日涨停分组'
      : '板块库未收录且未入当日涨停分组，暂不归属板块'
        + (bm.reason ? '（板块库暂不可用）' : '');
    const label = `<span class="badge" style="background:#f1f5f9;color:#475569" title="${tip}">未分板块</span>`;
    const a = atAgg(model.unboarded);
    ph += `<tr${sel === '__noboard__' ? ' class="on"' : ''} onclick="atSelect('__noboard__')">`
      + `<td class="kpl-uni">${pn}</td><td>${label}</td><td><span style="color:var(--muted2)">--</span></td><td class="kpl-uni">${model.unboarded.length}</td>`
      + `<td class="kpl-uni ${kcls(a.pct)}">${atPct(a.pct)}</td>`
      + `<td class="kpl-uni">${a.amt != null ? kfmtAmt(a.amt) : '--'}</td><td class="kpl-uni">${atPct(a.tur)}</td></tr>`;
  }
  const hasRows = atRows().length > 0;
  $('atPlateTable').innerHTML = (pn || hasRows) ? ph + '</tbody>'
    : '<tbody><tr><td class="empty">' + (q ? '无匹配板块（过滤词无命中）' : '暂无数据（等待试盘日档到流）') + '</td></tr></tbody>';
  frzPin($('atPlateTable'), [0, 1]);   // 冻结 #+板块（板块列钉住需先钉其左侧序号列，避免滚动遮挡）
  let rightRows;
  if (sel === '__noboard__') rightRows = model.unboarded;
  else if (sel){ const b = model.boards.find(x => x.name === sel); rightRows = b ? b.members : []; }
  else rightRows = atRows();
  if (sq) rightRows = rightRows.filter(r =>
    kplStockHit(r.name, r.code, sq)
    || String(((AT.codeBoards[r.code6] || []).join('·')) || '').toLowerCase().includes(sq));
  if (AT.tabFilter.length) rightRows = rightRows.filter(r => (r.mblTabs || []).some(t => AT.tabFilter.includes(t)));
  if (AT.boardSel.length) rightRows = rightRows.filter(r => {
    const bs = AT.codeBoards[r.code6] || [];
    return AT.boardSel.some(s => s === '__noboard__' ? !bs.length : bs.includes(s));
  });
  if (AT.amtOnly) rightRows = rightRows.filter(r => atNum(r.jj_amount) > 3000 * 10000);   // 未公布(null)不入选
  if (AT.lastOnly) rightRows = rightRows.filter(r => atNum(r.last_amount) > 2000 * 10000);
  if (AT.accBands.length) rightRows = rightRows.filter(r => AT.accBands.includes(atAccBandOf(r)));
  if (AT.openBands.length) rightRows = rightRows.filter(r => AT.openBands.includes(atOpenBandOf(r)));
  if (AT.lbBands.length) rightRows = rightRows.filter(r => AT.lbBands.includes(String(kplBoardBoards(r.state))));
  if (AT.srcSel.length) rightRows = rightRows.filter(r => {
    const chips = (AT.sourceChips || {})[r.code6] || [];
    return AT.srcSel.some(s => s === '--' ? !chips.length : chips.includes(s));
  });
  $('atStockTitle').textContent = sel === '__noboard__' ? '未分板块'
    : sel ? sel + '板块' : '全部';
  const decorated = rightRows.map(r => {
    return {...r, jjPctN: atNum(r.jj_percent), jjTurN: atNum(r.jj_turnover),
            boardStr: model.master ? (AT.codeDisp[r.code6] || '')
                                   : (AT.codeBoards[r.code6] || []).join('·'),
            jjAmtN: atNum(r.jj_amount), priceN: atNum(r.price),
            acceptN: atNum(r.consume_pct),
            residualN: atNum(r.residual_queue),
            residualFloatPctN: atNum(r.residual_float_pct),
            aucPctN: atNum(r.pct0915),
            openPctN: atNum(r.pct0925), openPrN: atNum(r.p0925),
            openSrc: r.open0925Src,
            prePctN: atNum(r.pre_percent), floatN: atNum(r.circulated_value),
            firstN: atNum(r.first_amount), firstAddN: atNum(r.first_add),
            maxN: atNum(r.max_amount), lastN: atNum(r.last_amount),
            boardN: kplBoardBoards(r.state)};
  });
  for (const d of decorated) d.acceptCls = atAcceptCls(d.acceptN, d);
  const skey = AT.stockSort.key, sdir = AT.stockSort.dir;
  decorated.sort((a, b) => {
    const va = skey === 'code' ? a.code : skey === 'name' ? (a.name || a.jyName || '')
      : skey === 'board' ? String(a.boardStr || '')
      : skey === 'end' ? String(a.end_time || '') : skey === 'start' ? String(a.start_time || '')
      : skey === 'bk' ? String(a.bk_name || '') : (a[skey] ?? null);
    const vb = skey === 'code' ? b.code : skey === 'name' ? (b.name || b.jyName || '')
      : skey === 'board' ? String(b.boardStr || '')
      : skey === 'end' ? String(b.end_time || '') : skey === 'start' ? String(b.start_time || '')
      : skey === 'bk' ? String(b.bk_name || '') : (b[skey] ?? null);
    if (va == null && vb == null) return String(a.code).localeCompare(String(b.code));
    if (va == null) return 1;
    if (vb == null) return -1;
    const cmp = (typeof va === 'string' || typeof vb === 'string') ? String(va).localeCompare(String(vb), 'zh') : (va > vb ? 1 : va < vb ? -1 : 0);
    return sdir * (cmp || String(a.code).localeCompare(String(b.code)));
  });
  const atTotalPages = Math.max(1, Math.ceil(decorated.length / AT_STOCK_PAGE_SIZE));
  if (AT.stockPage >= atTotalPages) AT.stockPage = atTotalPages - 1;
  if (AT.stockPage < 0) AT.stockPage = 0;
  const pagerFloat = $('atPagerFloat');
  if (pagerFloat){
    const showPager = AT.listView === 'trial' && decorated.length > 0;
    pagerFloat.style.display = showPager ? '' : 'none';
    pagerFloat.innerHTML = showPager ? atPagerHtml(AT.stockPage, atTotalPages) : '';
  }
  const pageRows = decorated.slice(AT.stockPage * AT_STOCK_PAGE_SIZE, (AT.stockPage + 1) * AT_STOCK_PAGE_SIZE);
  const atDerived = (AT.doc || {}).source === 'kpl_bidding_series_derived';
  const pctTip = atDerived ? '竞价涨幅＝09:15 集合竞价起始的匹配涨幅（按竞价推送首次观测，约 3 秒粒度）。' : AT_PCT_TIP;
  const amtTip = k => atDerived
    ? (k === 'firstN' ? '首开额＝竞价开始第一笔观测的委买金额（元，观测值）。'
      : k === 'firstAddN' ? '首加额＝第一笔追加的委买增量（元，按逐笔观测计算）。'
      : k === 'maxN' ? '峰值额＝竞价期间委买金额的最高观测值（元）。'
      : '最终额＝竞价结束前最后一笔委买金额观测值（元）。')
    : k === 'firstN' ? '首开额＝试盘开始的首笔委买金额（元）。'
    : k === 'firstAddN' ? '首加额＝首笔追加的委买增量（元）。'
    : k === 'maxN' ? '峰值额＝试盘期间委买金额峰值（元）。'
    : '最终额＝试盘结束前最后的委买金额（元）。';
  let html = '<thead><tr><th title="勾选＝加入竞价龙头打标链（手动源）；再点取消；表头勾选＝全选当前筛选结果，再点反选"><input type="checkbox" id="atPickHead"'
    + (AT.pickBusy ? ' disabled' : '') + ' onclick="atPickHeadToggle()"></th><th>代码</th><th>名称</th>'
    + lbThSort('板块', 'board', AT.stockSort, 'atStockSortBy', '板块归属（韭研粗桶口径，多归属·分隔；未分板块显 --）。')
    + lbThSort('竞价涨幅', 'aucPctN', AT.stockSort, 'atStockSortBy')
    + lbThSort('开盘涨幅', 'openPctN', AT.stockSort, 'atStockSortBy')
    + lbThSort('竞价换手', 'jjTurN', AT.stockSort, 'atStockSortBy')
    + lbThSort('竞价成交额', 'jjAmtN', AT.stockSort, 'atStockSortBy')
    + lbThSort('成交消耗率', 'acceptN', AT.stockSort, 'atStockSortBy', '成交消耗率＝竞价成交额÷撮合时涨停委买额×100%；无数据显 --。色档：剩余封单占实际流通≥1% 红／全程在池至 09:25 撮合黄／其他黑。')
    + lbThSort('剩余封单', 'residualN', AT.stockSort, 'atStockSortBy', '剩余封单＝撮合时涨停委买额−竞价成交额（元）；括号内为占实际流通比。')
    + lbThSort('试盘开始', 'start', AT.stockSort, 'atStockSortBy')
    + lbThSort('试盘结束', 'end', AT.stockSort, 'atStockSortBy')
    + lbThSort('首开额', 'firstN', AT.stockSort, 'atStockSortBy')
    + lbThSort('首加额', 'firstAddN', AT.stockSort, 'atStockSortBy')
    + lbThSort('峰值额', 'maxN', AT.stockSort, 'atStockSortBy')
    + lbThSort('最终额', 'lastN', AT.stockSort, 'atStockSortBy')
    + lbThSort('现价', 'priceN', AT.stockSort, 'atStockSortBy')
    + lbThSort('连板', 'boardN', AT.stockSort, 'atStockSortBy')
    + lbThSort('昨涨幅', 'prePctN', AT.stockSort, 'atStockSortBy')
    + lbThSort('流通值', 'floatN', AT.stockSort, 'atStockSortBy')
    + lbThSort('KPL题材', 'bk', AT.stockSort, 'atStockSortBy')
    + '<th title="竞价龙头选股源命中（播＝09:15 竞价看龙头直播推送；手动＝已勾选；机＝盘前机会早知道文章；明＝KPL 热点话题「明天炒什么」；首＝昨日涨停首板；连＝昨日连板）">来源</th>'
    + '</tr></thead><tbody>';
  const pickDiff = atPicksDiff();
  const pickBar = $('atPickBar');
  if (pickBar){
    pickBar.innerHTML = AT.pickBusy ? '<span class="kpl-sub">提交中…</span>'
      : `<button class="at-pick-btn" ${pickDiff.toAdd.length || pickDiff.toRemove.length ? '' : 'disabled'} onclick="atPicksSubmit()">已选 ${Object.keys(AT.picks || {}).length} 只 · 加入竞价龙头打标链</button>`
        + (pickDiff.toRemove.length ? `<span class="kpl-sub">取消 ${pickDiff.toRemove.length} 只</span>` : '')
        + (AT.pickMsg ? `<span class="kpl-sub" title="${esc(AT.pickMsg.text || '')}">${esc(AT.pickMsg.text || '')}</span>` : '');
  }
  for (const r of pageRows){
    const name = r.name || r.jyName || '--';
    const nameTip = r.name ? '' : r.jyName ? '名称取自板块成员名单（行情名称缺失时）。'
      : '名称无数据。';
    const picked = !!(AT.picks || {})[r.code6];
    const chips = (AT.sourceChips || {})[r.code6] || [];
    const chipCls = { '手动': 'b-purple', '直播': 'b-blue', '机会': 'b-amber', '明': 'b-teal', '首': 'b-orange', '连': 'b-red' };
    const chipHtml = chips.length
      ? chips.map(b => `<span class="badge ${chipCls[b] || 'b-gray'}">${esc(AT_SRC_CN[b] || b)}</span>`).join(' ')
      : '<span style="color:var(--muted2)">--</span>';
    html += `<tr>`
      + `<td class="kpl-uni"><input type="checkbox" ${picked ? 'checked' : ''} ${AT.pickBusy ? 'disabled' : ''} title="勾选＝加入竞价龙头打标链（手动源）" onchange="atTogglePick('${js(r.code6)}', '${js(name)}', this.checked)"></td>`
      + `<td class="kpl-uni">${esc(r.code || '--')}</td>`
      + `<td${nameTip ? ` title="${esc(nameTip)}"` : ''}>${esc(name)}</td>`
      + `<td class="kpl-sub" title="${model.master
          ? '展示板块＝韭研打标分组名，无分组时取主数据所属实体中成员最多者（链顶）；实体多归属：' + esc(((AT.codeBoardsAll[r.code6] || []).join('·')) || '无')
          : '板块归属（韭研粗桶口径，多归属·分隔；未分板块显 --）'}">${r.boardStr ? esc(r.boardStr) : '--'}</td>`
      + `<td class="kpl-uni ${kcls(r.aucPctN)}" title="${esc(pctTip)}">${atPct(r.aucPctN)}</td>`
      + `<td class="kpl-uni ${kcls(r.openPctN)}" title="${atOpenTip(r)}">${atPct(r.openPctN)}${r.openSrc === 'tencent_live' || r.openSrc === 'series_last' ? '*' : ''}</td>`
      + `<td class="kpl-uni" title="${atDerived ? '竞价换手＝09:25 撮合成交量占流通股本比例；无撮合公布时按成交额÷流通市值估算' : '竞价换手＝试盘结束时点的撮合换手率'}">${atPct(r.jjTurN)}</td>`
      + `<td class="kpl-uni" title="${atDerived ? '竞价成交额＝09:25 撮合成交金额；掉池股为掉池前最后观测值' : '竞价成交额＝试盘结束时点的撮合成交金额'}">${r.jjAmtN != null ? kfmtAmt(r.jjAmtN) : '--'}</td>`
      + `<td class="kpl-uni ${r.acceptCls}" title="成交消耗率＝竞价成交额÷撮合时涨停委买额×100%（撮合时涨停委买额取试盘结束前最后一帧）；无数据显 --，可超 100%。色档：剩余封单占实际流通≥1% 红；全程在池至 09:25 撮合黄；其他黑。">${atPct(r.acceptN)}</td>`
      + `<td class="kpl-uni" title="剩余封单＝撮合时涨停委买额−竞价成交额（元）；括号内为占实际流通比">${r.residualN != null ? kfmtAmt(r.residualN) + (r.residualFloatPctN != null ? '（' + r.residualFloatPctN.toFixed(2) + '%）' : '') : '--'}</td>`
      + `<td class="kpl-uni"${atDerived ? ' title="试盘开始＝首次观测到试盘单的时间"' : ''}>${esc(String(r.start_time || '--'))}</td>`
      + `<td class="kpl-uni"${atDerived ? ' title="试盘结束＝最后观测到试盘单的时间（09:25 为在池至撮合）"' : ''}>${esc(String(r.end_time || '--'))}</td>`
      + `<td class="kpl-uni" title="${esc(amtTip('firstN'))}">${r.firstN != null ? kfmtAmt(r.firstN) : '--'}</td>`
      + `<td class="kpl-uni" title="${esc(amtTip('firstAddN'))}">${r.firstAddN != null ? kfmtAmt(r.firstAddN) : '--'}</td>`
      + `<td class="kpl-uni" title="${esc(amtTip('maxN'))}">${r.maxN != null ? kfmtAmt(r.maxN) : '--'}</td>`
      + `<td class="kpl-uni" title="${esc(amtTip('lastN'))}">${r.lastN != null ? kfmtAmt(r.lastN) : '--'}</td>`
      + `<td class="kpl-uni"${atDerived ? ' title="现价＝实时行情快照（约每分钟刷新）"' : ''}>${r.priceN != null ? kfmtNum(r.priceN) : '--'}</td>`
      + `<td title="连板状态（仅连板股提供）">${esc(r.state || '--')}</td>`
      + `<td class="kpl-uni ${kcls(r.prePctN)}" title="昨涨幅＝昨日涨幅（未复权）">${atPct(r.prePctN)}</td>`
      + `<td class="kpl-uni" title="流通值＝实际流通市值">${r.floatN != null ? kfmtAmt(r.floatN) : '--'}</td>`
      + `<td class="kpl-sub" title="题材概念（仅参考，分组以左侧板块为准）· 名称来源：${r.bkNameSrc === 'mbl_same' ? '同日榜单' : r.bkNameSrc === 'mbl_prev' ? '前日榜单' : r.bkNameSrc === 'bid_plate' ? '竞价推送' : '无数据'}">${esc(String(r.bk_name || '').slice(0, 16) || '--')}</td>`
      + `<td>${chipHtml}</td></tr>`;
  }
  $('atStockTable').innerHTML = decorated.length ? html + '</tbody>'
    : '<tbody><tr><td class="empty">' + (sq ? '无匹配个股（搜索词无命中）'
      : (AT.tabFilter.length || AT.boardSel.length || AT.amtOnly || AT.lastOnly || AT.accBands.length || AT.openBands.length || AT.lbBands.length || AT.srcSel.length) ? '当前筛选无匹配个股（可清除筛选）'
      : AT.doc ? ((sel && sel !== '__noboard__' && !rightRows.length) ? (AT.tabFilter.length ? '该板块今日无所选页签跟踪的个股（可放宽筛选查看全部）' : '该板块今日无试盘个股（板块存在但成员未出涨停价试盘单）') : (AT.tabFilter.length ? '当日无所选页签跟踪的个股（可放宽筛选查看全部）' : '试盘列表为空（当日全市场无试盘个股属合法事实）'))
      : '等待当日试盘数据') + '</td></tr></tbody>';
  frzPin($('atStockTable'), [0, 1, 2]);   // 冻结 选+代码+名称
  AT.lastDecorated = decorated.map(r => ({code6: r.code6, name: r.name || r.jyName || ''}));
  const pickHead = $('atPickHead');
  if (pickHead){
    const n = decorated.filter(r => (AT.picks || {})[r.code6]).length;
    pickHead.checked = decorated.length > 0 && n === decorated.length;
    pickHead.indeterminate = n > 0 && n < decorated.length;
  }
  // 降级经 sbLog/底部横幅披露
  const cov = [];
  if (AT.prevPctMiss) cov.push(`昨涨幅缺 ${AT.prevPctMiss}`);
  if (AT.priceMiss) cov.push(`现价缺 ${AT.priceMiss}`);
  if (AT.nameMiss) cov.push(`名称缺失 ${AT.nameMiss} 只`);
  if (model.unboarded.length) cov.push(`未分板块 ${model.unboarded.length} 只`);
  if (AT.trialState && (AT.trialState.open0925SupN > 0 || AT.trialState.open0925MissingN > 0))
    cov.push(`撮合终值 腾讯补 ${AT.trialState.open0925SupN}/缺 ${AT.trialState.open0925MissingN}`);
  if (AT.fb) cov.push(`日档回退 ${AT.fb.requested}→${AT.fb.served}`);
  if (AT.unmapped && AT.unmapped.length) cov.push(`桥未收录 ${AT.unmapped.length} 词`);
  if (AT.auctionState === 'not_due') cov.push('竞价节点未冻结（9:27 后定档）');
  else if (AT.auctionDegraded) cov.push('竞价节点原料缺，显示 T-1 收盘定档');
  else if (AT.auctionState === 'settled_unpersisted') cov.push('竞价节点原料未闭合');
  if (cov.length && window.sbLog) sbLog('warn', '[竞价试盘] ' + cov.join('；'));
  if (AT.error && window.sbLog) sbLog('error', '[竞价试盘] ' + AT.error);
  if (AT.jy.error && window.sbLog) sbLog('error', '[竞价试盘] 韭研打标链：' + AT.jy.error);
  if (AT.auctionError && window.sbLog) sbLog('error', '[竞价试盘] 竞价冻结节点：' + AT.auctionError);
  kplFitHeight('#tab-kpltrial .kpl-layout');
}

// ── 手动选股（多源选股第 1 源）：勾选入竞价龙头打标链 ─────────────────────
// 勾选态本地暂存（AT.picks，脏标记 AT.picksDirty 防轮询覆写）；按钮批量提交
// 与服务端权威态（AT.serverPicks）的差集：新增走 /pick，取消走 /unpick。
function atTogglePick(code6, name, on){
  AT.picks = AT.picks || {};
  if (on) AT.picks[code6] = {code: code6, name: name};
  else delete AT.picks[code6];
  AT.picksDirty = true;
  atRender();
}
function atPicksDiff(){
  const cur = AT.picks || {}, srv = AT.serverPicks || {};
  const toAdd = Object.keys(cur).filter(c => cur[c] && !srv[c]);
  const toRemove = Object.keys(srv).filter(c => !cur[c]);
  return {toAdd, toRemove};
}
async function atPicksSubmit(){
  if (AT.pickBusy) return;
  const date = (AT.doc && AT.doc.tradingDate) || kplSelDate() || '';
  if (!date) return;
  const diff = atPicksDiff();
  if (!diff.toAdd.length && !diff.toRemove.length) return;
  AT.pickBusy = true;
  AT.pickMsg = null;
  atRender();
  const parts = [];
  try {
    if (diff.toAdd.length){
      const r = await jpost('/api/hotlist-jev/auction-leaders/pick',
        {date: date, codes: diff.toAdd});
      parts.push(r && r.ok
        ? (r.action === 'labeled' ? '新增已入链并打标'
          : r.action === 'pending' ? '新增已入名单（待打标：' + (r.reason || '晨跑自动带上') + '）'
          : '新增已在打标链')
        : '新增提交未成功：' + ((r && (r.error || r.reason)) || '未知'));
      if (r && r.rejected && r.rejected.length) parts.push('试盘列表外 ' + r.rejected.length + ' 只被拒');
    }
    if (diff.toRemove.length){
      const ru = await jpost('/api/hotlist-jev/auction-leaders/unpick',
        {date: date, codes: diff.toRemove});
      parts.push(ru && ru.ok ? '已取消 ' + ru.removed + ' 只' + (ru.labeledKept && ru.labeledKept.length ? '（已打标 ' + ru.labeledKept.length + ' 只档案保留）' : '')
        : '取消未成功：' + ((ru && (ru.error || ru.reason)) || '未知'));
    }
    AT.pickMsg = {ok: !/未成功/.test(parts.join('；')), text: parts.join('；')};
    AT.picksDirty = false;
  } catch (e) {
    AT.pickMsg = {ok: false, text: '提交失败：' + (e && e.message ? e.message : e)};
  }
  AT.pickBusy = false;
  atLoad(true);   // 强制回读名单权威态（在途轮询由 seq 守卫丢弃）
}
