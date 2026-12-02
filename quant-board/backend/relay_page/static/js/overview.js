const OVI = { seq: 0, minute: null, live: null };
const OVLB = { seq: 0, data: null, sel: -1, win: 60 };

// 连板强度日线图（App 市场情绪页 MoodLbStrengthChart 复刻）：红线 strong 固定 0-100 轴，
// 绿柱 df_num 同轴直画（App 两序列同强制 0-100），25/75 虚线参考带；
// 图例值跟随高亮点（默认最新，悬停换点）；tip=上游温馨提示原文。
async function ovLbLoad(){
  const seq = ++OVLB.seq;
  try {
    const d = await jget(KPL_API + '/mood-lb-strength?limit=1000');
    if (seq !== OVLB.seq) return;
    if (!d.ok) throw new Error(d.reason || 'degraded');
    OVLB.data = d; OVLB.sel = -1;
    drawOvLb();
  } catch (e) {
    if (seq !== OVLB.seq) return;
    $('ovLbChart').innerHTML = `<div class="empty">连板强度读取失败：${esc(e && e.message ? e.message : '?')}（30s 后自动重试）</div>`;
    // 失败态同步清图例/日期/注/foot：不残留上次成功值冒充当前态
    $('ovLbV1').textContent = '--'; $('ovLbV2').textContent = '--';
    $('ovLbDate').textContent = '--'; $('ovLbNote').textContent = '';
    $('ovLbFoot').textContent = '';
  }
}

function ovLbSetWin(n){ OVLB.win = n; $('ovLbWin').textContent = n === 1000 ? '全部' : n; drawOvLb(); }
function ovLbCycleWin(){
  const order = [60, 120, 250, 1000];
  const next = order[(order.indexOf(OVLB.win) + 1) % order.length];
  OVLB.sel = -1; ovLbSetWin(next);
}

