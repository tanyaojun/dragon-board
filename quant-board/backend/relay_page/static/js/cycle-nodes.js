const NODE_CN = { wzs: '弱转强', collapse: '退潮', ice: '冰点', weakening: '转弱',
                  mainline: '主升', fermenting: '发酵', brewing: '冒头', normal: '平淡',
                  unknown: '不可判' };
const NODE_BADGE = { wzs: 'b-green', collapse: 'b-red', ice: 'b-red', weakening: 'b-amber',
                     mainline: 'b-blue', fermenting: 'b-green', brewing: 'b-purple', normal: 'b-gray',
                     unknown: 'b-gray' };
const NODE_TIP = {
  wzs: '弱转强：昨日转弱/退潮 → 今日家数回升 + 晋级>0 + 龙头续板或首板≥昨日×2（转折强才是真强，昨日非弱势不贴标）',
  collapse: '退潮：家数较昨日腰斩 + 龙头断板 + 晋级 0',
  ice: '冰点：今日 0 家封板（或 ≤1 家且龙头断板、晋级 0）',
  weakening: '转弱：昨日 ≥3 家且（龙头断板或家数回落），未达退潮',
  mainline: '主升：连续两日家数处于高分位 + 龙头续板 + 二板以上晋级 ≥1',
  fermenting: '发酵：家数连续两日递增（前日→昨日→今日）',
  brewing: '冒头：前日 ≤1 家 → 今日 ≥3 家放量首现',
  normal: '平淡：家数/龙头/晋级均未命中节点判据',
  unknown: '不可判：今日涨停池数据缺失' };
const NODE_STATE_CN = { sealed: '续板', broken: '断板', suspended: '停牌',
                        unknown: '不可考', none: '昨日无龙头' };
// v13 分层角色（2026-12-24 用户裁决，预登记 space-leader-height-primary-preregistration-20261224）:
// 龙一=现役旗帜，空间锚=板块天花板（区间高度最高，含断板股），反包候选=昨日高标今日断板
// 观察位。数据=龙一台账行 spaceAnchor/reboundCandidates（读口已透传）；缺省不伪造不渲染。
function tlRangeTxtOf(x){
  if (!x || x.boards == null) return '';   // 高度不可考：返回空由调用方落「高度不可考」，不伪装首板
  if (x.boards > 1)
    return (x.days != null ? x.days + '天' : '') + x.boards + '板';
  return '首板';
}
function layerBadges(anchor, rebound, leaderCode){
  let out = '';
  if (anchor && anchor.code && String(anchor.code) !== String(leaderCode || '')){
    const rt = tlRangeTxtOf(anchor) || '高度不可考';
    const txt = '👑锚·' + (anchor.name || anchor.code) + ' ' + rt;
    const tip = '空间锚＝板块内区间高度（N天M板）最高股（含今日断板股）——板块天花板/空间记忆观察位，'
      + '非当日旗帜；排序独立于龙一（现役连板主键）'
      + (anchor.gain10 != null ? '；10日涨幅 ' + anchor.gain10 + '%' : '');
    out += ' <span class="badge b-purple" title="' + esc(tip) + '">' + esc(txt) + '</span>';
  }
  const rb = rebound || [];
  if (rb.length){
    const names = rb.map(c => (c.name || c.code)
      + ((tlRangeTxtOf(c) || '高度不可考') !== '首板' ? ' ' + (tlRangeTxtOf(c) || '高度不可考') : ''));
    const show = names[0] + (names.length > 1 ? '+' + (names.length - 1) : '');
    const tip = '反包候选＝昨日高标今日断板未跌停（高度≥2 保留，cap3）——观察位，非当日旗帜；'
      + rb.map(c => (c.name || c.code)
        + (c.poolDay ? '（最近封板 ' + String(c.poolDay).slice(5) + '）' : '')).join('、');
    out += ' <span class="badge b-amber" title="' + esc(tip) + '">🔁反包·' + esc(show) + '</span>';
  }
  return out;
}
function layerRolesLine(leader, anchor, rebound, leaderCode){
  const parts = [];
  if (leader && (leader.name || leader.code)){
    parts.push('龙一: ' + (leader.name || leader.code) + '（' + (tlRangeTxtOf(leader) || '高度不可考')
      + (leader.gain10 != null ? '·gain10 ' + leader.gain10 + '%' : '') + '）');
  }
  if (anchor && anchor.code && String(anchor.code) !== String(leaderCode || '')){
    parts.push('空间锚: ' + (anchor.name || anchor.code) + '（' + tlRangeTxtOf(anchor)
      + (anchor.gain10 != null ? '·gain10 ' + anchor.gain10 + '%' : '') + '）');
  }
  const rb = rebound || [];
  if (rb.length){
    parts.push('反包候选: ' + rb.map(c => (c.name || c.code) + '（' + tlRangeTxtOf(c)
      + (c.poolDay ? '·最近封板' + String(c.poolDay).slice(5) : '') + '）').join('、'));
  }
  if (parts.length <= 1) return '';   // 无锚无反包：龙一即天花板，不渲染该行
  return '<div class="prov" style="margin:8px 0 0">分层角色（v13） — ' + parts.map(esc).join(' · ') + '</div>';
}
let _nodesSeq = 0;
const CYCLE_EV_MARK = { spaceBreakthrough: '↑突破', spaceCompress: '↓压缩',
                        highCollapse: '✗崩塌', highTolerance: '✓宽容' };
