const LIVE = {timer: null, src: 'zb', zb: [], zbSeen: new Set(),
              radar: [], radarSeen: new Set(), sel: '', freshIds: new Set(),
              stockMeta: {map: {}, building: false, sig: '', fetchedAt: 0, failedAt: null,
                          error: null, failedPlates: [], fb: null, errShown: '', timer: null},
              voice: {on: localStorage.getItem('kplLiveVoice') !== '0', online: null, armed: false, probing: false}};
const LIVE_SRCS = {
  zb:    {label: '解说', url: KPL_API + '/live?st=100', cap: 400, interval: 15000},
  radar: {label: '雷达', url: KPL_API + '/radar?st=60', cap: 400, interval: 8000},
};

function kplLiveBanner(msg){
  if (msg && window.sbLog) sbLog('warn', '[直播] ' + msg);
}
function kplLiveEnter(){
  const host = $('kplLiveStream');
  if (host && !host.dataset.bound){                    // 事件委托只绑一次（上游文本不进 onclick 上下文）
    host.dataset.bound = '1';
    host.addEventListener('click', e => {
      const el = e.target.closest('.lv-item');
      if (el) kplLivePick(el.dataset.id || '', el.dataset.code || '');
    });
  }
  kplVoiceProbe();
  kplLivePoll();
  if (!LIVE.timer) LIVE.timer = setInterval(kplLivePoll, LIVE_SRCS[LIVE.src].interval);
}
function kplLiveLeave(){
  if (LIVE.timer){ clearInterval(LIVE.timer); LIVE.timer = null; }
  if (LIVE.stockMeta.timer){ clearTimeout(LIVE.stockMeta.timer); LIVE.stockMeta.timer = null; }
  LIVE.voice.armed = false;                            // 离页 disarm：回页首轮流重新武装（缺席积压不当新闻播）
}
function kplLiveSetSrc(s){
  if (LIVE.src === s) return;
  LIVE.src = s;
  LIVE.sel = '';
  $('kplLiveTabZb').classList.toggle('on', s === 'zb');
  $('kplLiveTabRadar').classList.toggle('on', s === 'radar');
  if (LIVE.timer){ clearInterval(LIVE.timer); LIVE.timer = null; }
  if (LIVE.voice.on) kplVoiceStop();                   // 切流即清 VoiceWorker 队列（旧流立即静默）
  LIVE.voice.armed = false;
  kplLiveEnter();
  kplLiveRender();
}
async function kplLivePoll(){
  const cfg = LIVE_SRCS[LIVE.src];
  const pollSrc = LIVE.src;
  let r;
  try {
    r = await jget(cfg.url);
    if (!r.ok) throw new Error(r.reason || '读口失败');
  } catch (e){
    if (LIVE.src === pollSrc){
      kplLiveBanner((LIVE.src === 'zb' ? '解说流' : '雷达流') + '读取失败：' + (e.message || e) + '（稍后自动重试）');
      kplLiveUpdatePill();
    }
    return;
  }
  if (LIVE.src !== pollSrc) return;                    // 在途轮询返回时已切流：不渲染不播报
  const isZb = LIVE.src === 'zb';
  if (!LIVE.voice.online) kplVoiceProbe();
  const seen = isZb ? LIVE.zbSeen : LIVE.radarSeen;
  const store = isZb ? LIVE.zb : LIVE.radar;
  const fresh = [];
  const freshItems = [];
  for (const it of (r.items || [])){
    if (seen.has(it.id)) continue;
    seen.add(it.id);
    store.push(it);
    fresh.push(it.id);
    freshItems.push(it);
  }
  store.sort((a, b) => b.ts - a.ts);
  if (store.length > cfg.cap){
    const drop = store.splice(cfg.cap);                // 流窗口 cap；seen 会话内去重不清
    if (LIVE.sel && drop.some(x => x.id === LIVE.sel)) LIVE.sel = '';
  }
  LIVE.freshIds = new Set(fresh);
  kplLiveBanner('');
  if (!LIVE.voice.armed) LIVE.voice.armed = true;
  else if (LIVE.src === pollSrc) kplVoiceSpeakItems(freshItems);   // 语音端口开启=自动播报新消息（仅当前流）
  $('kplLivePill').textContent = `${cfg.label} ${store.length} 条 · 每 ${cfg.interval / 1000}s 更新`
    + (store.length ? ' · 最新 ' + store[0].time : (isZb && r.notice ? ' · ' + r.notice : ''));
  kplLiveRender();
}
function kplLiveUpdatePill(){
  const cfg = LIVE_SRCS[LIVE.src];
  const store = LIVE.src === 'zb' ? LIVE.zb : LIVE.radar;
  $('kplLivePill').textContent = `${cfg.label} ${store.length} 条 · 每 ${cfg.interval / 1000}s 更新`;
}
function kplLiveColor(pct){
  return pct == null ? 'var(--muted)' : (pct > 0 ? '#d63301' : (pct < 0 ? '#0a8f3c' : 'var(--muted)'));
}
function kplLiveRender(){
  const q = ($('kplLiveSearch').value || '').trim().toLowerCase();
  const host = $('kplLiveStream');
  if (LIVE.src === 'zb'){
    const hit = it => !q || (it.comment || '').toLowerCase().includes(q)
      || (it.plate_name || '').toLowerCase().includes(q)
      || (it.stocks || []).some(s => kplStockHit(s.name, s.code, q));
    const rows = LIVE.zb.filter(hit);
    host.innerHTML = rows.length ? rows.map(it => {
      const plate = it.plate_name
        ? `<span class="lv-plate">${esc(it.plate_name)}${it.plate_pct != null ? ' ' + kfmtNum(it.plate_pct) + '%' : ''}</span>` : '';
      const chips = (it.stocks || []).map(s =>
        `<span class="lv-chip"><span class="n">${esc(s.name)}</span>`
        + `<span style="color:${kplLiveColor(s.pct)}">${kfmtNum(s.pct) + (s.pct == null ? '' : '%')}</span></span>`).join('');
      return `<div class="lv-item${LIVE.sel === it.id ? ' sel' : ''}${LIVE.freshIds.has(it.id) ? ' fresh' : ''}"`
        + ` data-id="${esc(it.id)}" data-code="${esc((it.stocks && it.stocks[0] && it.stocks[0].code) || '')}">`
        + `<div><span class="lv-time">${esc(it.time)}</span>${plate}</div>`
        + `<div class="lv-comment">${esc(String(it.comment || '').replace(/（该内容由AI大模型根据行情自动生成）/g, '').trim())}</div>`
        + (chips ? `<div class="lv-chips">${chips}</div>` : '') + `</div>`;
    }).join('')
      : '<div style="padding:14px" class="kpl-sub">' + (LIVE.zb.length ? '无匹配解说'
        : '暂无直播解说 — 等待新消息（盘后/非交易时段上游可能无新增）') + '</div>';
  } else {
    const hit = it => !q || kplStockHit(it.name, it.code, q)
      || (it.status || '').toLowerCase().includes(q) || (it.content || '').toLowerCase().includes(q);
    const rows = LIVE.radar.filter(hit);
    host.innerHTML = rows.length ? rows.map(it => {
      const color = it.color === 1 ? '#d63301' : 'var(--muted)';   // status_color 仅见 1（涨停系红），其余不猜色
      return `<div class="lv-item${LIVE.sel === it.id ? ' sel' : ''}${LIVE.freshIds.has(it.id) ? ' fresh' : ''}"`
        + ` data-id="${esc(it.id)}" data-code="${esc(it.code)}">`
        + `<span class="lv-time">${esc(it.time)}</span>`
        + `<span class="lv-status" style="color:${color}">${esc(it.status)}</span>`
        + `<span class="lv-name">${esc(it.name)}</span>`
        + (it.lb_status ? `<span class="lv-lb">${esc(it.lb_status)}</span>` : '')
        + `<span class="lv-content">${esc(it.content || it.content2)}</span></div>`;
    }).join('')
      : '<div style="padding:14px" class="kpl-sub">' + (LIVE.radar.length ? '无匹配消息'
        : '暂无雷达消息 — 等待新消息（盘后/非交易时段上游可能无新增）') + '</div>';
  }
  kplLiveRenderStocks();
}
function kplLiveStockRows(){
  if (LIVE.src === 'zb'){
    const latest = new Map();
    for (const it of LIVE.zb){                          // items 按 ts 降序：先到=最新
      for (const s of (it.stocks || [])){
        if (/^\d{6}$/.test(s.code || '') && !latest.has(s.code))
          latest.set(s.code, {code: s.code, name: s.name, pct0: s.pct, lb: ''});
      }
    }
    return [...latest.values()];
  }
  const latest = new Map();
  for (const it of LIVE.radar){
    if (/^\d{6}$/.test(it.code || '') && !latest.has(it.code))
      latest.set(it.code, {code: it.code, name: it.name, pct0: null, lb: it.lb_status || ''});
  }
  return [...latest.values()];
}
function kplLiveRenderStocks(){
  const rows = kplLiveStockRows();
  // 直播涉及个股并入 3006 订阅（行情 WS 覆盖）
  kplSyncStockSubscription(rows.map(r => r.code));
  if (!rows.length){
    $('kplLiveStockTable').innerHTML = '<tbody><tr><td class="empty">暂无消息个股 — 左侧消息到达后自动填充</td></tr></tbody>';
    return;
  }
  kplLiveFetchStockMeta(rows.map(r => r.code));
  const metaMap = LIVE.stockMeta.map, metaBuilding = LIVE.stockMeta.building;
  const mv = (c, k) => { const m = metaMap[c]; return m ? (m[k] || m[k] === 0 ? m[k] : null) : null; };
  let html = '<thead><tr><th>代码</th><th>名称</th><th>领涨</th><th>现价</th><th>涨幅%</th>'
    + '<th>换手%</th><th>连板</th><th>主力净</th><th>主力买</th><th>主力卖</th>'
    + '<th>量比</th><th>成交额</th><th>概念</th></tr></thead><tbody>';
  for (const r of rows){
    const it = KPL.items.get(r.code);
    const q = it && it.quotas && it.quotas.length ? it.quotas : null;
    const gv = k => q ? kq({quotas: q}, k) : null;    // 解说模式未到流用消息内 pct 兜底，不猜数
    const pct = q ? kq({quotas: q}, KQ.PCT) : r.pct0;
    const liveMark = q ? ' title="实时推送行情"' : (r.pct0 != null ? ' title="推送时点涨幅"' : ' title="等待实时行情"');
    const dash = metaBuilding ? '…' : '--';
    const lb = r.lb || mv(r.code, 'board_status') || (metaBuilding ? '…' : '--');
    html += `<tr data-code="${r.code}"><td class="kpl-uni">${esc(r.code)}</td><td>${esc(r.name)}</td>`
      + `<td><span class="badge b-purple">${esc(mv(r.code, 'rank_title') || dash)}</span></td>`
      + `<td class="kpl-uni"${liveMark}>${kfmtNum(gv(KQ.PRICE))}</td>`
      + `<td class="kpl-uni ${kcls(pct)}">${kfmtNum(pct) + (pct == null ? '' : '%')}</td>`
      + `<td class="kpl-uni">${mv(r.code, 'turnover') != null ? kfmtNum(mv(r.code, 'turnover'), 1) : dash}</td>`
      + `<td>${esc(lb)}</td>`
      + `<td class="kpl-uni ${kcls(gv(KQ.MAIN_NET))}">${kfmtAmt(gv(KQ.MAIN_NET))}</td>`
      + `<td class="kpl-uni ${kcls(gv(KQ.MAIN_BUY))}">${kfmtAmt(gv(KQ.MAIN_BUY))}</td>`
      + `<td class="kpl-uni ${kcls(gv(KQ.MAIN_SELL))}">${kfmtAmt(gv(KQ.MAIN_SELL))}</td>`
      + `<td class="kpl-uni">${kfmtNum(gv(KQ.VR))}</td>`
      + `<td class="kpl-uni">${kfmtAmt(gv(KQ.AMOUNT))}</td>`
      + `<td class="kpl-sub" title="板块概念${LIVE.stockMeta.fb ? '（数据日 ' + esc(String(LIVE.stockMeta.fb)) + '）' : ''}">${esc(String(mv(r.code, 'concept') || '').slice(0, 24) || dash)}</td></tr>`;
  }
  html += '</tbody>';
  $('kplLiveStockTable').innerHTML = html;
}
// 签名未变 45s 不重拉；building 20s 轮询；失败 45s 退避
function kplLiveFetchStockMeta(codes){
  const sig = codes.join(',');
  const m = LIVE.stockMeta;
  const now = Date.now();
  const wait = m.building ? 20000 : (m.failedAt ? 90000 : 45000);
  if (m.sig === sig && now - m.fetchedAt < wait) return;
  m.sig = sig; m.fetchedAt = now;
  jget(KPL_API + '/live-stocks-meta?date=' + encodeURIComponent(KPL.today || '') + '&codes=' + encodeURIComponent(sig))
    .then(r => {
      if (!r || r.ok === false){ m.failedAt = now; kplLiveBanner('直播个股 meta 读取失败（稍后自动重试）'); return; }
      m.map = Object.assign({}, m.map, r.hits || {});
      m.building = !!r.building;
      m.error = r.error || null;
      m.failedPlates = r.failedPlates || [];
      m.fb = r.fb || null;
      m.failedAt = null;
      const errMsg = (r.error ? '直播个股 meta 索引失败：' + r.error : '')
        + ((r.failedPlates || []).length ? ((r.error ? '；' : '直播个股 meta 部分板块构建失败：')
           + r.failedPlates.length + ' 个板块（其余照常）') : '');
      if (errMsg && errMsg !== m.errShown){ m.errShown = errMsg; kplLiveBanner(errMsg + '（自动重试中）'); }
      else if (!errMsg) m.errShown = '';
      kplLiveScheduleMetaPoll();
    })
    .catch(() => { m.failedAt = now; kplLiveBanner('直播个股 meta 读取失败（稍后自动重试）'); });
}
function kplLiveScheduleMetaPoll(){
  const m = LIVE.stockMeta;
  if (m.timer) clearTimeout(m.timer);
  if (!m.building) { kplLiveRenderStocks(); return; }
  m.timer = setTimeout(() => {
    m.timer = null; m.fetchedAt = 0;
    if (STATE.view === 'kpl' && KPL.mode === 'live') kplLiveRenderStocks();
  }, 20000);
}
function kplLivePick(id, code){
  LIVE.sel = (LIVE.sel === id) ? '' : id;
  kplLiveRender();
  const el = document.querySelector('#kplLiveStream .lv-item.sel');
  if (el) el.scrollIntoView({block: 'nearest'});
  let target = code;
  if (!target && LIVE.src === 'zb'){
    const it = LIVE.zb.find(x => x.id === id);
    target = it && it.stocks && it.stocks.length ? it.stocks[0].code : '';
  }
  const tr = target && document.querySelector(`#kplLiveStockTable tr[data-code="${target}"]`);
  if (tr){
    tr.scrollIntoView({block: 'center'});
    tr.querySelectorAll('td').forEach(td => td.style.background = 'var(--blue-bg)');
    setTimeout(() => tr.querySelectorAll('td').forEach(td => td.style.background = ''), 1600);
  }
}

