
// 数据 GET /fengkou（KPL App 最强风口 H5 同源）
// 左板块=个股行精选板块聚合（前 2 个；热角标=hot_boards∩boards）
// 行语义：强度[2]/涨跌幅[4]%/主力净[5]/主力买[8]/主力卖[9]
// trend_state[3]→↑/↓小标；name_red[7]→红名（语义未确认仅样式）
// peak_time[11]→强度峰值时点角标 hh:mm
const FK = {doc: null, loading: false, error: null, seq: 0, pollTimer: null,
            sel: '', userDate: false,
            boardSort: {key: 'strengthSum', dir: -1}, stockSort: {key: 'strengthN', dir: -1}};
function fkNum(v){ const n = typeof v === 'number' ? v : parseFloat(v); return Number.isFinite(n) ? n : null; }
function fkPct(v){ const n = fkNum(v); return n == null ? '--' : kfmtNum(n) + '%'; }
function fkItems(){ return (FK.doc && FK.doc.items) || []; }
function fkEnter(){
  fkLoad();
  if (!FK.pollTimer) FK.pollTimer = setInterval(() => {
    if (STATE.view !== 'kplfk'){ clearInterval(FK.pollTimer); FK.pollTimer = null; return; }
    if (FK.userDate) return;
    if (!FK.loading) fkLoad();
  }, 60000);
  kplFitHeight('#tab-kplfk .kpl-layout');
}
function fkLeave(){ if (FK.pollTimer){ clearInterval(FK.pollTimer); FK.pollTimer = null; } }
function fkDateChange(){ FK.sel = ''; FK.userDate = !!($('fkDate').value || '').trim(); fkLoad(); kplRenderMarketKpi(); }
function fkBackToLatest(){ $('fkDate').value = ''; FK.sel = ''; FK.userDate = false; fkLoad(); kplRenderMarketKpi(); }
function fkBoardModel(){
  const boards = [], byName = {};
  for (const it of fkItems()){
    const bs = it.boards || [];
    for (const bn of bs){   // 每股可属多板块各计一次
      let b = byName[bn];
      if (!b){ b = {name: bn, members: []}; byName[bn] = b; boards.push(b); }
      b.members.push(it);
    }
  }
  return boards;
}
function fkBoardSortBy(key){ lbSortToggle(FK.boardSort, key); fkRender(); }
function fkStockSortBy(key){ lbSortToggle(FK.stockSort, key); fkRender(); }
function fkSelect(name){ FK.sel = (name && FK.sel !== name) ? name : ''; fkRender(); }
async function fkLoad(){
  if (FK.loading) return;
  FK.loading = true;
  const seq = ++FK.seq;
  const date = FK.userDate ? (($('fkDate').value || '').trim()) : '';
  const qs = date ? '?date=' + encodeURIComponent(date) : '';
  let r = null;
  try { r = await jget('/api/kpl/fengkou' + qs); }
  catch (e) { r = {ok: false, degraded: true, reason: '读口失败：' + (e && e.message ? e.message : e)}; }
  if (seq !== FK.seq) return;
  FK.loading = false;
  FK.doc = r || null;
  FK.error = (r && (r.ok === false || r.degraded)) ? (r.error || r.reason || '数据暂不可用') : null;
  // 服务日只进 tooltip：写回日期输入框会把「回最新」态钉成历史日，轮询随后按历史日取数
  $('fkDate').title = (!date && r && r.ok && r.day) ? '实际数据交易日：' + r.day : '';
  if (FK.sel && !fkBoardModel().some(b => b.name === FK.sel)) FK.sel = '';
  fkRender();
}
function fkRender(){
  if (STATE.view !== 'kplfk') return;
  const items = fkItems();
  const q = String(($('fkPlateSearch') || {}).value || '').trim().toLowerCase();
  const sq = String(($('fkStockSearch') || {}).value || '').trim().toLowerCase();
  const sel = FK.sel;
  let ph = '<thead><tr><th>#</th>'
    + lbThSort('板块', 'name', FK.boardSort, 'fkBoardSortBy')
    + lbThSort('家数', 'n', FK.boardSort, 'fkBoardSortBy')
    + lbThSort('强度合计', 'strengthSum', FK.boardSort, 'fkBoardSortBy')
    + lbThSort('涨幅均值', 'pct', FK.boardSort, 'fkBoardSortBy')
    + lbThSort('主力净额合计', 'net', FK.boardSort, 'fkBoardSortBy')
    + '</tr></thead><tbody>';
  const sumAgg = (members) => {
    const strs = members.map(m => fkNum(m.strength)).filter(v => v != null);
    const pcts = members.map(m => fkNum(m.change_pct)).filter(v => v != null);
    const nets = members.map(m => fkNum(m.main_net)).filter(v => v != null);
    return {
      strengthSum: strs.length ? strs.reduce((a, b) => a + b, 0) : null,
      pct: pcts.length ? pcts.reduce((a, b) => a + b, 0) / pcts.length : null,
      net: nets.length ? nets.reduce((a, b) => a + b, 0) : null,
    };
  };
  const aggRow = (name, members, idx, extra) => {
    const a = sumAgg(members);
    const label = name === '' ? esc('全部') : esc(name)
      + (extra && extra.hot ? ' <span class="badge" style="background:#dc2626;color:#fff;padding:0 4px;font-size:10px">热</span>' : '');
    return `<tr${sel === name ? ' class="on"' : ''} onclick="fkSelect('${js(name)}')">`
      + `<td class="kpl-uni">${idx}</td><td>${label}</td>`
      + `<td class="kpl-uni" title="家数=该精选板块下上榜个股数（一股多板块各计一次；全部行=按个股去重）">${members.length}</td>`
      + `<td class="kpl-uni">${a.strengthSum != null ? kfmtNum(a.strengthSum) : '--'}</td>`
      + `<td class="kpl-uni ${kcls(a.pct)}">${fkPct(a.pct)}</td>`
      + `<td class="kpl-uni">${a.net != null ? kfmtAmt(a.net) : '--'}</td></tr>`;
  };
  let pn = 0;
  if (!q) pn++, ph += aggRow('', items, '--');
  let bsort = fkBoardModel();
  bsort.sort((a, b) => {
    const k = FK.boardSort.key, d = FK.boardSort.dir;
    const va = k === 'name' ? a.name : k === 'n' ? a.members.length
      : k === 'pct' ? (sumAgg(a.members).pct ?? -Infinity)
      : k === 'net' ? (sumAgg(a.members).net ?? -Infinity)
      : (sumAgg(a.members).strengthSum ?? -Infinity);
    const vb = k === 'name' ? b.name : k === 'n' ? b.members.length
      : k === 'pct' ? (sumAgg(b.members).pct ?? -Infinity)
      : k === 'net' ? (sumAgg(b.members).net ?? -Infinity)
      : (sumAgg(b.members).strengthSum ?? -Infinity);
    return k === 'name' ? d * String(va).localeCompare(String(vb), 'zh') : d * ((va > vb ? 1 : va < vb ? -1 : 0) || a.name.localeCompare(b.name, 'zh'));
  });
  for (const b of bsort){
    if (q && !b.name.toLowerCase().includes(q)) continue;
    pn++;
    const hot = (fkItems().some(it => (it.hot_boards || []).includes(b.name)));
    ph += aggRow(b.name, b.members, pn, {hot});
  }
  $('fkPlateTable').innerHTML = pn ? ph + '</tbody>'
    : '<tbody><tr><td class="empty">' + (q ? '无匹配板块（过滤词无命中）'
      : (items.length ? '无板块分组（个股未带精选板块）' : '暂无数据（等待读口返回）')) + '</td></tr></tbody>';
  let rightRows = items;
  if (sel){ const b = bsort.find(x => x.name === sel); rightRows = b ? b.members : []; }
  if (sq) rightRows = rightRows.filter(r =>
    kplStockHit(r.name, r.stock_id, sq)
    || String((r.boards || []).join('·') || '').toLowerCase().includes(sq));
  $('fkStockTitle').textContent = sel ? sel + ' · 上榜个股' : '全部 · 上榜个股（点左侧板块筛选）';
  const decorated = rightRows.map(r => ({...r,
    strengthN: fkNum(r.strength), pctN: fkNum(r.change_pct),
    netN: fkNum(r.main_net), buyN: fkNum(r.main_buy), sellN: fkNum(r.main_sell)}));
  const skey = FK.stockSort.key, sdir = FK.stockSort.dir;
  decorated.sort((a, b) => {
    const va = skey === 'name' ? (a.name || '') : skey === 'code' ? String(a.stock_id || '')
      : skey === 'peak' ? String(a.peak_time || '')
      : skey === 'bk' ? String((a.boards || []).join('·') || '') : (a[skey] ?? -Infinity);
    const vb = skey === 'name' ? (b.name || '') : skey === 'code' ? String(b.stock_id || '')
      : skey === 'peak' ? String(b.peak_time || '')
      : skey === 'bk' ? String((b.boards || []).join('·') || '') : (b[skey] ?? -Infinity);
    const cmp = (typeof va === 'string' || typeof vb === 'string') ? String(va).localeCompare(String(vb), 'zh') : (va > vb ? 1 : va < vb ? -1 : 0);
    return sdir * (cmp || String(a.stock_id).localeCompare(String(b.stock_id)));
  });
  let html = '<thead><tr><th>#</th>'
    + lbThSort('股票名称', 'name', FK.stockSort, 'fkStockSortBy')
    + lbThSort('强度', 'strengthN', FK.stockSort, 'fkStockSortBy')
    + lbThSort('涨跌幅', 'pctN', FK.stockSort, 'fkStockSortBy')
    + lbThSort('精选板块', 'bk', FK.stockSort, 'fkStockSortBy')
    + lbThSort('主力净额', 'netN', FK.stockSort, 'fkStockSortBy')
    + lbThSort('主力买', 'buyN', FK.stockSort, 'fkStockSortBy')
    + lbThSort('主力卖', 'sellN', FK.stockSort, 'fkStockSortBy')
    + lbThSort('峰值时点', 'peak', FK.stockSort, 'fkStockSortBy')
    + '</tr></thead><tbody>';
  decorated.forEach((r, i) => {
    const t = parseInt(r.trend_state, 10);
    const arrow = t > 0 ? ' <span style="color:#dc2626">↑</span>' : t < 0 ? ' <span style="color:#16a34a">↓</span>' : '';
    const nameHtml = '<span' + (r.name_red ? ' style="color:#dc2626" title="App 红名标记（疑涨停，仅样式参考）"' : '')
      + '>' + esc(r.name || '--') + '</span>' + arrow;
    const codeHtml = '<div class="kpl-sub">' + esc(String(r.stock_id || '--'))
      + (r.peak_time ? ' <span class="badge" style="background:#fef3c7;color:#92400e;padding:0 4px;font-size:10px">' + esc(String(r.peak_time)) + '</span>' : '') + '</div>';
    const boardsHtml = (r.boards || []).length
      ? (r.boards || []).slice(0, 2).map(bn =>
          '<div>' + esc(bn)
          + ((r.hot_boards || []).includes(bn) ? ' <span class="badge" style="background:#dc2626;color:#fff;padding:0 4px;font-size:10px">热</span>' : '')
          + '</div>').join('')
      : '<span class="kpl-sub" title="无精选板块数据">--</span>';
    html += `<tr><td class="kpl-uni">${i + 1}</td><td>${nameHtml}${codeHtml}</td>`
      + `<td class="kpl-uni">${r.strengthN != null ? kfmtNum(r.strengthN) : '--'}</td>`
      + `<td class="kpl-uni ${kcls(r.pctN)}">${fkPct(r.pctN)}</td>`
      + `<td>${boardsHtml}</td>`
      + `<td class="kpl-uni">${r.netN != null ? kfmtAmt(r.netN) : '--'}</td>`
      + `<td class="kpl-uni">${r.buyN != null ? kfmtAmt(r.buyN) : '--'}</td>`
      + `<td class="kpl-uni">${r.sellN != null ? kfmtAmt(r.sellN) : '--'}</td>`
      + `<td class="kpl-uni">${r.peak_time ? esc(String(r.peak_time)) : '--'}</td></tr>`;
  });
  $('fkStockTable').innerHTML = decorated.length ? html + '</tbody>'
    : '<tbody><tr><td class="empty">' + (sq ? '无匹配个股（搜索词无命中）'
      : (FK.doc && FK.doc.ok) ? '当日全市场无上榜个股' : '等待数据返回') + '</td></tr></tbody>';
  const d = FK.doc || {};
  $('fkStats').textContent = FK.error && !d.ok ? '最强风口 · 数据暂不可用'
    : `最强风口 · ${d.day || '--'} · ${d.n_rows != null ? d.n_rows : items.length} 只`
      + (d.time_hhmm ? ' · 更新 ' + esc(String(d.time_hhmm)) : '');
  if (FK.error && !d.ok){
    const tip = d.login_expired ? '登录态失效（errcode ' + String(d.reason) + '）：最强风口为登录态端点，共享凭据 Token 已被上游拒绝，请更新 quant-board/.env.local 的 QUANT_BOARD_KPL_APP_USERID/_DEVICEID/_TOKEN（提取路径见 mapping_refresh.py 注释）后重启后端刷新。'
      : d.reason === 'vip_locked' ? '上游付费墙（State=0「开通功能」）：当前凭据未获该功能授权，不伪装空榜。'
      : '数据暂不可用：' + FK.error;
    if (window.sbLog) sbLog('error', '[最强风口] ' + tip);
  } else if ((d.partial_n || 0) > 0 && window.sbLog){
    sbLog('warn', '[最强风口] ' + d.partial_n + ' 行字段缺位（partial，缺位不补 0）');
  }
  kplFitHeight('#tab-kplfk .kpl-layout');
}