function cycleAnchorCell(a){
  if (!a || !a.code) return '<span style="color:var(--muted2)">—</span>';
  const st = a.leaderSealedToday === true ? ' <span class="badge b-green">封</span>'
    : a.leaderSealedToday === false ? ' <span class="badge b-red">断</span>'
    : a.dayStatus === 'suspended' ? ' <span class="badge b-gray" title="今日停牌（不算断板）">停</span>'
    : a.dayStatus === 'unknown' ? ' <span class="badge b-amber" title="今日续断状态未知（日线数据缺失）">?</span>' : '';
  return esc(a.name || a.code) + st;
}
let _cycleSeq = 0;
let _cycleErrKey = '';
// market-cycle days=400 与 relay-index 同窗
async function cycleFetch(date){
  if (!STATE.series || !STATE.series.length) return;
  const seq = ++_cycleSeq;
  const bg = !!(STATE.cycleData && STATE.cycleData.api);
  STATE.cycleData = { loading: !bg, error: null, api: bg ? STATE.cycleData.api : null };
  if (!bg) renderRelayTab();
  try {
    const r = await jget('/api/hotlist-jev/market-cycle?days=400'
      + (date ? '&date=' + encodeURIComponent(date) : ''));
    if (seq !== _cycleSeq) return;
    const failed = !!(r && r.ok === false);
    STATE.cycleData = { loading: false,
      error: failed ? (r.reason || '数据暂不可用') : null,
      api: failed ? (bg ? STATE.cycleData.api : null) : r };
  } catch (e) {
    if (seq !== _cycleSeq) return;
    STATE.cycleData = { loading: false,
      error: 'market_cycle_read_failed: ' + (e && e.message ? e.message : e),
      api: bg ? STATE.cycleData.api : null };
  }
  if (STATE.cycleData.error && STATE.cycleData.error !== _cycleErrKey){
    _cycleErrKey = STATE.cycleData.error;
    if (window.sbLog) sbLog('error', '[情绪周期] ' + STATE.cycleData.error);
  }
  renderRelayTab();
}
async function nodesFetch(date){
  if (!STATE.series || !STATE.series.length) return;
  const seq = ++_nodesSeq;
  const bg = !!(STATE.nodesData && STATE.nodesData.doc);
  STATE.nodesData = { loading: !bg, error: null, api: null, doc: bg ? STATE.nodesData.doc : null };
  renderNodes();
  try {
    const r = await jget('/api/hotlist-jev/sector-nodes?days=30'
      + (date ? '&date=' + encodeURIComponent(date) : ''));
    if (seq !== _nodesSeq) return;
    STATE.nodesData = { loading: false,
      error: (r && r.ok === false) ? (r.reason || '数据暂不可用') : null, api: r, doc: (r && r.doc) || null };
  } catch (e) {
    if (seq !== _nodesSeq) return;
    STATE.nodesData = { loading: false,
      error: 'sector_nodes_read_failed: ' + (e && e.message ? e.message : e),
      api: null, doc: bg ? STATE.nodesData.doc : null };
  }
  renderNodes();
  renderKpis();
}
function nodesSet(key, val){ STATE.nodesUi[key] = val; STATE.nodesUi.open = {}; renderNodes(); }
function nodesClear(){ STATE.nodesUi = { node: '', q: '', open: {} };
  const bar = $('nodesFilterBar');
  const q = bar && bar.querySelector('input'); if (q) q.value = '';
  const sel = bar && bar.querySelector('select'); if (sel) sel.value = '';
  renderNodes(); }
