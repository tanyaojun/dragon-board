const ZT_CN = ['零', '一', '二', '三', '四', '五', '六', '七', '八', '九', '十'];
function kplZtLong(n){
  if (!Number.isInteger(n) || n < 1) return '';
  if (n <= 10) return '龙' + ZT_CN[n];
  if (n < 20) return '龙十' + (n % 10 ? ZT_CN[n % 10] : '');
  return '龙' + ZT_CN[Math.floor(n / 10)] + '十' + (n % 10 ? ZT_CN[n % 10] : '');
}
// 亿/万单位串→数值；纯数字原样；无法解析 NaN
function knumUnit(v){
  if (typeof v === 'number') return Number.isFinite(v) ? v : NaN;
  if (typeof v !== 'string') return NaN;
  const m = v.trim().match(/^(-?\d+(?:\.\d+)?)\s*(亿|万)?$/);
  if (!m) return NaN;
  let n = parseFloat(m[1]);
  if (m[2] === '亿') n *= 1e8;
  else if (m[2] === '万') n *= 1e4;
  return n;
}
// epoch 秒→HH:MM（本机时区；无效 '--'）
function kfmtHm(v){
  if (typeof v === 'number' && Number.isFinite(v) && v > 1e9){
    const d = new Date(v * 1000);
    return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }
  if (typeof v === 'string' && v.trim()) return v.trim();
  return '--';
}
// 连板高度："6天5板"→5、"3连板"→3、"首板"→1、未知→0
function kplZtHeight(state){
  const s = String(state || '');
  let m = s.match(/(\d+)\s*天\s*(\d+)\s*板/);
  if (m) return parseInt(m[2], 10);
  m = s.match(/(\d+)\s*连板/);
  if (m) return parseInt(m[1], 10);
  return s.includes('首板') ? 1 : 0;
}
const ztKey = r => String(r.zt_reason || '').trim() || '（无原因）';
function kplZtLeaderMap(rows){
  const groups = new Map();
  for (const r of rows){
    const key = ztKey(r);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(r);
  }
  const out = {};
  for (const [key, list] of groups){
    list.sort((a, b) =>
      (kplZtHeight(b.state) - kplZtHeight(a.state))
      || ((typeof a.zt_time === 'number' ? a.zt_time : Infinity) - (typeof b.zt_time === 'number' ? b.zt_time : Infinity))
      || ((knumUnit(b.main_net) || 0) - (knumUnit(a.main_net) || 0)));
    out[key] = list.map(r => r.stock_id);
  }
  return out;
}
function kplZtAgg(rows){
  const rank = KPL.ztRank.byId;
  const agg = new Map();
  for (const r of rows){
    const key = ztKey(r);
    const a = agg.get(key) || {name: key, n: 0, main_net: 0, mnN: 0, plateIds: new Map()};
    a.n++;
    const mn = knumUnit(r.main_net);
    if (Number.isFinite(mn)){ a.main_net += mn; a.mnN++; }
    if (r.plate_id) a.plateIds.set(r.plate_id, (a.plateIds.get(r.plate_id) || 0) + 1);
    agg.set(key, a);
  }
  const list = [...agg.values()];
  for (const a of list){
    // 强度/量比按 PlateID 精确匹配（pos21=801xxx 同码制）
    a.plateId = [...a.plateIds.entries()].sort((x, y) => y[1] - x[1])[0]?.[0] || null;
    const sr = (rank && a.plateId) ? rank.get(String(a.plateId)) : null;
    a.strength = sr ? sr.strength : null;
    a.volume_ratio = sr ? sr.volume_ratio : null;
    a.rankMiss = sr ? '' : ((rank && a.plateId) ? 'ID ' + a.plateId + ' 不在排行快照' : '组内无板块ID');
  }
  return list;
}
// 仅涨停池页有强度/量比（炸板/跌停 pid=2/3 不下发 plate_id）
function kplZtEnsureRanking(view){
  view = view || 'kplzt';
  const conf = DABAN_PAGES[view];
  const snap = KPL.daban[conf.pid];
  // 排行快照日期跟随数据自身 date（周末/节假日=最近交易日）
  const date = KPL.dabanMode[view] === 'history' ? (KPL.dabanDate[view] || KPL.today)
    : (snap && snap.date ? snap.date : KPL.today);
  const st = KPL.ztRank;
  if (st.date === date && st.loading) return;   // 在飞防抖：4s 轮询重入不重复发
  if (st.date === date && (st.byId || st.note) && Date.now() - st.at < 30000) return;
  st.date = date; st.at = Date.now(); st.byId = null; st.note = ''; st.loading = true;
  const d = date;
  fetch(KPL_API + '/sector-ranking?date=' + date)
    .then(r => r.json().catch(() => ({ok: false, reason: 'HTTP ' + r.status})))
    .then(j => {
      if (st.date !== d) return;
      if (j.ok){
        st.byId = new Map();
        const put = it => { if (it && it.plate_id != null) st.byId.set(String(it.plate_id), it); };
        for (const it of (j.items || [])) put(it);
        for (const list of Object.values(j.sons || {})) for (const it of (list || [])) put(it);
      } else {
        st.note = (j.reason || '读取失败') + (j.error ? '：' + j.error : '');
        if (window.sbLog) sbLog('warn', '[池页] 板块排行快照读取失败（强度/量比列显 --）：' + st.note);
      }
      if (dabanOn(view)) kplDabanRender(view);
    })
    .catch(e => {
      if (st.date !== d) return;
      st.note = String(e.message || e);
      if (dabanOn(view)) kplDabanRender(view);
    })
    .finally(() => { if (st.date === d) st.loading = false; });
}
function kplZtSetAggSort(key){
  const s = KPL.ztAggSort;
  if (s.key === key) s.dir = -s.dir;
  else { s.key = key; s.dir = -1; }
  kplZtRender();
}
function kplZtSelect(name){
  KPL.dabanPlate.kplzt = (name && KPL.dabanPlate.kplzt !== name) ? name : '';
  kplZtRender();
}
const DABAN_ARCHIVE_API = {kplzt: '/daban-pool', kplbid: '/daban-bidding',
                           kplzb: '/daban-zhaban', kpldt: '/daban-dt'};
