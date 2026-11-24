const KPLREG = {data:null, byDate:{}, pending:{}};
function kplDabanRegDate(view){
  if (KPL.dabanMode[view] === 'history') return KPL.dabanDate[view] || KPL.today;
  // 生效日=实时快照生效日（周末/盘前=上一交易日），兜底 today
  const fb = KPL.dabanFallback[view];
  if (fb && fb.date) return fb.date;
  const snap = KPL.daban[(DABAN_PAGES[view] || {}).pid];
  return (snap && snap.date) || KPL.today;
}
async function kplRegEnsure(date){
  if (!date || KPLREG.byDate[date] !== undefined || KPLREG.pending[date]) return false;
  KPLREG.pending[date] = true;
  let fresh = false;
  try {
    const r = await jget(KPL_API + '/regulatory?date=' + encodeURIComponent(date));
    KPLREG.byDate[date] = r.ok ? (r.by_code || {}) : null;
    fresh = true;
  } catch (e){ KPLREG.byDate[date] = null; fresh = true; }
  delete KPLREG.pending[date];
  return fresh;
}
function kplRegBadges(code, date, tipPrefix){
  const hit = ((KPLREG.byDate[date] || {})[String(code || '')]);
  if (!hit) return '';
  const tp = esc(tipPrefix || '');
  const b = [];
  const mc = hit.monitor_current;
  if (mc) b.push(`<span class="badge" style="background:#fee2e2;color:#b91c1c" title="${tp}重点监控 ${esc(mc.start_date||'')}~${esc(mc.end_date||'')}">监</span>`);
  const rec = (hit.recent || [])[0];
  if (rec && rec.suspended_flag) b.push(`<span class="badge" style="background:#7f1d1d;color:#fff" title="${tp}严重异动 ${esc(rec.abnormal_date||'')} 停牌 预计复牌 ${esc(rec.resume_date||'')}">停</span>`);
  else if (rec && rec.triggered_flag) b.push(`<span class="badge" style="background:#ffedd5;color:#9a3412" title="${tp}严重异动 ${esc(rec.abnormal_date||'')}">异</span>`);
  if (hit.today) b.push(`<span class="badge" style="background:#ffedd5;color:#9a3412" title="${tp}今日涨停即触发严重异动">触</span>`);
  return b.join(' ');
}
function regEnsureDates(dates, rerender){
  const uniq = [...new Set((dates || []).filter(Boolean))];
  if (!uniq.length) return;
  Promise.all(uniq.map(d => kplRegEnsure(d))).then(rs => { if (rs.some(Boolean)) rerender(); });
}
function kplRegEnter(){ kplRegLoad(false); }
function kplRegDateChange(){ kplRegLoad(false); }
async function kplRegLoad(force){
  const date = ($('kplRegDate') || {}).value || '';
  const pill = $('kplRegPill'), meta = $('kplRegMeta');
  if (pill) pill.innerHTML = '<span class="dot"></span>加载中';
  try {
    const r = await jget(KPL_API + '/regulatory' + (date ? '?date=' + encodeURIComponent(date) : ''));
    KPLREG.data = r;
    if (r.ok && r.date && !date) $('kplRegDate').value = r.date;
    if (r.ok) KPLREG.byDate[r.date] = r.by_code || {};
    if (pill) pill.innerHTML = r.ok ? '<span class="dot" style="background:#16a34a"></span>已加载' : '<span class="dot" style="background:#dc2626"></span>降级';
    if (meta) meta.textContent = r.ok ? ('档日 ' + r.date + ' · 落库 ' + (r.archived_at || '--') + ' · 命中 ' + Object.keys(r.by_code || {}).length + ' 只') : (r.reason || 'no_archive');
    const bad = Object.entries(r.states || {}).filter(([k, s]) => !s.ok);
    if (!r.ok){ if (window.sbLog) sbLog('error', '[监管风险] 监管风险档不可用：' + (r.reason || 'unknown') + '（不伪装空列表）'); }
    else if (bad.length){ if (window.sbLog) sbLog('warn', '[监管风险] 部分端点缺失：' + bad.map(([k, s]) => k + '(' + (s.reason || '') + ')').join('、') + '——缺失组按「未采集」展示'); }
    kplRegRender();
  } catch (e){
    if (pill) pill.innerHTML = '<span class="dot" style="background:#dc2626"></span>取数失败';
    if (window.sbLog) sbLog('error', '[监管风险] 读口不可用：' + e.message);
  }
}
function kplRegRender(){
  const r = KPLREG.data || {};
  const g = r.groups || {};
  const monHead = '<thead><tr><th>代码</th><th>名称</th><th>监控开始</th><th>监控结束</th></tr></thead><tbody>';
  const monRow = m => `<tr><td class="kpl-uni">${esc(m.stock_id||'--')}</td><td>${esc(m.stock_name||'--')}</td><td class="kpl-uni">${esc(m.start_date||'--')}</td><td class="kpl-uni">${esc(m.end_date||'--')}</td></tr>`;
  const fill = (id, list, head, rowFn, emptyTxt) => {
    const el = $(id); if (!el) return;
    if (list == null){ el.innerHTML = head + '<tr><td class="empty" colspan="8">未采集（端点缺失）</td></tr></tbody>'; return; }
    el.innerHTML = list.length ? head + list.map(rowFn).join('') + '</tbody>' : head + `<tr><td class="empty" colspan="8">${emptyTxt}</td></tr></tbody>`;
  };
  fill('kplRegMonTable', g.monitor_current, monHead, monRow, '0 只监管期证券（真零）');
  fill('kplRegMonHisTable', g.monitor_history, monHead, monRow, '0 只历史监管证券（上游有限窗，原样透出）');
  const recHead = '<thead><tr><th>代码</th><th>名称</th><th>异动日期</th><th>状态</th><th>周期</th><th>板块</th></tr></thead><tbody>';
  fill('kplRegRecentTable', g.recent, recHead, m => {
    const st = m.suspended_flag ? ('停牌' + (m.resume_date ? ' 预计复牌 ' + m.resume_date : '')) : (m.triggered_flag ? '触发严重异动' : (m.status_text || '--'));
    return `<tr><td class="kpl-uni">${esc(m.stock_id||'--')}</td><td>${esc(m.stock_name||'--')}${m.monitor_flag ? ' <span class="badge" style="background:#fee2e2;color:#b91c1c">监</span>' : ''}</td><td class="kpl-uni">${esc(m.abnormal_date||'--')}</td><td>${esc(st)}</td><td class="kpl-uni">${esc(m.period||'--')}</td><td class="kpl-sub">${esc((m.plate||'').replace(/\n|、/g,' · ')||'--')}</td></tr>`;
  }, '0 只近期严重异动（真零）');
  const trigHead = '<thead><tr><th>代码</th><th>名称</th><th>涨幅%</th><th>触发涨幅%</th><th>价格</th><th>偏离空间%</th><th>周期</th><th>板块</th></tr></thead><tbody>';
  const trigRow = m => `<tr><td class="kpl-uni">${esc(m.stock_id||'--')}</td><td>${esc(m.stock_name||'--')}${m.monitor_flag ? ' <span class="badge" style="background:#fee2e2;color:#b91c1c">监</span>' : ''}${m.streak_tag ? ' <span class="kpl-sub" style="color:var(--amber)">' + esc(m.streak_tag) + '</span>' : ''}</td><td class="kpl-uni">${m.pct==null?'--':esc(String(m.pct))}</td><td class="kpl-uni">${m.trigger_pct==null?'--':esc(String(m.trigger_pct))}</td><td class="kpl-uni">${m.price==null?'--':esc(String(m.price))}</td><td class="kpl-uni">${m.space_pct==null?'--':esc(String(m.space_pct))}</td><td class="kpl-uni">${esc(m.period||'--')}</td><td class="kpl-sub">${esc((m.plate||'').replace(/\n|、/g,' · ')||'--')}</td></tr>`;
  fill('kplRegTodayTable', g.today, trigHead, trigRow, '0 只（真零）');
  fill('kplRegTomTable', g.tomorrow, trigHead, trigRow, '0 只（真零；历史日档该组结构化空）');
}
function kplDabanRender(view){
  const conf = DABAN_PAGES[view];
  if (!dabanOn(view)) return;
  kplRegEnsure(kplDabanRegDate(view)).then(fresh => { if (fresh && dabanOn(view)) kplDabanRender(view); });
  if (view === 'kplzt') return kplZtRender();
  if (view === 'kplbid') return kplBidRender();
  if (view === 'kplzb' || view === 'kpldt') return kplPoolRender(view);
  const snap = KPL.daban[conf.pid];
  const rows = kplDabanRows(view);
  const agg = kplDabanPlateAgg(view);
  const aggName = conf.aggLabel || '板块';
  const sel = KPL.dabanPlate[view] || '';
  const pInput = $(conf.p + 'PlateSearch');
  const q = String((pInput && pInput.value) || '').trim().toLowerCase();
  const sumCols = conf.sumCols || [];
  const sumLabel = c => (conf.cols.find(x => x.key === c) || {}).label || c;
  const all = kplDabanAllSums(view, sumCols);
  let ph = '<thead><tr>' + kthDaban('#', view, null) + kthDaban(aggName, view, null) + '<th>家数</th>'
    + sumCols.map((c, i) => `<th>${sumLabel(c)}${i ? '' : '合计'}</th>`).join('') + '</tr></thead><tbody>';
  if (!q){
    ph += `<tr${sel ? '' : ' class="on"'} onclick="kplDabanSelect('${view}','')">`
      + `<td class="kpl-uni">--</td><td>全部</td>`
      + `<td class="kpl-uni" title="按个股去重合计">${all.n}</td>`
      + sumCols.map(c => `<td class="kpl-uni${c === 'main_net' || c === 'bidding_net' ? ' ' + kclsDaban(all.sums[c]) : ''}">${all.sumN[c] ? kfmtAmt(all.sums[c]) : '--'}</td>`).join('')
      + '</tr>';
  }
  let pn = 0;
  for (const a of agg){
    if (q && !a.name.toLowerCase().includes(q)) continue;
    pn++;
    const on = sel === a.name ? ' class="on"' : '';
    ph += `<tr${on} onclick="kplDabanSelect('${view}','${js(a.name)}')">`
      + `<td class="kpl-uni">${pn}</td>`
      + `<td>${esc(a.name)}</td><td class="kpl-uni">${a.n}</td>`
      + sumCols.map(c => `<td class="kpl-uni${c === 'main_net' || c === 'bidding_net' ? ' ' + kclsDaban(a.sums[c]) : ''}">${a.sumN[c] ? kfmtAmt(a.sums[c]) : '--'}</td>`).join('')
      + '</tr>';
  }
  $(conf.p + 'PlateTable').innerHTML = (pn || (!q && all.n))
    ? ph + '</tbody>'
    : '<tbody><tr><td class="empty">' + (q ? '无匹配' + esc(aggName) + '（过滤词无命中）' : '暂无' + esc(aggName) + '（等待 2103 推送）') + '</td></tr></tbody>';
  $(conf.p + 'StockTitle').textContent = sel ? sel + ' · ' + conf.title + '个股'
    : '全部 · ' + conf.title + '个股（点左侧' + aggName + '筛选）';
  let html = '<thead><tr><th>代码</th><th>名称</th>'
    + conf.cols.map(c => kthDaban(c.label, view, c.key)).join('') + '</tr></thead><tbody>';
  for (const r of rows){
    const badges = [kplRegBadges(r.stock_id, kplDabanRegDate(view)),
                    r.warn_tag ? `<span class="badge" style="background:#fee2e2;color:#b91c1c" title="风险警示">${esc(r.warn_tag)}</span>` : '',
                    r.stock_tag ? `<span class="badge b-purple" title="App 个股标签">${esc(r.stock_tag)}</span>` : '',
                    r.financing_tag == 1 ? '<span class="badge" style="background:#dbeafe;color:#1d4ed8" title="融资标的">融</span>' : '']
      .filter(Boolean).join(' ');
    html += `<tr><td class="kpl-uni">${esc(r.stock_id || '--')}</td>`
      + `<td>${esc(r.name || '--')}${badges ? '<div style="margin-top:2px">' + badges + '</div>' : ''}</td>`
      + conf.cols.map(c => {
          if (c.fmt === 'plate'){
            const plate = String(r.plate || '').trim();
            return `<td class="kpl-sub">${esc(plate.replace(/\n|、/g, ' · ') || '--')}</td>`;
          }
          const v = r[c.key];
          const cls = (c.fmt === 'pct' || c.fmt === 'amt') ? ` class="kpl-uni ${kclsDaban(v)}"` : ' class="kpl-uni"';
          const sub = (c.key === 'pct' && r.state) ? `<div class="kpl-sub" style="color:var(--amber)">${esc(r.state)}</div>` : '';
          return `<td${cls}>${kfmtDaban(v, c.fmt)}${sub}</td>`;
        }).join('') + '</tr>';
  }
  $(conf.p + 'StockTable').innerHTML = rows.length ? html + '</tbody>'
    : '<tbody><tr><td class="empty">'
      + (snap ? (snap.ok ? '列表为空（盘前/收盘态可能无数据，稍后自动刷新）' : '快照不可用（原因见底部状态栏）')
             : '等待 2103 快照到流（进入页签即拉取，每 4s 轮询兜底）') + '</td></tr></tbody>';
  const maxN = snap && snap.max_size != null ? snap.max_size : '--';
  const ts = snap && snap.ts ? new Date(snap.ts * 1000).toLocaleTimeString('zh-CN', {hour12: false}) : '--';
  const gap = (snap && snap.pages_missing && snap.pages_missing.length)
    ? ` · 页缺口 ${snap.pages_missing.join(',')}` : '';
  const mode = kplDabanModeLabel(view);
  $(conf.p + 'Stats').textContent =
    `${conf.title}（${mode}）· 快照 ${ts} · 本页 ${rows.length} 只 · 上游 maxSize ${maxN}`
    + (snap && snap.pages ? ` · 已收 ${snap.pages}/${snap.pages_expected} 页` : '') + gap
    + (snap && snap.date ? ` · ${snap.date}` : '');
}

// 组内领涨序：连板高度↓→封板时间早↑→主力净额↓（App 无下发字段，title 注口径）
// 2103 涨停时间为 epoch 秒，展示 HH:MM（原始值进 title）