function nodesToggle(b){ const o = STATE.nodesUi.open; o[b] = !o[b]; renderNodes(); }
// 量比柱（红）自比前日，2.0 封顶归一；缺=灰点（不插值）
function nodesSpark(series, maxN, volSeries){
  const volMap = {};
  (volSeries || []).forEach(p => { volMap[p[0]] = p[1]; });
  return '<div class="nodes-spark">' + (series || []).map((p, i) => {
    const n = p[1] || 0;
    const v = volMap[p[0]];
    const vTip = v == null ? '量比无数据' : `量比 ${v.toFixed(2)}（成员中位，对比昨日）`;
    const vBar = v == null
      ? '<i class="vol miss" title="' + esc(p[0]) + ' ' + n + ' 家 · ' + vTip + '"></i>'
      : `<i class="vol" style="height:${Math.max(2, Math.round(Math.min(v, 2) / 2 * 34))}px" title="${esc(p[0])} ${n} 家 · ${vTip}"></i>`;
    return `<div class="ns-col${i === (series || []).length - 1 ? ' today' : ''}"
      title="${esc(p[0])} ${n} 家"><div class="ns-pair"><i style="height:${Math.max(2, Math.round(n / maxN * 34))}px"></i>${vBar}</div>
      <b>${n}</b><span>${esc(String(p[0]).slice(5))}</span></div>`;
  }).join('') + '</div>';
}
function renderNodes(){
  const head = $('nodesHead'); if (!head) return;
  const d = STATE.nodesData || {};
  const doc = d.doc;
  if (d.error && doc && window.sbLog) sbLog('warn', '[板块节点] 后台刷新失败：' + d.error);
  if (d.error && !doc){
    if (window.sbLog) sbLog('error', '[板块节点] ' + d.error);
    head.innerHTML = '';
    $('nodesChips').innerHTML = ''; $('nodesTable').innerHTML = ''; $('nodesHint').textContent = '';
    return;
  }
  if (!doc){
    head.innerHTML = '<div class="lf-warn">该日无板块节点存档（盘后链未跑 / 非交易日）</div>';
    $('nodesChips').innerHTML = ''; $('nodesTable').innerHTML = ''; $('nodesHint').textContent = '';
    return;
  }
  if (doc.status === 'degraded' && window.sbLog)
    sbLog('warn', '[板块节点] 当日降级：' + ((doc.degraded || []).join('；') || '原因未记录'));
  head.innerHTML = '';
  const f = STATE.nodesUi;
  let rows = (doc.rows || []).slice();
  const dist = {};
  for (const r of rows) dist[r.node] = (dist[r.node] || 0) + 1;
  $('nodesChips').innerHTML = '<span class="k">节点分布</span>'
    + ['wzs', 'mainline', 'fermenting', 'brewing', 'weakening', 'collapse', 'ice', 'normal', 'unknown']
      .filter(k => dist[k])
      .map(k => '<span class="chip' + (f.node === k ? ' on' : '') + '" title="' + esc(NODE_TIP[k])
        + '" onclick="nodesSet(\'node\', \'' + k + '\')">' + NODE_CN[k] + ' ' + dist[k] + '</span>').join('');
  if (f.node) rows = rows.filter(r => r.node === f.node);
  // 节点下拉只同步 options 与当前值（防夺焦）
  const sel = $('nodesFilterBar') && $('nodesFilterBar').querySelector('select');
  if (sel){
    const cur = f.node || '';
    sel.innerHTML = '<option value="">节点 · 全部</option>'
      + ['wzs', 'mainline', 'fermenting', 'brewing', 'weakening', 'collapse', 'ice', 'normal', 'unknown']
        .map(k => `<option value="${k}"${cur === k ? ' selected' : ''}>${NODE_CN[k]}</option>`).join('');
  }
  if (f.q) rows = rows.filter(r => (r.board || '').includes(f.q)
    || ((r.leader || {}).name || '').includes(f.q));
  rows.sort((a, b) => (b.count || 0) - (a.count || 0) || (b.promN || 0) - (a.promN || 0));
  const maxN = Math.max(1, ...(doc.rows || []).map(r => r.count || 0));
  const meta = doc.meta || {};
  const body = rows.map(r => {
    const open = !!f.open[r.board];
    const delta = (r.prevCount != null && r.count != null) ? r.count - r.prevCount : null;
    const dtxt = delta == null ? '—' : (delta > 0 ? '+' + delta : String(delta));
    const dcol = delta == null ? 'var(--muted2)'
      : (delta > 0 ? '#dc2626' : delta < 0 ? '#16a34a' : 'var(--muted2)');
    const sh = r.ladderShape || (r.count == null ? null : { first: 0, two: 0, threePlus: 0 });
    const shTxt = sh ? `首 ${sh.first ?? 0} / 2板 ${sh.two ?? 0} / 3板+ ${sh.threePlus ?? 0}` : '—';
    const ld = r.leader;
    const ldUnsealed = ld && (ld.dayStatus
      ? ld.dayStatus !== 'sealed' : ld.leaderSealedToday === false);
    const ldTxt = ld ? esc(ld.name || ld.code || '?')
      + (ld.streak != null ? ' ' + ld.streak + '板'
        : ldUnsealed
          ? (ld.boards != null
            ? ` <span title="区间高度（截至最近封板日 ${esc(ld.poolDay || '?')}）；${ld.dayStatus === 'suspended' ? '今日停牌（不算断板）' : ld.dayStatus === 'unknown' ? '今日续断状态未知（日线数据缺失）' : (!ld.dayStatus && ld.leaderSealedToday === false) ? '续断状态未知' : '今日未封板'}，连板数无数据">`
              + (ld.days != null ? ld.days + '天' + ld.boards + '板' : ld.boards + '板') + '</span>'
            : ` <span style="color:var(--muted2)" title="${(!ld.dayStatus && ld.leaderSealedToday === false) ? '续断状态未知' : '今日未封板'}，区间高度无数据">高度不可考</span>`)
          : ' 板数?') : '—';
    // dayStatus 取 day_status_of（停牌不算断板）；旧档回落仅认显式 broken
    const ldState = ld ? (ld.dayStatus || ((ld.leaderSealedToday === true || ld.streak != null) ? 'sealed' : 'unknown')) : null;
    const ls = ldState === 'broken'
      ? ' <span class="badge b-red" title="该龙一今日未封板（断板反包候选）；区间高度见左侧高度位">断板</span>'
      : ldState === 'sealed'
        ? (ld.streak != null && ld.streak >= 2
          ? ' <span class="badge b-green" title="该龙一今日续板（真连板 ' + ld.streak + '）">续</span>'
          : ld.streak == null
            ? ' <span class="badge b-gray" title="今日封板，连板数未知">?</span>' : '')
        : ldState === 'suspended' ? ' <span class="badge b-gray" title="停牌不算断板">停</span>'
        : ldState === 'unknown' ? ' <span class="badge b-gray" title="日线数据缺失">?</span>' : '';
    const prom = r.promN == null ? '—' : r.promN
      + ((r.promGe2 != null && r.promGe2 > 0) ? `<span style="color:var(--muted2)">（≥2板 ${r.promGe2}）</span>` : '')
      + ((r.promOutOfPoolN != null && r.promOutOfPoolN > 0)
        ? ` <span class="badge b-gray" title="池外晋级 ${r.promOutOfPoolN} 家（昨日未入池、今日封板）">池外+${r.promOutOfPoolN}</span>` : '');
    const ztxt = (r.brokenN == null ? '—' : '断 ' + r.brokenN)
      + ' / ' + (r.zhabanN == null ? '—' : '炸 ' + r.zhabanN);
    const nd = NODE_CN[r.node] || r.node;
    const tip = NODE_TIP[r.node] || '';
    const prevTip = r.prevNode ? `；昨日节点=${NODE_CN[r.prevNode]}` : '';
    const basis = (r.basis || []).join('；');
    const agg = r.aggN10;
    const aggTxt = agg == null ? '—' : (agg.pctMean == null
      ? `缺棒${agg.missingN}/${agg.memberN}` : (agg.pctMean > 0 ? '+' : '') + agg.pctMean.toFixed(2) + '%');
    const aggCol = agg == null || agg.pctMean == null ? 'var(--muted2)'
      : (agg.pctMean > 0 ? '#dc2626' : agg.pctMean < 0 ? '#16a34a' : 'var(--muted2)');
    const aggTip = agg == null ? '当日无活跃股聚合数据'
      : `近${agg.windowDays}日活跃股平均涨幅 · 成员${agg.memberN}只 · 有行情${agg.quotedN}只 · 缺${agg.missingN}只`
        + (agg.amountSum != null ? ` · 成交额合计 ${(agg.amountSum / 1e8).toFixed(2)} 亿` : ' · 成交额无数据')
        + (agg.amountMemberRatio != null ? ` · 量比中位 ${agg.amountMemberRatio}（对比昨日）` : '')
        + ` · 红盘率${agg.redRatio == null ? '—' : Math.round(agg.redRatio * 100) + '%'}`;
    const st = r.aggStatic;
    let stTxt = '—', stCol = 'var(--muted2)', stTip = '当日无全成分聚合数据';
    if (st && st.mapped === false){
      stTxt = '未收录'; stTip = '板块库未收录该板块成分';
    } else if (st && st.mapped === true){
      if (st.pctMean != null){
        stTxt = (st.pctMean > 0 ? '+' : '') + st.pctMean.toFixed(2) + '%';
        stCol = st.pctMean > 0 ? '#dc2626' : st.pctMean < 0 ? '#16a34a' : 'var(--muted2)';
      } else if (st.reason){
        stTxt = '空'; stTip = '该板块成分当日无行情数据';
      } else {
        stTxt = `缺棒${st.missingN}/${st.memberN}`;
      }
      stTip = `全成分平均涨幅（${(st.industries || []).join('+') || '?'}）· 成员${st.memberN ?? '?'}只`
        + ` · 红盘率${st.redRatio == null ? '—' : Math.round(st.redRatio * 100) + '%'}`;
    }
    return `<tr class="lg-row${open ? ' open' : ''}" onclick="nodesToggle('${js(r.board)}')">
      <td><span class="lg-caret" onclick="event.stopPropagation(); nodesToggle('${js(r.board)}')">▶</span>${esc(r.board)}</td>
      <td class="num">${r.count ?? '-'}</td>
      <td class="num" style="color:${dcol}">${dtxt}</td>
      <td class="num" style="color:var(--muted)">${shTxt}</td>
      <td>${ldTxt}${ls}${layerBadges(ld && ld.spaceAnchor, ld && ld.reboundCandidates, ld && ld.code)}</td>
      <td class="num" style="color:var(--muted)">${ztxt}</td>
      <td class="num">${prom}</td>
      <td class="num" style="color:${aggCol}" title="${esc(aggTip)}">${aggTxt}</td>
      <td class="num" style="color:${stCol}" title="${esc(stTip)}">${stTxt}</td>
      <td><span class="badge ${NODE_BADGE[r.node] || 'b-gray'}" title="${esc(tip + prevTip)}（按当日收盘数据确定）">${nd}</span></td>
      <td class="nd-basis" style="color:var(--muted)" title="${esc(bizTip(basis))}">${esc(bizTip(basis))}</td></tr>`
      + (open ? `<tr class="lg-detail"><td colspan="11"><div class="lg-card" onclick="event.stopPropagation()">
          <div class="lg-head"><div class="lg-title">${esc(r.board)} · 判定依据（确定性规则，收盘定档）</div></div>
          <div style="font-size:12px;color:var(--muted)">近 ${((r.countSeries || []).length)} 日封板家数（蓝，旧→新，末根=今日）· 成员量比中位（红，对比昨日，柱高以 2.0 封顶，灰点=无数据）——量能观察位，不进判据</div>
          ${nodesSpark(r.countSeries, maxN, r.volSeries)}
          <div style="margin-top:8px">依据：${(r.basis || []).map(b => esc(bizTip(b))).join('；')}</div>
          ${layerRolesLine(ld, ld && ld.spaceAnchor, ld && ld.reboundCandidates, ld && ld.code)}
          ${((r.notes || []).length) ? '<div style="margin-top:4px;color:#b45309">注记：' + (r.notes || []).map(esc).join('；') + '</div>' : ''}
          ${nodesAggCard(r)}
          <div style="margin-top:4px;color:var(--muted)">昨日节点：${r.prevNode ? esc(NODE_CN[r.prevNode]) : '—'}
            · 昨日龙一今日状态：${r.leaderState ? esc(NODE_STATE_CN[r.leaderState]) : '—'}
            · 昨日龙一：${r.prevLeader ? esc(r.prevLeader.name || r.prevLeader.code || '—') : '—'}
            · 家数分位：${r.countPct == null ? '不可算' : 'P' + Math.round(r.countPct * 100)}
            · 板内炸板（昨日 ${r.prevZhabanN == null ? '—' : r.prevZhabanN}）
            · 指数锚：未接入（二期）——聚合锚≠板块指数锚</div>
        </div></td></tr>` : '');
  }).join('');
  $('nodesTable').innerHTML = `<tr><th>板块</th><th>家数</th><th>Δ较昨</th><th>梯队（首/2/3板+）</th>
    <th>龙头</th><th>断板 / 板内炸板</th><th>晋级</th><th>聚合涨幅</th><th>全成分</th><th>节点</th><th>依据</th></tr>`
    + (body || '<tr><td colspan="11" class="empty">无板块行（筛选过严或当日无存档）</td></tr>');
  $('nodesHint').textContent = `共 ${(doc.rows || []).length} 板块 · ${doc.version || 'v1'} 收盘定档`
    + (meta.prevDate ? ` · 昨日节点链自 ${meta.prevDate}` : ' · 昨日节点不可考')
    + (meta.aggVersion ? ' · 活跃股聚合（对照读数）' : '')
    + (meta.aggStaticVersion ? ` · 全成分聚合 ${meta.aggStaticVersion}（已映射 ${meta.staticMapped ?? '?'}/${(meta.staticMapped ?? 0) + (meta.staticUnmapped ?? 0)} 板块，未收录=产业库无此题材）` : '');
}
// 影子聚合展开卡：活跃股 vs 全成分对照，红盘率差=扩散观察
function nodesAggCard(r){
  const a = r.aggN10;
  const s = r.aggStatic;
  if (!a && !s) return '';
  const fmt = x => x == null || x.pctMean == null
    ? (x == null ? '当日未算' : `缺棒 ${x.missingN}/${x.memberN}（无可用行情）`)
    : `均 ${(x.pctMean > 0 ? '+' : '') + x.pctMean.toFixed(2)}% · 中位 ${(x.pctMedian > 0 ? '+' : '') + (x.pctMedian || 0).toFixed(2)}%`
      + ` · 红盘 ${x.redRatio == null ? '—' : Math.round(x.redRatio * 100)}% · 成员 ${x.memberN}（有行情 ${x.quotedN} / 缺棒 ${x.missingN}）`;
  const amt = x => x && x.amountSum != null
    ? `<div style="font-size:12px;margin-top:2px"><b>成交额</b> ${(x.amountSum / 1e8).toFixed(2)} 亿元`
      + ` · 有额成员 ${x.amountQuotedN}`
      + (x.amountMemberRatio != null ? ` · 成员量比中位 ${x.amountMemberRatio}（对比昨日）` : ' · 量比无数据')
      + (x.amountAbsentN ? ` · ${x.amountAbsentN} 只当日无成交数据` : '')
      + '（对照读数）</div>'
    : (x && x.amountSum === null && x.amountQuotedN === 0 && x.quotedN > 0
      ? '<div style="font-size:12px;margin-top:2px;color:var(--muted2)"><b>成交额</b> 无数据（当日无成交额读数）</div>' : '');
  const line = (label, x, sub) => x ? `<div style="font-size:12px;margin-top:2px"><b>${label}</b> ${fmt(x)}</div>
      <div style="font-size:11px;color:var(--muted)">${sub}</div>` : '';
  const activeLine = line('活跃股聚合', a,
    `近${a ? a.windowDays : '?'}日涨停并集（对照读数）`);
  let staticLine = '';
  if (s && s.mapped === true && s.pctMean != null){
    staticLine = line('全成分聚合', s,
      `韭研产业库（${(s.industries || []).join('+') || '?'}）· 批次 ${((s.batchDates || []).join('/') || '?')} · 关联强度中位 ${s.sharesMedian ?? '—'}（含低关联股权股）`);
  } else if (s && s.mapped === false){
    staticLine = `<div style="font-size:12px;margin-top:2px;color:var(--muted2)"><b>全成分聚合</b> ${s.reason || '产业库未收录'}</div>`;
  } else if (s){
    staticLine = `<div style="font-size:12px;margin-top:2px;color:var(--muted2)"><b>全成分聚合</b> ${s.reason || '成分快照为空/缺棒'}</div>`;
  }
  let spread = '';
  if (a && a.redRatio != null && s && s.mapped === true && s.redRatio != null){
    const diff = Math.round((s.redRatio - a.redRatio) * 100);
    spread = `<div style="font-size:12px;margin-top:4px">扩散对照：活跃红盘 ${Math.round(a.redRatio * 100)}% vs 全成分红盘 ${Math.round(s.redRatio * 100)}%`
      + `（差 ${diff > 0 ? '+' : ''}${diff}pp ${diff >= 0 ? '· 全成分不弱于活跃股（普涨/轮动接替）' : '· 强度集中于活跃股（独角戏未扩散）'}）</div>`;
  }
  return `<div style="margin-top:8px;padding:6px 8px;background:var(--bg2,rgba(0,0,0,.03));border-radius:6px">
    <div style="font-size:12px;color:var(--muted)">聚合锚对照（对照读数）</div>
    ${activeLine}${a ? amt(a) : ''}${staticLine}${spread}
  </div>`;
}