async function kplDabanArchiveHistory(view, date0, opts){
  const fallback = !!(opts && opts.fallback);
  const conf = DABAN_PAGES[view];
  for (let back = 0; back < 7; back++){
    const d = kplShiftDate(date0, back);
    let r;
    try {
      const resp = await fetch(KPL_API + DABAN_ARCHIVE_API[view] + '?date=' + d);
      r = await resp.json().catch(() => ({ok: false, reason: 'HTTP ' + resp.status}));
    } catch (e){ r = {ok: false, reason: String(e.message || e)}; }
    // no_archive 继续回退；其它降级停止回退如实透出
    if (r.ok || (r.reason && r.reason !== 'no_archive')){
      if (r.ok && back && !fallback){
        KPL.dabanDate[view] = d;
        if (dabanOn(view) && $(conf.p + 'Date')) $(conf.p + 'Date').value = d;
        kplRenderMarketKpi();
      }
      if (r.ok) r.fromArchive = true;
      KPL.daban[conf.pid] = r.ok ? r : {ok: false, degraded: true, reason: r.reason, fromArchive: true};
      if (fallback){
        KPL.dabanFallback[view] = r.ok
          ? {date: String(r.date || d), at: Date.now(), reason: (opts && opts.reason) || ''}
          : {date: '', at: Date.now(), reason: (opts && opts.reason) || '', miss: true};
      }
      if (r.ok && view === 'kplbid') kplDabanEnsureBasis(r, view);
      if (dabanOn(view)) kplDabanRender(view);
      if (fallback){
        kplDabanBanner(view, r.ok
          ? '实时无 2103 快照（' + ((opts && opts.reason) || 'no_live_snapshot') + '）· 已回退最近存档 ' + (r.date || d)
          : '实时无 2103 快照（' + ((opts && opts.reason) || 'no_live_snapshot') + '）· 本地存档读取失败：' + (r.reason || ''));
      } else {
        kplDabanBanner(view, r.ok ? (back ? '选择日无存档，回退生效日 ' + d : '') : (r.reason || '读取失败'));
      }
      return;
    }
  }
  KPL.daban[conf.pid] = {ok: false, degraded: true, reason: 'no_archive_7d'};
  if (fallback) KPL.dabanFallback[view] = {date: '', at: Date.now(), reason: (opts && opts.reason) || '', miss: true};
  if (dabanOn(view)) kplDabanRender(view);
  const since = {kplzt: '2026-11-07', kplbid: '2026-11-08', kplzb: '2026-11-08', kpldt: '2026-11-08'}[view] || '2026-11-07';
  kplDabanBanner(view, '近 7 天无' + conf.title + '存档（本地按日存档自 ' + since + ' 起，需当日盘中运行 :8000+:8002 积累）');
}
function ztReasonFull(r){
  const reason = String(r.zt_reason || '').trim();
  const plate0 = String(r.plate || '').trim().split(/\n|、/)[0] || '';
  if (!reason && !plate0) return '--';
  return reason && plate0 && reason !== plate0 ? reason + '+' + plate0 : (reason || plate0);
}
function kplZtEnsureReasons(){
  const st = KPL.ztReasons;
  if (st.loading) return;
  if (Date.now() - st.at < 30000) return;
  st.loading = true;
  fetch(KPL_API + '/zt-reasons')
    .then(r => r.json().catch(() => ({ok: false, reason: 'HTTP ' + r.status})))
    .then(j => {
      if (j.ok){
        st.byId = new Map();
        for (const [sid, d] of Object.entries(j.reasons || {})) st.byId.set(String(sid), d);
        st.note = '';
      } else {
        st.note = (j.reason || '读取失败') + (j.note ? '：' + j.note : '');
      }
      st.at = Date.now(); st.loading = false;
      if (dabanOn('kplzt')) kplDabanRender('kplzt');
    })
    .catch(e => {
      st.note = String(e.message || e); st.at = Date.now(); st.loading = false;
      if (dabanOn('kplzt')) kplDabanRender('kplzt');
    });
}
function kplZtArchDate(){
  if (KPL.dabanMode.kplzt === 'history') return KPL.dabanDate.kplzt || KPL.today;
  const snap = KPL.daban[(DABAN_PAGES.kplzt || {}).pid];
  return (snap && snap.date) || KPL.today;
}
function ztReasonTip(r){
  let tip = '涨停原因：' + ztReasonFull(r);
  const sid = String(r.stock_id || '');
  if (KPL.dabanMode.kplzt !== 'history'){
    const d = KPL.ztReasons.byId && KPL.ztReasons.byId.get(sid);
    if (d){
      tip += '\n—— 涨停原因详情（实时推送';
      if (d.ts) tip += ' ' + new Date(d.ts).toLocaleTimeString('zh-CN', {hour12: false});
      tip += '）';
      const ztShort = String(r.zt_reason || '').trim();
      if (d.zt && (!ztShort || d.zt !== ztShort)) tip += '\n' + d.zt;
      if (d.zt_group) tip += '\n梯队：' + d.zt_group;
      if (d.theme) tip += '\n题材：' + d.theme;
      if (d.child_theme) tip += '\n子题材：' + d.child_theme;
      if (d.label) tip += '\n标签：' + d.label;
      if (d.rank) tip += '\n排名：' + d.rank + (d.rank_total ? '/' + d.rank_total : '');
      if (d.plate && d.plate !== String(r.plate || '')) tip += '\n关联板块：' + d.plate;
      if (d.rank_top && d.rank_top.length) tip += '\nTop：' + d.rank_top.join('、');
      return tip;
    }
  }
  const date = kplZtArchDate();
  const arch = KPL.ztReasonsArch.byKey[date + '|' + sid];
  if (arch){
    if (arch.items && arch.items.length){
      for (const it of arch.items){
        if (it.reason && it.reason !== String(r.zt_reason || '').trim()) tip += '\n' + it.reason;
        if (it.boom_zs) tip += '\n媒体催化：' + it.boom_zs;
      }
    }
    return tip;
  }
  if (sid) kplZtArchQueue(sid, date, false);
  return tip;
}
// 懒取泵：前端≥1.5s 间隔逐发；悬停行插队；失败占位防重发
const ZT_ARCH_BG_MAX = 40;
function kplZtArchQueue(sid, date, front){
  const st = KPL.ztReasonsArch;
  const key = date + '|' + sid;
  if (!sid || st.byKey[key] !== undefined) return;
  const at = st.queue.findIndex(q => q.key === key);
  if (at >= 0){
    if (front && at > 0) st.queue.unshift(st.queue.splice(at, 1)[0]);
    return;
  }
  if (!front && st.bgCount >= ZT_ARCH_BG_MAX) return;
  if (!front) st.bgCount += 1;
  const job = {key, sid, date};
  if (front) st.queue.unshift(job); else st.queue.push(job);
  kplZtArchPump();
}
function kplZtArchHover(el){
  const sid = el && el.dataset ? String(el.dataset.sid || '') : '';
  if (sid) kplZtArchQueue(sid, kplZtArchDate(), true);
}
function kplZtArchPump(){
  const st = KPL.ztReasonsArch;
  if (st.pumping) return;
  const job = st.queue.shift();
  if (!job) return;
  if (job.date !== kplZtArchDate()){
    st.queue = []; st.bgCount = 0;
    setTimeout(kplZtArchPump, 0);
    return;
  }
  st.pumping = true;
  fetch(KPL_API + '/zt-reasons/detail?date=' + job.date + '&stock_id=' + job.sid)
    .then(r => r.json().catch(() => ({ok: false, reason: 'HTTP ' + r.status})))
    .then(j => {
      st.byKey[job.key] = j.ok
        ? {items: j.items || [], matched_date: j.matched_date || ''}
        : {items: [], matched_date: '', err: (j.reason || '读取失败')};
      st.note = j.ok ? '' : (j.reason || '读取失败');
    })
    .catch(e => {
      st.byKey[job.key] = {items: [], matched_date: '', err: String(e.message || e)};
    })
    .finally(() => {
      st.pumping = false;
      if (dabanOn('kplzt')) kplDabanRender('kplzt');
      setTimeout(kplZtArchPump, 1500);
    });
}
function kplZtRender(){
  const conf = DABAN_PAGES.kplzt;
  if (!dabanOn('kplzt')) return;
  kplZtEnsureRanking('kplzt');
  if (KPL.dabanMode.kplzt !== 'history') kplZtEnsureReasons();
  const snap = KPL.daban[conf.pid];
  const all = kplDabanRows('kplzt', true);
  const leaders = kplZtLeaderMap(all);
  const q = ($(conf.p + 'PlateSearch').value || '').trim().toLowerCase();
  const sort = KPL.ztAggSort;
  const agg = kplZtAgg(all);
  agg.sort((a, b) => {
    if (sort.key === 'name') return String(a.name).localeCompare(String(b.name), 'zh') * (sort.dir || -1);
    const va = a[sort.key] == null ? -Infinity : a[sort.key];
    const vb = b[sort.key] == null ? -Infinity : b[sort.key];
    return ((va - vb) * (sort.dir || -1)) || String(a.name).localeCompare(String(b.name), 'zh');
  });
  let sel = KPL.dabanPlate.kplzt || '';
  if (sel && agg.length && !agg.some(a => a.name === sel)){
    KPL.dabanPlate.kplzt = sel = '';
  }
  const zth = (label, key) => {
    const mark = (sort.key === key) ? (sort.dir > 0 ? ' ▲' : ' ▼') : '';
    return `<th${key ? ` style="cursor:pointer" onclick="kplZtSetAggSort('${key}')"` : ''}>${label}${mark}</th>`;
  };
  let ph = '<thead><tr>' + zth('#') + zth('名称', 'name') + zth('涨停', 'n')
    + zth('强度', 'strength') + zth('主力净额', 'main_net') + zth('量比', 'volume_ratio') + '</tr></thead><tbody>';
  const allMn = kplDabanAllSums('kplzt', ['main_net']);
  if (!q){
    ph += `<tr${sel ? '' : ' class="on"'} onclick="kplZtSelect('')">`
      + `<td class="kpl-uni">--</td><td>全部</td>`
      + `<td class="kpl-uni" title="按个股去重合计">${all.length}</td>`
      + `<td class="kpl-uni" title="强度为板块排行比值，选中原因后显示">--</td>`
      + `<td class="kpl-uni ${allMn.sums.main_net > 0 ? 'kpl-up' : allMn.sums.main_net < 0 ? 'kpl-down' : ''}" title="主力净额：成员合计${allMn.sumN.main_net ? '' : '（无数据显 --）'}">${allMn.sumN.main_net ? kfmtAmt(allMn.sums.main_net) : '--'}</td>`
      + `<td class="kpl-uni" title="量比为板块排行比值，选中原因后显示">--</td></tr>`;
  }
  let pn = 0;
  for (const a of agg){
    if (q && !a.name.toLowerCase().includes(q)) continue;
    pn++;
    const on = sel === a.name ? ' class="on"' : '';
    const mnCls = a.main_net > 0 ? 'kpl-up' : a.main_net < 0 ? 'kpl-down' : '';
    ph += `<tr${on} onclick="kplZtSelect('${js(a.name)}')">`
      + `<td class="kpl-uni">${pn}</td>`
      + `<td>${esc(a.name)}</td>`
      + `<td class="kpl-uni" title="涨停家数：组内成员数（历史日期含曾涨停后炸板，见右表标注）">${a.n}</td>`
      + `<td class="kpl-uni" title="强度：板块排行比值${a.rankMiss ? '（当日排行缺该板块）' : ''}">${a.strength == null ? '--' : kfmtNum(a.strength, 0)}</td>`
      + `<td class="kpl-uni ${mnCls}" title="主力净额：组内成员合计${a.mnN ? '' : '（无数据显 --）'}">${a.mnN ? kfmtAmt(a.main_net) : '--'}</td>`
      + `<td class="kpl-uni" title="量比：板块排行比值${a.rankMiss ? '（当日排行缺该板块）' : ''}">${a.volume_ratio == null ? '--' : kfmtNum(a.volume_ratio)}</td></tr>`;
  }
  $(conf.p + 'PlateTable').innerHTML = (pn || (!q && all.length))
    ? ph + '</tbody>' : '<tbody><tr><td class="empty">' + (q ? '无匹配原因（过滤词无命中，评审 P2-3）' : '暂无原因（等待 2103 推送）') + '</td></tr></tbody>';
  $(conf.p + 'StockTitle').textContent = sel ? sel + ' · 涨停个股'
    : '全部 · 涨停个股（点左侧原因筛选）';
  const rows = kplDabanRows('kplzt');
  let html = '<thead><tr><th>代码</th><th>名称</th>'
    + kthDaban('涨停原因', 'kplzt', 'zt_reason')
    + '<th>领涨</th>'
    + kthDaban('换手%', 'kplzt', 'real_turnover')
    + kthDaban('连板', 'kplzt', 'state')
    + kthDaban('主力净额', 'kplzt', 'main_net')
    + kthDaban('成交额', 'kplzt', 'amount')
    + '<th>概念</th>'
    + kthDaban('最后涨停时间', 'kplzt', 'last_zt_time')
    + kthDaban('最大封单', 'kplzt', 'max_zt_tur')
    + kthDaban('封单额', 'kplzt', 'zt_tur')
    + '</tr></thead><tbody>';
  for (const r of rows){
    const badges = [kplRegBadges(r.stock_id, kplDabanRegDate('kplzt')),
                    r.warn_tag ? `<span class="badge" style="background:#fee2e2;color:#b91c1c" title="风险警示">${esc(r.warn_tag)}</span>` : '',
                    r.stock_tag ? `<span class="badge b-purple" title="App 个股标签">${esc(r.stock_tag)}</span>` : '',
                    r.financing_tag == 1 ? '<span class="badge" style="background:#dbeafe;color:#1d4ed8" title="融资标的">融</span>' : '']
      .filter(Boolean).join(' ');
    const order = leaders[ztKey(r)] || [];
    const leadIdx = order.indexOf(r.stock_id);
    const lead = leadIdx >= 0 ? kplZtLong(leadIdx + 1) : '';
    html += `<tr><td class="kpl-uni">${esc(r.stock_id || '--')}</td>`
      + `<td>${esc(r.name || '--')}${badges ? '<div style="margin-top:2px">' + badges + '</div>' : ''}</td>`
      + `<td class="kpl-sub" title="${esc(ztReasonTip(r))}" data-sid="${esc(String(r.stock_id || ''))}" onmouseenter="kplZtArchHover(this)">${esc(ztReasonFull(r))}</td>`
      + `<td><span class="badge b-purple" title="组内领涨序：连板高度→封板时间→主力净额">${lead || '--'}</span></td>`
      + `<td class="kpl-uni">${kfmtNum(knumUnit(r.real_turnover), 1)}</td>`
      + `<td>${esc(r.state || '--')}${r.pool_state === 'broken' ? ' <span class="badge" style="background:#fee2e2;color:#b91c1c" title="盘中曾涨停后炸板未回封；数值为最后封板时点">炸板</span>' : ''}</td>`
      + `<td class="kpl-uni ${kcls(knumUnit(r.main_net))}">${kfmtAmt(knumUnit(r.main_net))}</td>`
      + `<td class="kpl-uni">${kfmtAmt(knumUnit(r.amount))}</td>`
      + `<td class="kpl-sub">${esc(String(r.plate || '').trim().replace(/\n|、/g, ' · ').slice(0, 24) || '--')}</td>`
      + `<td class="kpl-uni" title="${r.last_zt_time != null ? '原始时间 ' + esc(String(r.last_zt_time)) : ''}">${kfmtHm(r.last_zt_time)}</td>`
      + `<td class="kpl-uni">${kfmtAmt(knumUnit(r.max_zt_tur))}</td>`
      + `<td class="kpl-uni">${kfmtAmt(knumUnit(r.zt_tur))}</td></tr>`;
  }
  $(conf.p + 'StockTable').innerHTML = rows.length ? html + '</tbody>'
    : '<tbody><tr><td class="empty">'
      + (snap ? (snap.ok
            ? '该原因暂无成分（快照为空或已切换，稍后自动刷新）'
            : (snap.reason === 'no_archive' || snap.reason === 'no_archive_7d'
                ? '该日无本地涨停池存档（存档自 2026-11-07 起，需当日盘中运行 :8000+:8002 积累；已逐日回退仍无档）'
                : '快照不可用：' + (snap.reason || '')))
           : '等待 2103 快照到流（进入页签即拉取，每 4s 轮询兑底）') + '</td></tr></tbody>';
  const brokenN = rows.filter(r => r.pool_state === 'broken').length;
  const maxN = snap && snap.max_size != null ? snap.max_size : '--';
  const ts = snap && snap.ts ? new Date(snap.ts * 1000).toLocaleTimeString('zh-CN', {hour12: false}) : '--';
  const gap = (snap && snap.pages_missing && snap.pages_missing.length)
    ? ` · 页缺口 ${snap.pages_missing.join(',')}` : '';
  const mode = kplDabanModeLabel('kplzt');
  const rankAge = KPL.ztRank.byId
    ? '板块排行快照（PlateID 匹配） ' + new Date(KPL.ztRank.at).toLocaleTimeString('zh-CN', {hour12: false})
    : '板块排行快照未到（强度/量比暂 --）';
  $(conf.p + 'Stats').textContent =
    `涨停行情（${mode}）· 快照 ${ts} · 分组 ${pn} · 本页 ${rows.length} 只`
    + (brokenN ? ` · 封住 ${rows.length - brokenN} · 炸板 ${brokenN}` : '')
    + ` · ${maxN}`
    + (snap && snap.pages ? ` · 已收 ${snap.pages}/${snap.pages_expected} 页` : '') + gap
    + (snap && snap.date ? ` · ${snap.date}` : '')
    + ` · 强度/量比来源：${rankAge}`
    + (KPL.ztRank.note ? ` · 排行读取失败：${KPL.ztRank.note}` : '');
}