function drawOvLb(){
  const d = OVLB.data;
  const all = (d && d.items) || [];
  if (!all.length){
    $('ovLbChart').innerHTML = `<div class="empty">连板强度序列不可用：${esc(d && d.reason || '无数据')}（30s 后自动重试）</div>`;
    return;
  }
  const items = all.slice(-OVLB.win);
  const n = items.length;
  const W = 720, H = 300, PL = 34, PR = 14, PT = 14, PB = 24;
  const PW = W - PL - PR, PH = H - PT - PB;
  const x = i => PL + (n <= 1 ? PW / 2 : i * PW / (n - 1));
  const y = v => PT + (1 - Math.max(0, Math.min(100, v)) / 100) * PH;
  const sel = OVLB.sel >= 0 ? OVLB.sel : n - 1;   // 高亮点：默认最新（App 同款）
  // 网格 0/25/50/75/100 + 25/75 参考虚线（App AxisLimit）
  let grid = '', labels = '';
  for (const v of [0, 25, 50, 75, 100]){
    const yy = y(v);
    grid += `<line x1="${PL}" y1="${yy}" x2="${W - PR}" y2="${yy}" stroke="#f1f5f9"/>`;
    labels += `<text x="${PL - 6}" y="${yy + 4}" text-anchor="end" font-size="10" fill="#94a3b8">${v}</text>`;
  }
  for (const v of [25, 75]) grid += `<line x1="${PL}" y1="${y(v)}" x2="${W - PR}" y2="${y(v)}" stroke="#cbe6fd" stroke-dasharray="4 4"/>`;
  // 绿柱 df_num（同 0-100 轴直画；缺值不烘 0=无柱）+ 红线 strong（缺口断笔另起，不桥接不烘 0）
  const bw = Math.max(2, PW / n * 0.5);
  let bars = '', line = '', pen = false, lastIdx = -2, dots = '';
  items.forEach((it, i) => {
    if (it.df_num != null && it.df_num > 0) bars += `<rect x="${x(i) - bw / 2}" y="${y(it.df_num)}" width="${bw}" height="${y(0) - y(it.df_num)}" fill="#2ecc71" opacity="0.8"/>`;
    if (it.strong != null){
      line += `${pen && i - lastIdx === 1 ? 'L' : 'M'}${x(i)},${y(it.strong)}`;
      pen = true; lastIdx = i;
    }
  });
  items.forEach((it, i) => {
    if (it.strong == null) return;
    dots += `<circle cx="${x(i)}" cy="${y(it.strong)}" r="${i === sel ? 4.5 : 2.5}" fill="#e93030"/>`;
  });
  // X 轴 5 个均布日期刻度（MM-dd，App 同款）
  for (let k = 0; k < 5; k++){
    const i = Math.round(k * (n - 1) / 4);
    const day = items[i].day || '';
    labels += `<text x="${x(i)}" y="${H - 6}" text-anchor="${k === 0 ? 'start' : k === 4 ? 'end' : 'middle'}" font-size="10" fill="#94a3b8">${esc(day.slice(5, 10))}</text>`;
  }
  // 悬停换高亮点（App 触摸高亮同款）：mousemove 找最近点
  const hover = `<rect x="${PL}" y="${PT}" width="${PW}" height="${PH}" fill="transparent"
    onmousemove="ovLbHover(event)" onmouseleave="ovLbHover(null)"/>`;
  $('ovLbChart').innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${grid}${bars}
    <path d="${line}" fill="none" stroke="#e93030" stroke-width="1.6"/>${dots}${labels}${hover}</svg>`;
  ovLbLegend(sel);
}

function ovLbHover(ev){
  const items = ((OVLB.data && OVLB.data.items) || []).slice(-OVLB.win);
  if (!items.length || !ev){ OVLB.sel = -1; drawOvLb(); return; }
  // viewBox 坐标归一：svg 包围盒实宽 × viewBox 宽（免 offsetX 相对目标元素的浏览器差异）
  const svg = ev.target.closest('svg');
  const r = svg.getBoundingClientRect();
  const relX = (ev.clientX - r.left) / r.width * 720;
  const W = 720, PL = 34, PR = 14, PW = W - PL - PR, n = items.length;
  const i = Math.max(0, Math.min(n - 1, Math.round((relX - PL) / (n <= 1 ? PW : PW / (n - 1)))));
  if (i !== OVLB.sel){ OVLB.sel = i; drawOvLb(); }
}

function ovLbLegend(i){
  const items = ((OVLB.data && OVLB.data.items) || []).slice(-OVLB.win);
  const it = items[i];
  if (!it){ $('ovLbV1').textContent = '--'; $('ovLbV2').textContent = '--'; $('ovLbDate').textContent = '--'; return; }
  $('ovLbV1').textContent = it.strong == null ? '--' : it.strong;
  $('ovLbV2').textContent = it.df_num == null ? '--' : it.df_num;
  $('ovLbDate').textContent = it.day || '--';
  const d = OVLB.data;
  $('ovLbNote').textContent = d && d.tip ? '注: ' + d.tip : '';
  const lt = d && d.latest;
  $('ovLbFoot').textContent = `最新 ${lt && lt.day || '--'} · 涨停 ${lt && lt.ztjs != null ? lt.ztjs : '--'} 家 · 连板高度 ${lt && lt.lbgd != null ? lt.lbgd : '--'} · 共 ${d && d.count || 0} 个交易日`;
}

function ovIndexLoad(){
  const seq = ++OVI.seq;
  Promise.all([jget('/api/market/index-minute'), jget(KPL_API + '/live?st=20').catch(() => null)])
    .then(([minute, live]) => {
      if (seq !== OVI.seq) return;
      OVI.minute = minute; OVI.live = live;
      drawOvIndex();
    })
    .catch(e => {
      if (seq !== OVI.seq) return;
      $('ovIndexChart').innerHTML = `<div class="empty">大盘分时读取失败：${esc(e && e.message ? e.message : '?')}（30s 后自动重试）</div>`;
    });
}

function ovMinuteSlot(t){                    // "HHMM"→全日槽 0..241（0930=0，1300=121，1500=241）
  const m = (+t.slice(0, 2)) * 60 + (+t.slice(2));
  return m <= 690 ? Math.max(0, m - 570) : 121 + m - 780;
}

function drawOvIndex(){
  const d = OVI.minute;
  if (!d || !d.ok || !d.points || !d.points.length){
    $('ovIndexChart').innerHTML = `<div class="empty">大盘分时不可用：${esc((d && d.reason) || '未知')}（盘前/非交易日为正常态，30s 后自动重试）</div>`;
    $('ovIndexFoot').textContent = '';
    return;
  }
  const hint = $('ovIndexHint'); if (hint) hint.textContent = OVI.live ? '' : '看点气泡不可用（直播流未返回）';
  const pts = d.points, prev = d.prevClose;
  const W = 1460, H = 360, PL = 64, PR = 76, PT = 24, PB = 26, VGAP = 12, VH = 52;
  const PW = W - PL - PR, PH = H - VH - PB - PT - VGAP, VY1 = H - PB - VH, VY0 = H - PB;
  let half = 0;                              // 对称尺度：昨收为中轴
  for (const p of pts) half = Math.max(half, Math.abs(p.price - prev));
  half = Math.max(half, prev * 0.0015);
  const top = prev + half, bot = prev - half;
  const x = s => PL + s * PW / 241;
  const y = v => PT + (1 - (v - bot) / (top - bot)) * PH;
  // 量柱幂律压缩（开盘巨量不压平全天）
  const vmax = pts.reduce((m, p) => Math.max(m, p.vol), 0) || 1;
  const vh = vol => Math.pow(vol / vmax, 0.42) * VH;
  const fmtPct = v => (v >= 0 ? '+' : '') + (v * 100).toFixed(2) + '%';
  const color = v => v >= 0 ? '#e74c3c' : '#2ecc71';
  const slotByT = {}; for (const p of pts) slotByT[p.t] = p;
  const bw = Math.max(1.4, PW / 241 * 0.62);
  let line = '', bars = '', labels = '';
  pts.forEach((p, i) => {
    line += `${i ? 'L' : 'M'}${x(ovMinuteSlot(p.t))},${y(p.price)}`;
    const ref = i ? pts[i - 1].price : prev;   // 分钟涨跌色：价升红/价跌绿
    const hgt = vh(p.vol);
    bars += `<rect x="${x(ovMinuteSlot(p.t)) - bw / 2}" y="${VY0 - hgt}" width="${bw}" height="${hgt}" fill="${color(p.price - ref)}" opacity="0.75"/>`;
  });
  const baseY = y(prev), lastX = x(ovMinuteSlot(pts[pts.length - 1].t));
  const area = line + `L${lastX},${baseY}L${x(0)},${baseY}Z`;
  // 左价格/右涨跌幅（昨收虚线中轴）
  [[top, 'top'], [bot, 'bot']].forEach(([v]) => {
    const yy = y(v);
    labels += `<text x="${PL - 8}" y="${yy + 4}" text-anchor="end" font-size="12" fill="#64748b">${v.toFixed(2)}</text>`
      + `<text x="${W - PR + 10}" y="${yy + 4}" font-size="13" font-weight="600" fill="${color(v - prev)}">${fmtPct(v / prev - 1)}</text>`;
  });
  [['09:30', PL, 'start'], ['11:30/13:00', x(120.5), 'middle'], ['15:00', W - PR, 'end']].forEach(([t, xx, a]) => {
    labels += `<text x="${xx}" y="${H - 8}" text-anchor="${a}" font-size="11" fill="#94a3b8">${t}</text>`;
  });
  // 看点气泡最近 3 条按时间钉图（贪心分层防重叠）
  const items = ((OVI.live && OVI.live.items) || []).filter(it => it.time && it.comment).slice(-3).reverse();
  const placed = [[], [], []];
  let bubbles = '';
  for (const it of items) {
    const t = it.time.replace(':', '');
    if (!/^\d{4}$/.test(t) || slotByT[t] == null) continue;
    const p = slotByT[t], bx = x(ovMinuteSlot(t)), by = y(p.price);
    const txt = it.comment.length > 10 ? it.comment.slice(0, 10) + '…' : it.comment;
    const tw = txt.length * 11.5 + 18;
    let px0 = Math.max(PL + 2, Math.min(W - PR - tw - 2, bx - tw / 2));
    let level = -1;
    for (let lv = 0; lv < 3; lv++){
      if (!placed[lv].some(([a, b]) => px0 < b + 6 && px0 + tw > a - 6)){ level = lv; break; }
    }
    if (level < 0){
      level = 0;
      for (const [a, b] of placed[0].slice().sort((p1, p2) => p1[0] - p2[0])){
        if (px0 < b + 6 && px0 + tw > a - 6) px0 = b + 8;
      }
      px0 = Math.max(PL + 2, Math.min(W - PR - tw - 2, px0));
    }
    placed[level].push([px0, px0 + tw]);
    const above = by - 44 - level * 26 >= PT + 2;
    const py = above ? by - 44 - level * 26 : Math.min(VY1 - 26, by + 16 + level * 26);
    const cxLine = Math.max(px0 + 10, Math.min(px0 + tw - 10, bx));
    bubbles += `<line x1="${cxLine}" y1="${above ? py + 19 : py - 1}" x2="${bx}" y2="${by}" stroke="#e74c3c" stroke-width="1" opacity="0.65"/>`
      + `<circle cx="${bx}" cy="${by}" r="3" fill="#e74c3c"/>`
      + `<rect x="${px0}" y="${py}" width="${tw}" height="20" rx="10" fill="#e74c3c" opacity="0.92"/>`
      + `<text x="${px0 + tw / 2}" y="${py + 14}" text-anchor="middle" font-size="12" fill="#fff">${esc(txt)}<title>${esc(it.time + ' ' + String(it.comment || '').replace(/（该内容由AI大模型根据行情自动生成）/g, '').trim())}</title></text>`;
  }
  const last = pts[pts.length - 1];
  $('ovIndexChart').innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">
    <defs><linearGradient id="ovArea" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#5b8ff9" stop-opacity="0.32"/><stop offset="1" stop-color="#5b8ff9" stop-opacity="0.03"/>
    </linearGradient></defs>
    <line x1="${PL}" y1="${y(top)}" x2="${W - PR}" y2="${y(top)}" stroke="#f1f5f9"/>
    <line x1="${PL}" y1="${y(bot)}" x2="${W - PR}" y2="${y(bot)}" stroke="#f1f5f9"/>
    <line x1="${x(120.5)}" y1="${PT}" x2="${x(120.5)}" y2="${VY0}" stroke="#f1f5f9"/>
    <line x1="${PL}" y1="${baseY}" x2="${W - PR}" y2="${baseY}" stroke="#cbd5e1" stroke-dasharray="4 4"/>
    <path d="${area}" fill="url(#ovArea)"/>
    <path d="${line}" fill="none" stroke="#5b8ff9" stroke-width="1.6"/>
    ${bars}${bubbles}${labels}
  </svg>`;
  $('ovIndexFoot').textContent = `成交额 ${(d.totalAmount / 1e8).toFixed(0)}亿 · 总量 ${(d.totalVol / 1e4).toFixed(0)}万手`
    + ` · ${d.date ? d.date.slice(0, 4) + '-' + d.date.slice(4, 6) + '-' + d.date.slice(6) : ''}`
    + ` ${last.t.slice(0, 2)}:${last.t.slice(2)} ${last.price.toFixed(2)} ${fmtPct(last.price / prev - 1)}`
    + ` · 昨收 ${prev.toFixed(2)} · ${d.name}（${d.source === 'tencent_ifzq_minute' ? '腾讯分时' : d.source}）`;
}

renderSidebar();
const _d = new Date();
$('date').value = _d.getFullYear() + '-' + String(_d.getMonth() + 1).padStart(2, '0') + '-' + String(_d.getDate()).padStart(2, '0');
// 只监听 change（input 中间态触发空 date 请求竞态）；KPL 各页日期已归口全局日期
$('date').addEventListener('change', () => { STATE.relayFocus = null; loadAll(); if (STATE.view === 'lianban'){ lbLoad(); if (LB.tab === 'cmp') scLoad(); if (LB.tab === 'wl') wlLoad(); } kplGlobalDateRefresh(); });
// 快捷键 Ctrl/Cmd+K 聚焦搜索；Ctrl/Cmd+B 收侧栏
document.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k'){ e.preventDefault(); $('sbSearch').focus(); }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'b'){ e.preventDefault(); toggleSidebar(); }
});