function tlRefresh(){
  tlRenderBanner();
  tlRenderBoards();
  tlRenderBar();
  tlRenderRows();
}

function leaderStatusNotice(tag, d, emptyMsg, sbKey){
  let level = '', msg = '';
  if (d){
    const hasRows = (d.rows || []).length > 0;
    if (d.error){
      level = hasRows ? 'warn' : 'error';
      msg = tag + (hasRows ? '后台刷新失败：' + d.error + '（展示上次成功数据）' : d.error);
    } else if ((d.doc || {}).no_data){
      level = 'warn'; msg = tag + emptyMsg;
    }
  }
  const key = level + '\n' + msg;
  if (msg && key !== STATE[sbKey] && window.sbLog) sbLog(level, msg);
  STATE[sbKey] = key;
}
function tlRenderBanner(){
  leaderStatusNotice('[题材龙头] ', STATE.tlData,
    '该日无题材龙头投喂记录（17:30 槽位未跑 / 非交易日，或早于投产日 2026-10-08）', '_tlSbKey');
}
function tlRenderBoards(){
  const el = $('tlBoardRow'); if (!el) return;
  const f = STATE.tlUi;
  const pool = tlRows().filter(r => tlMatches(r, Object.assign({}, f, { board: '' })));
  const dist = {};
  for (const r of pool){ const b = r.board || '未分板块'; dist[b] = (dist[b] || 0) + 1; }
  const arr = Object.entries(dist).sort((a, b) => b[1] - a[1]);
  const top = arr.slice(0, 10), rest = arr.length - top.length;
  el.innerHTML = '<span class="k">板块分布</span>'
    + top.map(kv => '<span class="chip' + (f.board === kv[0] ? ' on' : '')
        + '" title="点击筛选该板块" onclick="tlBoard(' + JSON.stringify(kv[0]).replace(/"/g, '&quot;')
        + ')">' + esc(kv[0]) + ' ' + kv[1] + '</span>').join('')
    + (rest > 0 ? '<span class="chip plain">其他 ' + rest + ' 类</span>' : '');
}

function tlSel(label, key, opts){
  const cur = STATE.tlUi[key];
  const list = [['', label + ' · 全部']].concat(opts);
  return '<select title="' + esc(label) + '筛选" onchange="tlSet(\'' + key + '\', this.value)">'
    + list.map(kv => '<option value="' + esc(kv[0]) + '"' + (cur === kv[0] ? ' selected' : '')
      + '>' + esc(kv[1]) + '</option>').join('') + '</select>';
}
function tlRenderBar(){
  const bar = $('tlFilterBar'); if (!bar) return;
  const ae = document.activeElement;
  if (ae && bar.contains(ae) && (ae.tagName === 'INPUT' || ae.tagName === 'SELECT')) return;
  const rows = tlRows();
  if (!rows.length){ bar.innerHTML = ''; return; }
  const boards = Array.from(new Set(rows.map(r => r.board || '未分板块')))
    .sort((a, b) => a.localeCompare(b)).map(v => [v, v]);
  bar.innerHTML =
    '<input class="lf-q" placeholder="搜代码 / 名称 / 板块…" value="' + esc(STATE.tlUi.q)
      + '" oninput="tlQ(this.value)">'
    + tlSel('板块', 'board', boards)
    + tlSel('周期', 'cycle', Object.entries(TL_CYCLE_CN))
    + tlSel('档位', 'choice', Object.entries(TL_CHOICE_CN))
    + tlSel('题材深度', 'stage', Object.entries(TL_DEPTH_CN))
    + tlSel('延续性', 'cont', Object.entries(TL_CONT_CN))
    + tlSel('空间', 'head', Object.entries(TL_HEAD_CN))
    + tlSel('结局', 'outcome', [['sealed', '续板'], ['broken', '未续'], ['pending', '待结算（等次日）']])
    + '<button onclick="tlClear()">清除筛选</button>'
    + '<span id="tlPagerHost" style="margin-left:auto;display:inline-flex;align-items:center;gap:10px"></span>';
}

function tlRenderRows(){
  const el = $('tlTable'); if (!el) return;
  const d = STATE.tlData || {};
  const f = STATE.tlUi;
  // 加载态仅无旧数据时占整行；后台刷新走旧数据
  if (d.loading && !(d.rows || []).length){
    el.innerHTML = '<tr><td class="empty">题材龙头投喂加载中…</td></tr>';
    const ph0 = $('tlPagerHost'); if (ph0) ph0.innerHTML = '';
    return;
  }
  if (d.error && !(d.rows || []).length){
    el.innerHTML = '<tr><td class="empty">数据加载失败（并非区间内没有记录）</td></tr>';
    const ph1 = $('tlPagerHost'); if (ph1) ph1.innerHTML = ''; return;
  }
  const doc = d.doc || {};
  if (doc.no_data){
    el.innerHTML = '<tr><td class="empty">' + esc(selectedDate() || '所选日期')
      + ' 无题材龙头判定记录（当日 17:30 任务未运行 / 非交易日，或早于功能上线）</td></tr>';
    const ph2 = $('tlPagerHost'); if (ph2) ph2.innerHTML = ''; return;
  }
  const rows = tlSorted(tlFiltered());
  const pg = relayPageSlice(rows, f.page);
  f.page = pg.page;
  const th = (label, key) => '<th class="sortable" onclick="tlSortBy(\'' + key + '\')">'
    + esc(label) + sortMark(STATE.tlSort, key) + '</th>';
  el.innerHTML = '<tr>' + th('日期', 'date') + th('代码', 'code') + th('名称', 'name')
    + th('板块', 'board') + '<th>周期</th>' + th('连板', 'streak') + th('封板', 'time') + th('家数', 'boardN')
    + '<th>续板概率</th><th>档位</th><th>题材深度</th><th>延续性</th><th>空间</th>'
    + '<th>催化</th><th>身位</th><th title="事件/新闻/题材证据与监管风险徽章（悬停看明细）">事件</th>'
    + '<th>结局</th></tr>'
    + (pg.rows.length ? pg.rows.map(r => tlRowHtml(r, f)).join('')
      : '<tr><td class="empty" colspan="17">无匹配龙头（调整区间或筛选条件）</td></tr>');
  const ph = $('tlPagerHost'); if (ph) ph.innerHTML = tlPager(pg.page, pg.total);
  regEnsureDates(pg.rows.map(r => r.tradingDate), tlRenderRows);
}
function tlPager(page, total){
  const nav = total > 1
    ? '<button onclick="tlPage(' + (page - 1) + ')"' + (page <= 1 ? ' disabled' : '') + '>‹ 上一页</button>'
      + '<select class="pgjump" title="跳页" onchange="tlPage(parseInt(this.value,10))">'
      + Array.from({length: total}, (_, i) => '<option value="' + (i + 1) + '"'
        + (page === i + 1 ? ' selected' : '') + '>第 ' + (i + 1) + ' / ' + total + ' 页</option>').join('')
      + '</select>'
      + '<button onclick="tlPage(' + (page + 1) + ')"' + (page >= total ? ' disabled' : '') + '>下一页 ›</button>'
    : '';
  return '<span class="pager" id="tlPagerEl">' + nav + '<span class="cnt">共 ' + total + ' 页</span></span>';
}
// 分轨徽章：主板 main/双创 growth；缺 segment 标 legacy
function tlSegBadge(r){
  const s = r.segmentLabel || r.segment;
  if (!s) return '';
  const cn = s === 'main' ? '主板' : s === 'growth' ? '双创' : '旧版';
  const tip = s === 'main' ? '主板轨龙一（60/000-003）'
    : s === 'growth' ? '双创轨龙一（创业板/科创板）'
    : '早期历史日期：未分主板/双创轨';
  return '<span class="badge ' + (s === 'main' ? 'b-blue' : s === 'growth' ? 'b-purple' : 'b-gray')
    + '" title="' + esc(tip) + '">' + cn + '</span>';
}
function tlCycleBadge(r){
  // 状态机未覆盖如实 '-'；jev 三层并列不仲裁
  if (!r.cycleState) return '<span style="color:var(--muted2)">-</span>';
  let tip = '板块情绪周期状态';
  if (r.cycleState === 'terminal'){
    tip = '上一轮周期已结束（' + esc(String(r.cycleTerminatedOn || '?'))
      + '）；此后板块新行情属新一轮周期';
  } else {
    tip += (r.cycleMigrated ? '；今日迁移' : '')
      + (r.cycleTrigger ? '（触发：' + esc(r.cycleTrigger) + '）' : '')
      + '；' + (TL_CYCLE_TIP[r.cycleState] || '');
  }
  const cls = TL_CYCLE_BADGE[r.cycleState] || 'b-gray';
  // cycleRound 0 起始，≥1 显「·第N+1轮」
  const roundN = Number(r.cycleRound || 0);
  const label = (TL_CYCLE_CN[r.cycleState] || r.cycleState)
    + (roundN >= 1 ? '·第' + (roundN + 1) + '轮' : '');
  const st = '<span class="badge ' + cls + '" title="' + esc(tip) + '">' + esc(label) + '</span>';
  const reb = r.leaderRebound
    ? ' <span class="badge b-red" title="'
      + esc('当日新龙反包：观察池内空间龙一收盘封板'
        + (r.reboundPopularity
           ? '；反包成色：'
             + ({dragon_confirm: '新龙确立', one_day_pop: '单日反抽'}[r.reboundPopularity]
                || r.reboundPopularity)
             + (r.reboundPopularityConfidence != null
                ? '（置信 ' + r.reboundPopularityConfidence + '）' : '')
             : ''))
      + '">新龙</span>' : '';
  return st + reb;
}
// 只出窄徽章（事件/新闻/题材），完整文本进 tooltip
function evidenceCellHtml(r, regDate){
  const evTitles = r.evidenceEventTitles || [];
  const evTags = r.evidenceKwordTags || [];
  const evNews = r.evidenceNewsTitles || [];
  const evTitleBadge = evTitles.length
    ? ' <span class="tl-ev" title="' + esc(evTitles.join('\n')) + '">+' + evTitles.length + '事件</span>'
    : '';
  const evNewsBadge = evNews.length
    ? ' <span class="tl-ev" title="' + esc(evNews.join('\n')) + '">+' + evNews.length + '新闻</span>'
    : '';
  const evTagBadge = evTags.length
    ? ' <span class="tl-ev" title="' + esc(evTags.join(' / ')) + '">+题材' + evTags.length + '</span>'
    : '';
  const base = r.evidenceIndustry || r.evidenceBoardResolved || evTags.length
      ? (evTitleBadge + evNewsBadge + evTagBadge
        || '<span class="badge b-gray" title="已归属板块，但当日无事件/新闻/题材证据">-</span>')
      : (r.evidenceMissingReason
        ? badge(TL_GATE_CN[r.evidenceMissingReason] || r.evidenceMissingReason, 'b-amber')
        : '<span class="badge b-gray">-</span>');
  // 日期语义：题材龙头=当日档；竞价龙头=corpusState.prevDate（T−1）
  const reg = regDate ? kplRegBadges(r.code, regDate, '监管（' + regDate + '）：') : '';
  return reg ? base + ' ' + reg : base;
}
function tlRowHtml(r, f){
  const p = tlProb(r);
  const open = f.openKey === tlKey(r);
  const outKey = tlOutcomeKey(r);
  const outcome = (outKey === 'pending'
    ? badge('待结算', 'b-gray')
    : (outKey === 'sealed' ? badge('续板', 'b-green') : badge('未续', 'b-red')));
  const choiceTip = [TL_CHOICE_RANGE[r.choice] ? '续板概率区间 ' + TL_CHOICE_RANGE[r.choice] : '',
    tlConfTip(r, 'leader_nextday_continue')].filter(Boolean).join('；');
  const choice = badge(TL_CHOICE_CN[r.choice] || r.choice || '-',
    r.choice === 'high_ge65' ? 'b-red' : r.choice === 'mid_45_65' ? 'b-amber'
      : r.choice === 'insufficient' ? 'b-gray' : 'b-blue', choiceTip);
  const stage = badge(r.themeSpeculationDepth
      ? (TL_DEPTH_CN[r.themeSpeculationDepth] || r.themeSpeculationDepth)
      : (TL_STAGE_CN[r.catalystStage] || r.catalystStage || '-'),
    r.themeSpeculationDepth ? (TL_DEPTH_BADGE[r.themeSpeculationDepth] || 'b-gray') : 'b-gray',
    tlConfTip(r, 'theme_speculation_depth'));
  const contCell = badge(TL_CONT_CN[r.themeContinuation] || r.themeContinuation || '-',
      TL_CONT_BADGE[r.themeContinuation] || 'b-gray', tlConfTip(r, 'theme_continuation'));
  const headCell = badge(TL_HEAD_CN[r.leaderHeadroom] || r.leaderHeadroom || '-',
      TL_HEAD_BADGE[r.leaderHeadroom] || 'b-gray', tlConfTip(r, 'leader_headroom'));
  const hardCell = badge(TL_HARD_CN[r.leaderCatalystHardness] || r.leaderCatalystHardness || '-',
      TL_HARD_BADGE[r.leaderCatalystHardness] || 'b-gray', tlConfTip(r, 'leader_catalyst_hardness'));
  const seatCell = badge(TL_SEAT_CN[r.leaderSeatDurability] || r.leaderSeatDurability || '-',
      TL_SEAT_BADGE[r.leaderSeatDurability] || 'b-gray', tlConfTip(r, 'leader_seat_durability'));
  const evid = evidenceCellHtml(r, r.tradingDate);   // 监管徽章=当日档
  const dkey = js(r.tradingDate || '');
  return '<tr class="lg-row' + (open ? ' open' : '')
      + (STATE.relayFocus === r.tradingDate ? ' focus' : '')
      + '" onclick="tlRow(\'' + dkey + '\')">'
    + '<td class="num"><span class="lg-caret" title="展开/收起判定日志"'
      + ' onclick="event.stopPropagation(); tlToggle(\'' + js(tlKey(r)) + '\')">▶</span>'
      + esc((r.tradingDate || '').slice(5)) + '</td>'
    + '<td>' + esc(r.code) + '</td>'
    + '<td>' + esc(r.name || '') + layerBadges(r.spaceAnchor, r.reboundCandidates, r.code) + '</td>'
    + '<td>' + esc(r.board || '-') + tlSegBadge(r) + '</td>'
    + '<td>' + tlCycleBadge(r) + '</td>'
    + '<td class="num"' + (r.leaderSealedToday === false
        ? ' title="v13 龙一排序：当日封板独占旗位；现役连板最高 → 区间高度（N天M板）→ 首封最早 → 10日涨幅。反包候选须此前高度≥2 且当日未跌停；10日涨幅 '
          + (r.gain10 != null ? esc(r.gain10) + '%' : '无数据') + '"'
        : r.dayStatus === 'suspended'
          ? ' title="今日停牌（无交易），连板数不适用；区间高度见题材梯队表"'
          : r.dayStatus === 'unknown'
            ? ' title="今日续断状态未知（日线数据缺失），连板数留空"'
            : '') + '>' + ((r.leaderSealedToday === false || r.dayStatus === 'suspended' || r.dayStatus === 'unknown')
        ? '' : (r.streak == null ? '-' : esc(String(r.streak)))) + '</td>'
    + '<td class="num">' + esc(r.time || '-') + '</td>'
    + '<td class="num">' + (r.boardN == null ? '-' : esc(String(r.boardN))) + '</td>'
    + '<td class="num" title="封板概率＝模型四档概率加权换算"><b>' + p.text + '</b></td>'
    + '<td>' + choice + '</td>'
    + '<td>' + stage + '</td><td>' + contCell + '</td><td>' + headCell + '</td>'
    + '<td>' + hardCell + '</td><td>' + seatCell + '</td>'
    + '<td>' + evid + '</td><td>' + outcome + '</td></tr>'
    + (open ? '<tr class="lg-detail"><td colspan="17">' + tlDetailHtml(r) + '</td></tr>' : '');
}

function tlOpenRow(){
  const k = STATE.tlUi.openKey;
  if (!k) return null;
  return tlRows().find(r => tlKey(r) === k) || null;
}
function tlNarrOf(key){
  const store = STATE.tlNarr || {};
  return store[key] && store[key] !== null ? store[key] : null;
}
function tlEntryReq(r){
  const got = tlNarrOf(tlKey(r)) || {};
  if (got.error != null) return { state: null, model: r.model != null ? r.model : null,
    questions: { _err: '语料拉取失败：' + got.error + '（收起后重开该行可重试）' } };
  return { state: got.narrative != null ? got.narrative : null,
           model: r.model != null ? r.model : null,
           questions: got.questionsRaw != null ? got.questionsRaw
             : { _note: '该存档未落 questionsRaw（旧文档）' } };
}
function tlEntryResp(r){
  const got = tlNarrOf(tlKey(r)) || {};
  if (got.responseRaw) return got.responseRaw;
  return { _note: 'responseRaw 未存档（成功路径仅存解析结果；envelope 原文见 CF AI Gateway 日志）',
           answers: { leader_nextday_continue: { choice: r.choice, probabilities: r.probabilities } },
           modelAnswers: { leader_nextday_continue: { choice: r.modelChoice,
             probabilities: r.modelProbabilities } },
           gate: r.gate || null, catalystStage: r.catalystStage,
           evidenceMissing: r.evidenceMissing, evidenceMissingReason: r.evidenceMissingReason,
           model: r.model, usage: r.usage };
}
function tlDetailDoc(r){
  const got = tlNarrOf(tlKey(r)) || {};
  const doc = Object.assign({}, r);
  if (got.narrative != null) doc.narrative = got.narrative;
  if (got.questionsRaw != null) doc.questionsRaw = got.questionsRaw;
  if (got.responseRaw != null) doc.responseRaw = got.responseRaw;
  return doc;
}
function tlMode(m, ev){
  if (ev) ev.stopPropagation();
  STATE.tlUi.mode = m;
  tlRenderRows();
}
function tlFilter(side, v){
  const ui = STATE.tlUi;
  if (side === 'req') ui.q1 = v; else ui.q2 = v;
  tlRedrawTrees();
}
function tlRedrawTrees(){
  const r = tlOpenRow(); if (!r) return;
  const ui = STATE.tlUi;
  const a = $('tlReqTree'), b = $('tlRespTree');
  if (a) a.innerHTML = treeHtml(tlEntryReq(r), ui.q1 || '');
  if (b) b.innerHTML = treeHtml(tlEntryResp(r), ui.q2 || '');
}
function tlCopy(what, ev){
  if (ev) ev.stopPropagation();
  const r = tlOpenRow(); if (!r) return;
  const txt = JSON.stringify(what === 'doc' ? tlDetailDoc(r)
    : what === 'req' ? tlEntryReq(r) : tlEntryResp(r), null, 2);
  copyText(txt, ev.currentTarget);
}
function tlDetailHtml(r){
  const ui = STATE.tlUi;
  const mode = ui.mode || 'detail';
  const loading = tlNarrOf(tlKey(r)) === null;
  const st = r.status || '-';
  const stColor = st === 'ok' ? '#16a34a' : st === 'degraded' ? '#a16207' : '#dc2626';
  const u = r.usage || {};
  const outKey = tlOutcomeKey(r);
  const outTxt = outKey === 'pending' ? '待结算'
    : (outKey === 'sealed' ? '续板' : '未续');
  const outColor = outKey === 'pending' ? 'var(--muted)' : outKey === 'sealed' ? '#16a34a' : '#dc2626';
  const gated = r.gate && r.gate.applied;
  const tKey = tlKey(r);
  const anyBusy = !!STATE.rerunBusy;
  const busy = STATE.rerunBusy === tKey;
  // 重跑入口 busy 全局禁用防并发
  const rerunBtnHtml = '<button class="rerun"'
    + (busy ? ' disabled'
        : anyBusy ? ' disabled title="另有重跑进行中，请稍候"'
        : ' title="AI 重新判定该龙头"')
    + ' onclick="event.stopPropagation(); tlRerun(\'' + js(tKey) + '\')">'
    + (busy ? '重跑中…' : '重跑') + '</button>';
  const rm = (STATE.rerunMsg && STATE.rerunMsg.key === tKey)
    ? '<div class="prov" style="margin:10px 0 0;color:'
      + (STATE.rerunMsg.ok ? 'var(--green)' : 'var(--amber)') + '">'
      + esc(STATE.rerunMsg.text) + '</div>' : '';
  const head = '<div class="lg-head"><div class="lg-title">🕐'
    + esc(r.tradingDate || '') + ' · ' + esc(r.name || '') + '（' + esc(r.code) + '）· '
    + esc(r.board || '-')
    + '<span class="lg-asof">' + esc(r.computedAt || '') + '</span></div>'
    + '<div class="lg-toggle">' + rerunBtnHtml
    + '<button class="' + (mode === 'detail' ? 'on' : '')
    + '" onclick="tlMode(\'detail\', event)">详细信息</button>'
    + '<button class="' + (mode === 'raw' ? 'on' : '')
    + '" onclick="tlMode(\'raw\', event)">原始 JSON</button></div></div>';
  const meta = '<div class="lg-meta">'
    + '<div><div class="k">持续时间</div><div class="v">'
    + (r.latencyMs != null ? esc(String(r.latencyMs)) + ' ms' : '-') + '</div></div>'
    + '<div><div class="k">输入 tokens</div><div class="v">'
    + (u.input_tokens != null ? Number(u.input_tokens).toLocaleString() : '-') + '</div></div>'
    + '<div><div class="k">输出 tokens</div><div class="v">'
    + (u.output_tokens != null ? Number(u.output_tokens).toLocaleString() : '-') + '</div></div>'
    + '<div><div class="k">状态</div><div class="v" style="color:' + stColor + '">'
    + esc(st) + '</div></div>'
    + '<div><div class="k">版本</div><div class="v" title="本次判定的规则版本；不同版本判据不同，结果不宜直接对比">'
    + esc(r.questionSetVersion || '旧代') + '</div></div>'
    + (gated ? '<div><div class="k">证据门</div><div class="v" style="color:#a16207">'
        + esc(TL_GATE_CN[(r.gate || {}).reason] || (r.gate || {}).reason || '-')
        + '</div></div>' : '')
    + (r.errorCode ? '<div><div class="k">错误码</div><div class="v" style="color:#dc2626">'
        + esc(r.errorCode) + '</div></div>' : '')
    + '</div>';
  let body;
  if (mode === 'raw'){
    body = '<div class="lg-raw"><div class="lg-phead" style="border-bottom:none;padding:10px 0 0">'
      + '<b>存档文档 JSON（原始）</b>'
      + '<button class="lg-copy" onclick="tlCopy(\'doc\', event)">⧉ 复制</button></div>'
      + '<pre>' + esc(JSON.stringify(tlDetailDoc(r), null, 2)) + '</pre></div>';
  } else if (loading){
    body = '<div class="lg-empty" style="padding:18px">投喂语料载入中…</div>';
  } else {
    body = '<div class="lg-panels">'
      + '<div class="lg-panel"><div class="lg-phead"><b>请求</b>'
      + '<span class="st">state+model+questions</span>'
      + '<button class="lg-copy" onclick="tlCopy(\'req\', event)">⧉ 复制</button></div>'
      + '<input class="lg-filter" placeholder="筛选 JSON..." value="' + esc(ui.q1 || '')
      + '" oninput="tlFilter(\'req\', this.value)">'
      + '<div class="lg-tree" id="tlReqTree">' + treeHtml(tlEntryReq(r), ui.q1 || '') + '</div></div>'
      + '<div class="lg-panel"><div class="lg-phead"><b>响应</b>'
      + '<span class="dot" style="background:' + stColor + '"></span>'
      + '<span class="st">' + esc(st) + '</span>'
      + '<button class="lg-copy" onclick="tlCopy(\'resp\', event)">⧉ 复制</button></div>'
      + '<input class="lg-filter" placeholder="筛选 JSON..." value="' + esc(ui.q2 || '')
      + '" oninput="tlFilter(\'resp\', this.value)">'
      + '<div class="lg-tree" id="tlRespTree">' + treeHtml(tlEntryResp(r), ui.q2 || '') + '</div></div>'
      + '</div>';
  }
  const overridden = r.modelChoice && r.modelChoice !== r.choice;
  const warn = overridden
    ? '<div class="prov" style="margin:10px 0 0;color:var(--amber)">证据门覆盖：模型原答 '
      + esc(TL_CHOICE_CN[r.modelChoice] || r.modelChoice) + ' → 采纳 '
      + esc(TL_CHOICE_CN[r.choice] || r.choice) + '（'
      + esc((r.gate || {}).label || TL_GATE_CN[(r.gate || {}).reason] || '证据缺失')
      + '）；原始答案已存档备查</div>' : '';
  const err = r.errorCode
    ? '<div class="prov" style="margin:10px 0 0;color:var(--red)">调用异常 '
      + esc(r.errorCode) + '：' + esc(r.errorDetail || '') + '</div>' : '';
  const foot = '<div class="lg-foot">'
    + '<span><span class="k">模型</span> <code>' + esc(r.model || '-') + '</code></span>'
    + '<span><span class="k">来源</span> <code>'
    + esc(TL_ORIGIN_CN[r.sampleOrigin] || r.sampleOrigin || '-') + '</code></span>'
    + '<span><span class="k">题集版本</span> <code>' + esc(r.questionSetVersion || '-') + '</code></span>'
    + '</div>';
  return '<div class="lg-card" onclick="event.stopPropagation()">' + head + layerRolesLine(
    { name: r.name, code: r.code, days: r.days, boards: r.boards, gain10: r.gain10 },
    r.spaceAnchor, r.reboundCandidates, r.code) + meta + rm + warn + err
    + body + foot + '</div>';
}
function tlRow(date){
  relayRow(date);
  tlRenderRows();
}
function tlToggle(key){
  const ui = STATE.tlUi;
  if (ui.openKey === key){ ui.openKey = null; ui.q1 = ''; ui.q2 = ''; tlRenderRows(); return; }
  ui.openKey = key; ui.q1 = ''; ui.q2 = '';
  tlRenderRows();
  const r = tlRows().find(x => tlKey(x) === key);
  if (r && !STATE.tlNarr[key]) void tlLoadNarrative(r);
}
// 单龙头-日重跑：confirm（≈5-6K tokens）→防并发→POST /theme-leaders/rerun→清语料缓存
function tlRerun(key){
  if (STATE.rerunBusy) return;
  const idx = key.indexOf(':');
  const date = key.slice(0, idx), code = key.slice(idx + 1);
  const ok = window.confirm(`重跑 ${date} ${code} 龙头判定？

将真实调用 jev 模型（约 5-6K tokens）重新判定并覆盖当前存档；结局字段将清空，次日收盘后自动补上。
同一板块已判过的记录会跳过；异常记录会一并重算（再 +约 5K）。
建议仅在数据异常或需要更新时使用。`)
  if (!ok) return;
  STATE.rerunBusy = key;
  STATE.rerunMsg = null;
  tlRenderRows();
  jpost('/api/hotlist-jev/theme-leaders/rerun', { date: date, code: code })
    .then(r => {
      STATE.rerunBusy = null;
      const d = (r && r.doc) || {};
      STATE.rerunMsg = { key: key, ok: !!(r && r.ok),
        text: (r && r.ok)
          ? ('重跑完成：状态 ' + (d.status || '-') + ' · 档位 ' + (TL_CHOICE_CN[d.choice] || d.choice || '-')
             + ' · tokens ' + JSON.stringify(d.usage || {}))
          : ('重跑未成功（' + rerunErrHead(r) + '）：' + rerunErrBody(r)) };
      delete STATE.tlNarr[key];
      return loadAll();
    })
    .then(() => {
      const r = tlOpenRow();
      if (r && STATE.tlUi.openKey === key) void tlLoadNarrative(r);
      tlRenderRows();
    })
    .catch(err => {
      STATE.rerunBusy = null;
      STATE.rerunMsg = { key: key, ok: false,
        text: '重跑请求失败：' + (err && err.message ? err.message : err) };
      tlRenderRows();
    });
}
async function tlLoadNarrative(r){
  const key = tlKey(r);
  if (!r.tradingDate) return;
  STATE.tlNarr = STATE.tlNarr || {};
  if (STATE.tlNarr[key] === null) return;
  STATE.tlNarr[key] = null;
  const gen = r.computedAt || '';   // 代际哨兵：重跑刷新 computedAt，旧 in-flight 回写作废
  try {
    const doc = await jget('/api/hotlist-jev/theme-leaders?with_narrative=1&date='
      + encodeURIComponent(r.tradingDate));
    const row = ((doc && doc.leaders) || []).find(x => x.code === r.code);
    const cur = (typeof tlOpenRow === 'function' && tlOpenRow()) || null;
    if (gen && cur && cur.computedAt && cur.computedAt !== gen) return;
    STATE.tlNarr[key] = row ? { narrative: row.narrative, questionsRaw: row.questionsRaw,
                                responseRaw: row.responseRaw } : {};
  } catch (e) {
    STATE.tlNarr[key] = { error: String(e) };
  }
  if (STATE.tlUi.openKey === key) tlRenderRows();
}

// roster=推送∪韭研 T−1 龙一/二/三；缺档行不入表，计数由 nodeFilter 披露