// pool_state：sealed=收盘仍封/broken=曾打开未回封
const DABAN_POOL_PAGE_CONF = {
  kplzb: {
    countLabel: '炸板',
    countTitle: '炸板家数：组内成员数（历史日期含曾炸板后回封，回封态见涨停池页）',
    rightTitle: '炸板个股',
    cols: [
      {key: 'price', label: '现价', fmt: 'num'},
      {key: 'pct', label: '涨幅', fmt: 'pct'},
      {key: 'real_turnover', label: '换手%', fmt: 'num1'},
      {key: 'state', label: '连板', fmt: 'state'},
      {key: 'main_net', label: '主力净额', fmt: 'amt'},
      {key: 'amount', label: '成交额', fmt: 'amt'},
      {key: 'plate', label: '概念', fmt: 'plate'},
      {key: 'zt_time', label: '涨停时间', fmt: 'hm'},
      {key: 'open_time', label: '开板时间', fmt: 'hm'},
    ],
  },
  kpldt: {
    countLabel: '跌停',
    countTitle: '跌停家数：组内成员数（历史日期含曾跌停后打开，状态列标「打开」）',
    rightTitle: '跌停个股',
    cols: [
      {key: 'real_turnover', label: '换手%', fmt: 'num1'},
      {key: 'main_net', label: '主力净额', fmt: 'amt'},
      {key: 'amount', label: '成交额', fmt: 'amt'},
      {key: 'plate', label: '概念', fmt: 'plate'},
      {key: 'zt_time', label: '跌停时间', fmt: 'hm'},
      {key: 'zt_tur', label: '封单额', fmt: 'amt'},
      {key: 'pool_state', label: '状态', fmt: 'poolstate', nosort: true},
    ],
  },
};
function kplPoolSetAggSort(view, key){
  const s = KPL.poolAggSort[view] || (KPL.poolAggSort[view] = {key: 'n', dir: -1});
  if (s.key === key) s.dir = -s.dir;
  else { s.key = key; s.dir = -1; }
  kplPoolRender(view);
}
function kplPoolSelect(view, name){
  const cur = KPL.dabanPlate[view] || '';
  KPL.dabanPlate[view] = (name && cur !== name) ? name : '';
  kplPoolRender(view);
}
function kplPoolCell(r, c){
  const v = r[c.key];
  if (c.fmt === 'plate'){
    return `<td class="kpl-sub">${esc(String(r.plate || '').trim().replace(/\n|、/g, ' · ').slice(0, 24) || '--')}</td>`;
  }
  if (c.fmt === 'poolstate'){
    if (r.pool_state === 'broken')
      return '<td><span class="badge" style="background:#fef3c7;color:#b45309" title="盘中曾跌停后打开未回封；数值为最后封住时点">打开</span></td>';
    if (r.pool_state === 'sealed')
      return '<td><span class="badge b-red" title="历史日期收盘仍封住跌停">封住</span></td>';
    return '<td>--</td>';
  }
  if (c.fmt === 'state'){
    return `<td>${esc(r.state || '--')}</td>`;
  }
  if (c.fmt === 'hm'){
    return `<td class="kpl-uni" title="${v != null && v !== '' ? '原始时间 ' + esc(String(v)) : ''}">${kfmtHm(v)}</td>`;
  }
  if (c.fmt === 'num1'){
    return `<td class="kpl-uni">${kfmtNum(knumUnit(v), 1)}</td>`;
  }
  if (c.fmt === 'num'){
    return `<td class="kpl-uni">${kfmtNum(knumUnit(v))}</td>`;
  }
  if (c.fmt === 'pct'){
    const n = knumUnit(v);
    return `<td class="kpl-uni ${kcls(n)}">${Number.isFinite(n) ? kfmtNum(n) + '%' : '--'}</td>`;
  }
  return `<td class="kpl-uni ${c.key === 'main_net' ? kcls(knumUnit(v)) : ''}">${kfmtAmt(knumUnit(v))}</td>`;
}
function kplPoolRender(view){
  const conf = DABAN_PAGES[view], pc = DABAN_POOL_PAGE_CONF[view];
  if (!dabanOn(view)) return;
  const snap = KPL.daban[conf.pid];
  const cols = KPL.dabanMode[view] === 'history' ? pc.cols : pc.cols.filter(c => c.fmt !== 'poolstate');
  const q = ($(conf.p + 'PlateSearch').value || '').trim().toLowerCase();
  const sort = KPL.poolAggSort[view] || (KPL.poolAggSort[view] = {key: 'n', dir: -1});
  const agg = kplDabanPlateAgg(view);
  agg.sort((a, b) => {
    if (sort.key === 'name') return String(a.name).localeCompare(String(b.name), 'zh') * (sort.dir || -1);
    const va = sort.key === 'n' ? a.n : (a.sums[sort.key] || 0);
    const vb = sort.key === 'n' ? b.n : (b.sums[sort.key] || 0);
    return ((va - vb) * (sort.dir || -1)) || String(a.name).localeCompare(String(b.name), 'zh');
  });
  let sel = KPL.dabanPlate[view] || '';
  if (sel && agg.length && !agg.some(a => a.name === sel)){
    KPL.dabanPlate[view] = sel = '';
  }
  const allAgg = kplDabanAllSums(view, conf.sumCols || []);
  const ph2 = (label, key, nosort) => {
    const mark = (key && sort.key === key) ? (sort.dir > 0 ? ' ▲' : ' ▼') : '';
    return `<th${key && !nosort ? ` style="cursor:pointer" onclick="kplPoolSetAggSort('${view}','${key}')"` : ''}>${label}${mark}</th>`;
  };
  let ph = '<thead><tr>' + ph2('#') + ph2('板块', 'name') + ph2(pc.countLabel, 'n')
    + (conf.sumCols || []).map((c, i) => {
        const label = (conf.sumLabels && conf.sumLabels[c]) || c;
        return ph2(label + (i ? '' : '合计'), c);
      }).join('') + '</tr></thead><tbody>';
  if (!q){
    ph += `<tr${sel ? '' : ' class="on"'} onclick="kplPoolSelect('${view}','')">`
      + `<td class="kpl-uni">--</td><td>全部</td>`
      + `<td class="kpl-uni" title="按个股去重合计">${allAgg.n}</td>`
      + (conf.sumCols || []).map(c => {
          const sum = allAgg.sums[c];
          const cls = c === 'main_net' ? (sum > 0 ? 'kpl-up' : sum < 0 ? 'kpl-down' : '') : '';
          return `<td class="kpl-uni ${cls}">${allAgg.sumN[c] ? kfmtAmt(sum) : '--'}</td>`;
        }).join('') + '</tr>';
  }
  let pn = 0;
  for (const a of agg){
    if (q && !a.name.toLowerCase().includes(q)) continue;
    pn++;
    const on = sel === a.name ? ' class="on"' : '';
    ph += `<tr${on} onclick="kplPoolSelect('${view}','${js(a.name)}')">`
      + `<td class="kpl-uni">${pn}</td>`
      + `<td>${esc(a.name)}</td>`
      + `<td class="kpl-uni" title="${pc.countTitle}">${a.n}</td>`
      + (conf.sumCols || []).map(c => {
          const sum = a.sums[c] || 0;
          const cls = c === 'main_net' ? (sum > 0 ? 'kpl-up' : sum < 0 ? 'kpl-down' : '') : '';
          return `<td class="kpl-uni ${cls}">${a.sumN[c] ? kfmtAmt(sum) : '--'}</td>`;
        }).join('') + '</tr>';
  }
  $(conf.p + 'PlateTable').innerHTML = (pn || (!q && allAgg.n))
    ? ph + '</tbody>' : '<tbody><tr><td class="empty">' + (q ? '无匹配板块（过滤词无命中）' : '暂无板块（等待 2103 推送）') + '</td></tr></tbody>';
  $(conf.p + 'StockTitle').textContent = sel ? sel + ' · ' + pc.rightTitle
    : '全部 · ' + pc.rightTitle + '（点左侧板块筛选）';
  const rows = kplDabanRows(view);
  let html = '<thead><tr><th>代码</th><th>名称</th>'
    + cols.map(c => kthDaban(c.label, view, c.nosort ? null : c.key)).join('') + '</tr></thead><tbody>';
  for (const r of rows){
    const badges = [kplRegBadges(r.stock_id, kplDabanRegDate(view)),
                    r.warn_tag ? `<span class="badge" style="background:#fee2e2;color:#b91c1c" title="风险警示">${esc(r.warn_tag)}</span>` : '',
                    r.stock_tag ? `<span class="badge b-purple" title="App 个股标签">${esc(r.stock_tag)}</span>` : '',
                    r.financing_tag == 1 ? '<span class="badge" style="background:#dbeafe;color:#1d4ed8" title="融资标的">融</span>' : '']
      .filter(Boolean).join(' ');
    html += `<tr><td class="kpl-uni">${esc(r.stock_id || '--')}</td>`
      + `<td>${esc(r.name || '--')}${badges ? '<div style="margin-top:2px">' + badges + '</div>' : ''}</td>`
      + cols.map(c => kplPoolCell(r, c)).join('') + '</tr>';
  }
  $(conf.p + 'StockTable').innerHTML = rows.length ? html + '</tbody>'
    : '<tbody><tr><td class="empty">'
      + (snap ? (snap.ok
            ? (snap.empty
                ? '该日' + conf.title + '采集成功且池为空（0 家；不属降级，已按存档日期展示）'
                : '该板块暂无成分（快照为空或已切换，稍后自动刷新）')
            : (snap.reason === 'no_archive' || snap.reason === 'no_archive_7d'
                ? '该日无本地' + conf.title + '存档（存档自 2026-11-08 起，需当日盘中运行 :8000+:8002 积累；已逐日回退仍无档）'
                : '快照不可用：' + (snap.reason || '')))
           : '等待 2103 快照到流（进入页签即拉取，每 4s 轮询兑底）') + '</td></tr></tbody>';
  const brokenN = cols.some(c => c.fmt === 'poolstate')
    ? rows.filter(r => r.pool_state === 'broken').length : 0;
  const maxN = snap && snap.max_size != null ? snap.max_size : '--';
  const ts = snap && snap.ts ? new Date(snap.ts * 1000).toLocaleTimeString('zh-CN', {hour12: false}) : '--';
  const gap = (snap && snap.pages_missing && snap.pages_missing.length)
    ? ` · 页缺口 ${snap.pages_missing.join(',')}` : '';
  const mode = kplDabanModeLabel(view);
  $(conf.p + 'Stats').textContent =
    `${conf.title}（${mode}）· 快照 ${ts} · 分组 ${pn} · 本页 ${rows.length} 只`
    + (snap && snap.empty ? ' · 当日池为空（0 家）' : '')
    + (brokenN ? ` · 封住 ${rows.length - brokenN} · 打开 ${brokenN}` : '')
    + ` · 上游 maxSize ${maxN}`
    + (snap && snap.pages ? ` · 已收 ${snap.pages}/${snap.pages_expected} 页` : '') + gap
    + (snap && snap.date ? ` · ${snap.date}` : '');
}

