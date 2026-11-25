function esc(s){ return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }
// onclick 属性内字符串：先转义 \ 和 '，再 esc HTML 属性转义
const js = s => esc(String(s).replace(/[\\']/g, '\\$&'));
function hi(s, q){
  // 原始串定位命中、分段各自 esc（mark 不切进 HTML 实体）
  const raw = String(s);
  if (!q) return esc(raw);
  const lr = raw.toLowerCase(), lq = q.toLowerCase();
  let out = '', i = 0;
  for(;;){ const j = lr.indexOf(lq, i);
    if (j < 0){ return out + esc(raw.slice(i)); }
    out += esc(raw.slice(i, j)) + '<mark>' + esc(raw.slice(j, j + q.length)) + '</mark>'; i = j + q.length; }
}
// JSON 树 depth<2 默认展开；有筛选全展开高亮
function jtRender(key, val, depth, q){
  const pad = key === null ? '' : `<span class="jt-k">${hi('"'+key+'"', q)}</span>: `;
  if (val !== null && typeof val === 'object'){
    const isArr = Array.isArray(val);
    const entries = isArr ? val.map((v, i) => [String(i), v]) : Object.entries(val);
    if (!entries.length) return `<div class="jt-line">${pad}<span class="jt-br">${isArr ? '[]' : '{}'}</span></div>`;
    const open = q ? true : depth < 2;
    const brace = isArr ? '[' : '{', close = isArr ? ']' : '}';
    return `<div class="jt-node${open ? '' : ' jt-fold'}">`
      + `<div class="jt-line jt-head" onclick="jtFold(this)"><span class="jt-arrow">${open ? '▾' : '▸'}</span>${pad}<span class="jt-br">${brace}</span><span class="jt-count">${entries.length}</span><span class="jt-ellipsis">…${close}</span></div>`
      + `<div class="jt-kids">${entries.map(([k, v]) => jtRender(k, v, depth + 1, q)).join('')}</div>`
      + `<div class="jt-line jt-close"><span class="jt-br">${close}</span></div></div>`;
  }
  if (typeof val === 'string'){
    if (val.length > 200){
      return `<div class="jt-line">${pad}<span class="jt-short"><span class="jt-s">"${hi(val.slice(0, 200), q)}…"</span><button class="jt-more" onclick="jtStr(event,this)">展开 ${val.length} 字符</button></span><span class="jt-full" hidden><span class="jt-s">"${hi(val, q)}"</span></span></div>`;
    }
    return `<div class="jt-line">${pad}<span class="jt-s">"${hi(val, q)}"</span></div>`;
  }
  if (typeof val === 'number') return `<div class="jt-line">${pad}<span class="jt-n">${hi(String(val), q)}</span></div>`;
  if (typeof val === 'boolean') return `<div class="jt-line">${pad}<span class="jt-b">${val}</span></div>`;
  return `<div class="jt-line">${pad}<span class="jt-null">null</span></div>`;
}
function jtFold(head){ head.parentElement.classList.toggle('jt-fold'); }
function jtStr(ev, btn){
  ev.stopPropagation();
  const line = btn.closest('.jt-line');
  line.querySelector('.jt-short').style.display = 'none';
  line.querySelector('.jt-full').hidden = false;
}
// 筛选保留命中节点（容器仅留命中子树，key 命中留整子树）；无命中 null
function jtPrune(val, q){
  const ql = q.toLowerCase();
  function walk(v, k, isItem){
    if (v === null || typeof v !== 'object'){
      const kh = !isItem && k != null && String(k).toLowerCase().includes(ql);
      return (kh || String(v).toLowerCase().includes(ql)) ? { v } : null;
    }
    const isArr = Array.isArray(v), out = isArr ? [] : {};
    let hit = false;
    for (const [kk, vv] of isArr ? v.map((x, i) => [i, x]) : Object.entries(v)){
      if (isArr){ const r = walk(vv, null, true); if (r){ hit = true; out.push(r.v); } continue; }
      if (String(kk).toLowerCase().includes(ql)){ hit = true; out[kk] = vv; continue; }
      const r = walk(vv, kk, false);
      if (r){ hit = true; out[kk] = r.v; }
    }
    return hit ? { v: out } : null;
  }
  return walk(val, null, false);
}
function treeHtml(val, q){
  if (q){ const p = jtPrune(val, q);
    if (p === null || (typeof p.v === 'object' && p.v !== null && !Object.keys(p.v).length && !Array.isArray(p.v)))
      return '<div class="lg-empty">无匹配节点</div>';
    val = p.v; }
  return jtRender(null, val, 0, q);
}
function fmtTime(v){
  if (v == null || v === '') return '-';
  if (typeof v === 'number'){
    const d = new Date(v * 1000);
    return isNaN(d) ? String(v) : d.toLocaleString('zh-CN', { hour12: false, month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }
  return String(v).replace('T', ' ').slice(0, 19);
}
function copyText(txt, btn){
  const done = () => { const o = btn.textContent; btn.textContent = '✓ 已复制'; setTimeout(() => btn.textContent = o, 1200); };
  const fail = () => { btn.textContent = '✕ 复制失败'; setTimeout(() => btn.textContent = '⧉ 复制', 1200); };
  const fallback = () => { const ta = document.createElement('textarea'); ta.value = txt; document.body.appendChild(ta); ta.select(); const ok = document.execCommand('copy'); ta.remove(); ok ? done() : fail(); };
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(txt).then(done, fallback); else fallback();
}
function labelEntryOf(d, i){
  return { key: String(d._id || ('lb:' + d.code + ':' + i)), kind: 'labels',
    label: (d.name || d.code || '?') + ' ' + (d.code || ''), doc: d };
}
// 请求侧=当次下发载荷 {state,model,questions}
function entryReq(e){
  const d = e.doc;
  const narrative = d.narrativeRaw != null ? d.narrativeRaw : (d.narrative != null ? d.narrative : null);
  return { state: narrative, model: d.model != null ? d.model : null,
    questions: d.questionsRaw != null ? d.questionsRaw : { _note: '该存档未落 questionsRaw（旧文档）' } };
}
// 响应侧=envelope 原文；缺 envelope 如实注明给已存解析结果
function entryResp(e){
  const d = e.doc;
  if (d.responseRaw) return d.responseRaw;
  if (e.kind === 'relay') return { _note: 'responseRaw 未存档（成功路径仅存解析结果；envelope 原文见 CF AI Gateway 日志）',
    relayIndex: d.relayIndex, relayPhase: d.relayPhase, relayPhaseProbabilities: d.relayPhaseProbabilities,
    relayMomentum: d.relayMomentum, ladderHealth: d.ladderHealth,
    moneyEffect: d.moneyEffect, model: d.model, usage: d.usage };
  if (e.kind === 'labels') return { _note: 'responseRaw 未存档（成功路径仅存解析结果；envelope 原文见 CF AI Gateway 日志）',
    label: d.label, labelProbabilities: d.labelProbabilities,
    catalystDepth: d.catalystDepth, catalystDepthProbabilities: d.catalystDepthProbabilities,
    freshness: d.freshness, buySideLogic: d.buySideLogic, buySideProbabilities: d.buySideProbabilities,
    stockPhasePosition: d.stockPhasePosition, stockPhaseProbabilities: d.stockPhaseProbabilities,
    model: d.model, usage: d.usage };
  if (d.answers || d.scores) return { _note: 'responseRaw 未存档（旧文档）', answers: d.answers, scores: d.scores };
  return { _note: 'responseRaw 未存档' };
}
function lgUi(view){ return view === 'lab' ? STATE.labelUi : view === 'die' ? STATE.diebanUi
  : view === 'rise' ? STATE.riseUi : STATE.detailUi[view]; }
function lgEntries(view){ return view === 'lab' ? STATE.labelEntries : view === 'die' ? STATE.diebanEntries
  : view === 'rise' ? STATE.riseEntries
  : view === 'slot' ? STATE.slotEntries : STATE.relayEntries; }
function lgAfter(view){ if (view === 'lab') renderLabels(); else if (view === 'die') renderDieban();
  else if (view === 'rise') renderRise();
  else if (view === 'slot') renderSlots(); else renderRelayTab(); }
function lgOpenEntry(view){ return (lgEntries(view) || []).find(x => x.key === lgUi(view).openKey) || null; }
function detailHtml(e, view){
  if (view === 'die') return dbDetailHtml(e);
  if (view === 'rise') return rsDetailHtml(e);
  if (e.docErr && view === 'relay'){
    return `<div class="lg-head"><div class="lg-title">⚠️ ${esc(e.label)} 完整存档拉取失败</div></div>
      <div class="lg-meta"><div><div class="k">原因</div><div class="v">读口不可用（网络/服务）</div></div>
      <div><div class="k">说明</div><div class="v">下方仍为列表接口返回的日级读数，非最终档</div></div></div>
      <div style="margin-top:8px"><button onclick="relayDocFetch('${esc(e.key)}');renderRelayTab();">重试拉取</button></div>`;
  }
  const d = e.doc, u = d.usage || {}, ui = lgUi(view);
  const st = d.status || '-';
  const stColor = st === 'ok' ? '#16a34a' : st === 'degraded' ? '#a16207' : '#dc2626';
  // 重跑入口 busy 全局禁用防并发
  const rerunKind = view === 'relay' ? 'relay'
    : view === 'slot' ? (e.kind === 'slot' ? 'slot' : (e.kind === 'eod' ? 'eod' : null))
    : view === 'lab' ? 'lab'
    : null;
  const busy = !!rerunKind && STATE.rerunBusy === e.key;
  const rerunCall = rerunKind === 'relay' ? `relayRerun('${js(e.key)}')`
    : rerunKind === 'slot' ? `slotRerun('${js(e.key)}')`
    : rerunKind === 'lab' ? `labRerun('${js(e.key)}')` : `eodRerun('${js(e.key)}')`;
  const rerunHint = rerunKind === 'relay'
    ? 'AI 重新判定该日情绪（结果缺失或异常时重试）'
    : rerunKind === 'slot'
    ? 'AI 重新判定该槽位（结果缺失或异常时重试）'
    : rerunKind === 'lab'
    ? 'AI 重新判定该股驱动四题'
    : 'AI 重新判定当日收盘情绪（结果缺失或异常时重试）';
  const rerunBtn = rerunKind
    ? `<button class="rerun"${busy ? ' disabled' : ''} title="${rerunHint}"
        onclick="event.stopPropagation(); ${rerunCall}">${busy ? '重跑中…' : '重跑'}</button>` : '';
  const curVer = (STATE.series[STATE.series.length - 1] || {}).questionSetVersion;
  const verTag = (view === 'relay' && d.questionSetVersion)
    ? ` <span class="badge ${d.questionSetVersion === curVer ? 'b-gray' : 'b-amber'}" title="判定规则版本 ${esc(d.questionSetVersion)}：不同版本判据不同，结果不宜直接对比${d.questionSetVersion !== curVer ? '；非最新版本' : ''}">${esc(d.questionSetVersion)}</span>` : '';
  const head = `<div class="lg-head"><div class="lg-title">🕐 jev · ${esc(e.label)}${verTag}<span class="lg-asof">${esc(d.asOf || fmtTime(d.computedAt))}</span></div>
    <div class="lg-toggle">${rerunBtn}<button class="${ui.mode === 'detail' ? 'on' : ''}" onclick="lgMode('${view}', 'detail', event)">详细信息</button>
    <button class="${ui.mode === 'raw' ? 'on' : ''}" onclick="lgMode('${view}', 'raw', event)">原始 JSON</button></div></div>`;
  const meta = `<div class="lg-meta">
    <div><div class="k">持续时间</div><div class="v">${d.latencyMs != null ? d.latencyMs + ' ms' : '-'}</div></div>
    <div><div class="k">输入 tokens</div><div class="v">${u.input_tokens != null ? u.input_tokens.toLocaleString() : '-'}</div></div>
    <div><div class="k">输出 tokens</div><div class="v">${u.output_tokens != null ? u.output_tokens.toLocaleString() : '-'}</div></div>
    <div><div class="k">状态</div><div class="v" style="color:${stColor}">${esc(st)}</div></div>
    ${gapDetailCell(d)}
    ${d.errorCode ? `<div><div class="k">错误码</div><div class="v" style="color:#dc2626">${esc(d.errorCode)}</div></div>` : ''}</div>`;
  let body;
  if (ui.mode === 'raw'){
    body = `<div class="lg-raw"><div class="lg-phead" style="border-bottom:none;padding:10px 0 0"><b>存档文档 JSON（原始）</b><button class="lg-copy" onclick="lgCopy('${view}', 'doc', event)">⧉ 复制</button></div><pre>${esc(JSON.stringify(d, null, 2))}</pre></div>`;
  } else {
    body = `<div class="lg-panels">
      <div class="lg-panel"><div class="lg-phead"><b>请求</b><span class="st">state+model+questions</span><button class="lg-copy" onclick="lgCopy('${view}', 'req', event)">⧉ 复制</button></div>
        <input class="lg-filter" placeholder="筛选 JSON..." value="${esc(ui.q1)}" oninput="lgFilter('${view}', 'req', this.value)">
        <div class="lg-tree" id="${view}ReqTree">${treeHtml(entryReq(e), ui.q1)}</div></div>
      <div class="lg-panel"><div class="lg-phead"><b>响应</b><span class="dot" style="background:${stColor}"></span><span class="st">${esc(st)}</span><button class="lg-copy" onclick="lgCopy('${view}', 'resp', event)">⧉ 复制</button></div>
        <input class="lg-filter" placeholder="筛选 JSON..." value="${esc(ui.q2)}" oninput="lgFilter('${view}', 'resp', this.value)">
        <div class="lg-tree" id="${view}RespTree">${treeHtml(entryResp(e), ui.q2)}</div></div>
    </div>`;
  }
  const foot = `<div class="lg-foot">
    <span><span class="k">来源</span> <code>${esc(d.origin || '-')}</code></span>
    <span><span class="k">题集版本</span> <code>${esc(d.questionSetVersion || '未知（旧文档）')}</code></span></div>`;
  const rm = (STATE.rerunMsg && STATE.rerunMsg.key === e.key)
    ? `<div class="prov" style="margin:10px 0 0;color:${STATE.rerunMsg.ok ? 'var(--green)' : 'var(--amber)'}">${esc(STATE.rerunMsg.text)}</div>`
    : '';
  return `<div class="lg-card" onclick="event.stopPropagation()">${head}${meta}${rm}${body}${foot}</div>`;
}
function lgRow(view, key){
  const e = (lgEntries(view) || []).find(x => x.key === key);
  if (!e) return;
  const ui = lgUi(view);
  ui.openKey = ui.openKey === e.key ? null : e.key;
  ui.q1 = ''; ui.q2 = '';
  lgAfter(view);
}
function lgMode(view, m, ev){
  ev.stopPropagation();
  lgUi(view).mode = m;
  lgAfter(view);
}
function lgFilter(view, side, v){
  const ui = lgUi(view);
  if (side === 'req') ui.q1 = v; else ui.q2 = v;
  const e = lgOpenEntry(view);
  if (!e) return;
  $(view + (side === 'req' ? 'ReqTree' : 'RespTree')).innerHTML = treeHtml(side === 'req' ? entryReq(e) : entryResp(e), v);
}
function lgCopy(view, what, ev){
  ev.stopPropagation();
  const e = lgOpenEntry(view);
  if (!e) return;
  const txt = JSON.stringify(what === 'doc' ? e.doc : what === 'req' ? entryReq(e) : entryResp(e), null, 2);
  copyText(txt, ev.currentTarget);
}

// 侧栏=一级导航｜tab 行=子视图
const RELAY_VIEWS = [['phase', '相位分线', '🎯'], ['bands', '分带观察', '📐'],
  ['nodes', '板块节点', '🧭'],
                     ['leaders', '板块龙头', '🐉'], ['themes', '题材龙头', '👑'],
                     ['auction', '竞价龙头', '⚡'],
                     ['detail', '情绪周期', '🌡️']];
const NAV = [
  {group: '工作台', items: [['overview', '总览', '📊'], ['lianban', '连板行情', '🔗'], ['labels', '涨停复盘', '🏷️'], ['rise', '上涨复盘', '📈'], ['dieban', '下跌复盘', '📉']]},
  {group: 'KPL 行情', items: [['kpl', '板块行情', '📋'], ['kplstock', '个股行情', '🧾'], ['kpltrial', '竞价试盘', '🎯'], ['kplpb', '板块竞价', '🔥'], ['kplfk', '最强风口', '💨'], ['kpllive', '直播', '📡'],['kpllhb', '龙虎榜', '🏆'],['kplreg', '监管风险', '🛡️']]},
  {group: '连板指数 · 日级判定', items: RELAY_VIEWS.map(v => ['relay/' + v[0], v[1], v[2]])},
];
const VIEW_CRUMB = {overview: ['总览'], lianban: ['连板行情'], labels: ['涨停复盘'], dieban: ['下跌复盘'],
                    rise: ['上涨复盘'],
                    kpl: ['板块行情'], kpllive: ['直播'], kplstock: ['个股行情'], kpltrial: ['竞价试盘'], kplpb: ['板块竞价'], kplfk: ['最强风口'], kpllhb: ['龙虎榜'], kplreg: ['监管风险'],
                    relay: ['连板指数', RELAY_VIEWS.reduce((m, v) => (m[v[0]] = v[1], m), {})]};
// 模式枚举集中：新增模式只改 DABAN_VIEWS+DABAN_PAGES
const DABAN_VIEWS = ['kplbid', 'kplsoon', 'kplvane', 'kplzt', 'kplzb', 'kpldt'];
const DABAN_PAGE = 'kplstock';
const DABAN_DEFAULT_MODE = 'kplzt';   // 默认模式=涨停池；六模式各自记忆 live/history/选日
// 渲染守卫：该模式在个股行情页内且为当前模式
function dabanOn(view){ return STATE.view === DABAN_PAGE && KPL.dabanView === view; }
function renderSidebar(){
  $('sbNav').innerHTML = NAV.map(g => `<div class="sb-group">${esc(g.group)}</div>`
    + g.items.map(([k, label, ic]) => `<div class="sb-item${k.startsWith('relay/') ? ' sub' : ''}" data-view="${k}"
        onclick="setView('${k}')"><span class="ic">${ic}</span><span>${esc(label)}</span></div>`).join('')).join('');
}
function sbFilter(q){
  const t = (q || '').trim().toLowerCase();
  for (const el of document.querySelectorAll('#sbNav .sb-item')){
    const label = el.innerText.toLowerCase().replace(/\s/g, '');
    el.style.display = (!t || label.includes(t.replace(/\s/g, ''))) ? '' : 'none';
  }
  for (const g of document.querySelectorAll('#sbNav .sb-group')){
    let n = 0, nx = g.nextElementSibling;
    while (nx && nx.classList.contains('sb-item')){ if (nx.style.display !== 'none') n++; nx = nx.nextElementSibling; }
    g.style.display = n ? '' : 'none';
  }
}
function toggleSidebar(){ $('app').classList.toggle('collapsed'); }
// 数据 GET /jiuyan-action（纯读）；前端仅内存态
// 60s 轮询不落库；行情列=KPL socket 3006 实时价
// inc_rate 为 float 百分数直用不缩放
// 3006 未到流现价兜底韭研盘口快照价（title 标注），涨幅 '--'
// 订阅复用 kplSyncStockSubscription 共享签名缓存