// ---- 直播语音播报（VoiceWorker 32145，经 :8000 代理） ----
// 仅播当前激活流；离线自动重试
async function kplVoiceProbe(){
  if (LIVE.voice.probing) return LIVE.voice.online;
  LIVE.voice.probing = true;
  try {
    const r = await jget(KPL_API + '/voice/status');
    LIVE.voice.online = !!(r && r.ok);
  } catch (e){ LIVE.voice.online = false; }
  LIVE.voice.probing = false;
  kplVoiceRenderBtn();
  return LIVE.voice.online;
}
function kplVoiceRenderBtn(){
  const b = $('kplVoiceBtn');
  if (!b) return;
  b.textContent = LIVE.voice.on ? '🔊 自动播报' : '🔇 播报关';
  b.style.opacity = LIVE.voice.on ? '1' : '0.55';
  b.style.color = (LIVE.voice.on && LIVE.voice.online === false) ? '#d63301' : '';
  b.title = LIVE.voice.on
    ? (LIVE.voice.online === false
        ? 'VoiceWorker 离线：dotnet run --project tools\\VoiceWorker（拉起后自动接上）'
        : '自动播报新消息（点击关闭）')
    : '点击开启自动播报（需 VoiceWorker：dotnet run --project tools\\VoiceWorker）';
}
function kplVoiceToggle(){
  LIVE.voice.on = !LIVE.voice.on;
  localStorage.setItem('kplLiveVoice', LIVE.voice.on ? '1' : '0');
  if (LIVE.voice.on){
    LIVE.voice.armed = false;                          // 开启瞬间先武装，下轮流起的新消息才播
    kplVoiceProbe().then(on => {
      if (on === false) kplLiveBanner('VoiceWorker 未运行：dotnet run --project tools\\VoiceWorker（拉起后自动接上）');
    });
  }
  kplVoiceRenderBtn();
}
function kplLiveClear(){
  const store = LIVE.src === 'zb' ? LIVE.zb : LIVE.radar;
  store.length = 0;
  LIVE.freshIds = new Set();
  LIVE.sel = '';
  kplVoiceStop();
  kplLiveRender();
  kplLiveUpdatePill();
}
async function kplVoiceStop(){
  try { await jpost(KPL_API + '/voice/stop', {}); } catch (e){ /* 清队失败不影响页面 */ }
}
function kplVoiceSpeakItems(items){
  if (!LIVE.voice.on || LIVE.voice.online !== true || !items || !items.length) return;
  for (const it of items){
    // 播报文本：解说=板块名+去 AI 标注全文；雷达=名称状态短句；超长由 VoiceWorker 分段
    const text = LIVE.src === 'zb'
      ? ((it.plate_name ? it.plate_name + '，' : '')
         + String(it.comment || '').replace(/（该内容由AI大模型根据行情自动生成）/g, '').trim())
      : [it.name, it.status, it.content2 || it.content].filter(Boolean).join('，');
    if (!text) continue;
    jpost(KPL_API + '/voice/speak', {text})
      .then(r => {                                      // :8000 离线是 200+ok:false，必须显式检查
        if (!r || r.ok === false){ LIVE.voice.online = false; kplVoiceRenderBtn(); }
      })
      .catch(() => { LIVE.voice.online = false; kplVoiceRenderBtn(); });   // 发送失败标离线，下轮流重试
  }
}
function kplDateChange(){
  const v = kplSelDate();
  if (v === KPL.today){ kplBackToLive(); return; }
  KPL.mode = 'history'; KPL.date = v;
  kplDisconnect(); kplSetWsPill('off');
  kplRenderMarketKpi();
  kplLoadRanking();
}
async function kplLoadRanking(){
  KPL.hist.loadingRank = true;
  kplRenderSectors();
  $('kplSectorTable').innerHTML = '<tbody><tr><td class="empty">加载 ' + KPL.date + ' 排行…</td></tr></tbody>';
  try {
    const r = await jget(KPL_API + '/sector-ranking?date=' + KPL.date);
    KPL.hist.loadingRank = false;
    if (!r.ok){ kplBanner('排行读取失败：' + (r.reason || '未知')); KPL.hist.ranking = []; KPL.hist.sons = null; }
    else { kplBanner(`已切换历史 ${KPL.date}（涨停列无来源，显示 "--"；顶部日期切回今天恢复实时）`, 'ok');
            KPL.hist.ranking = r.items || []; KPL.hist.sons = r.sons || {}; KPL.hist.date = KPL.date; }
  } catch (e){
    KPL.hist.loadingRank = false;
    kplBanner('排行请求失败：' + (e.message || e));
    KPL.hist.ranking = [];
    KPL.hist.sons = null;
  }
  if (!KPL.selected && KPL.hist.ranking.length){ KPL.selected = KPL.hist.ranking[0].plate_id; }
  kplRenderSectors();
  if (KPL.selected) await kplLoadStocks();
}
function kplBackToLive(){
  // 实时态就地恢复（仅内部调用：进页/日期归一时）
  KPL.mode = 'live'; KPL.date = KPL.today;
  KPL.hist.ranking = []; KPL.hist.sons = null; KPL.hist.stocks = null; KPL.hist.date = '';
  KPL.stockBatch = []; KPL.stockBatchHasMore = true; KPL.stockViewPage = 0;
  kplConnect(); kplEnsureRunning();
  kplRenderMarketKpi();
  kplRenderSectors();
  if (KPL.selected) kplLoadStocks();
}
function kplViewEnter(){
  const d = new Date();
  KPL.t0 = d.getTime() / 1000;   // 事件回放过滤基线（早于加载的错误不当当下状态）
  KPL.today = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  jpost(KPL_API + '/pool-view', {on: true}).catch(() => {});   // 涨停池页优先刷新（zt_counts 源）
  KPL.date = kplSelDate();   // 日期归口全局：进页按顶部日期对齐实时/历史
  const wantLive = KPL.date === KPL.today;
  if (wantLive && KPL.mode !== 'live') kplBackToLive();
  else if (!wantLive && (KPL.mode !== 'history' || KPL.hist.date !== KPL.date)) kplDateChange();
  if (KPL.mode === 'live'){ kplConnect(); kplEnsureRunning(); }
  kplRefreshGate();
  kplRenderSectors(); kplRenderStocks();
  kplFetchPlateTree();
  kplFitHeight();
  if (KPL.selected) kplLoadStocks();
}
function kplViewLeave(){
  kplDisconnect();   // 离开页签停 WS（采集服务保持运行）
  jpost(KPL_API + '/pool-view', {on: false}).catch(() => {});   // 池页回落轮转
  kplSetWsPill('off');
}

