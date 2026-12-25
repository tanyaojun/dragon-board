const PHASE_CN = {relay_heat:'接力顺畅', divergence:'高位分歧', collapse:'退潮崩塌', launch:'启动首板', bottoming:'冰点出清', insufficient_evidence:'证据不足'};
const MOM_CN = {accelerating:'加速', holding:'惯性', weakening:'退潮', reversing:'逆转', insufficient_evidence:'证据不足'};
const LADDER_CN = {pyramid:'金字塔', balanced:'中位偏薄', fracture:'中位断层', inverted:'高位倒挂', sparse:'稀疏', insufficient_evidence:'证据不足'};
const MONEY_CN = {strong:'赚钱', neutral:'中性', losing:'亏钱', insufficient_evidence:'证据不足'};
// criteria 摘要表：仅读口失败时回落；全文经 /relay-questions 下发
const LADDER_DESC = {
  pyramid:'金字塔完整：二板/三板+比率 > 1.5 且首板占比充足，中位层次健康',
  balanced:'中位偏薄未断层：二板/三板+比率在 0.5-1.5 之间，高度未集中少数高位股，梯队总量与首板供给处参照正常带',
  fracture:'中位断层：二板明显稀薄，接力链条断裂风险高',
  inverted:'高位倒挂：高度集中在少数高位股（孤板/妖股结构）',
  sparse:'全面稀疏：各级家数均处参照低位，梯队整体萎缩',
  insufficient_evidence:'梯队证据缺失，无法判断' };
const PHASE_DESC = {
  launch:'启动/首板堆积：首板占比≥75%（或较昨日+10pct）、新题材批量，晋级率≤P50 但断板/炸板可控，高度低位',
  relay_heat:'接力顺畅：晋级率≥P50、梯队不断层、断板可控且大面<10%、炸板健康，龙头封板稳固',
  divergence:'高位分歧：最高梯队仍在但晋级率<P50（或较昨日−5pct）、断板亏钱扩散/中位断层/炸板恶化',
  collapse:'退潮崩塌：龙头断板/大面+高位批量断+亏钱主导，或炸板极端；涨停家数与高度同步回落',
  bottoming:'冰点出清：高度压平（最高板≤P20）、首板为主（≥80%）、接力近停滞（晋级率≤P20）、亏钱收敛',
  insufficient_evidence:'证据缺失，无法判断' };
const MOM_DESC = {
  accelerating:'晋级率/涨停家数/高度较昨日明显抬升，断板亏钱收窄，炸板面收敛',
  holding:'与昨日基本持平（主要指标在昨日水平附近小幅波动）',
  weakening:'晋级率或高度较昨日回落、断板亏钱扩大，或炸板面明显恶化，但尚未全面崩塌',
  reversing:'方向逆转：昨日强今日明确转弱，或昨日弱今日明确修复',
  insufficient_evidence:'证据缺失，无法判断' };
const MONEY_DESC = {
  strong:'接力赚钱：晋级顺畅且断板股/昨日涨停股整体中位数为正，大面少',
  neutral:'中性：晋级与断板大致平衡，中位数在零附近，无明显亏钱扩散',
  losing:'接力亏钱：断板股中位数明显为负、大面家数多或隔日溢价转负，亏钱效应扩散',
  insufficient_evidence:'证据缺失，无法判断' };
const STAGE_CN = {ice:'冰点', start:'启动', ferment:'发酵', climax:'高潮', retreat:'退潮'};
const CROWD_CN = {no_crowding:'无拥挤', top_acceleration:'高位加速', late_seal_weakness:'封板弱化', breadth_climax:'广度高潮', crowd_clearing:'拥挤解除', insufficient_evidence:'证据不足'};
const PATTERN_CN = {low_recover:'低开修复', high_fade:'冲高回落', steady_strong:'全天强势', steady_weak:'全天弱势', rally_fade:'冲高回落', late_rescue:'尾盘偷袭', one_way_down:'单边走弱', wide_swing:'剧烈反复', narrow_range:'窄幅平淡', unclear:'证据不足'};
const DRIVER_CN = {product_event:'产品事件', capital_flow:'资金接力', concept_stretch:'蹭概念', industry_cycle:'行业周期', ma_restructure:'并购重组', order_earnings:'订单业绩', policy:'政策', insufficient_evidence:'信息不足'};
const CAT_DEPTH_CN = {core_main_business:'核心主业承接', new_business_scaling:'新业务放量承接', new_business_early:'新业务早期承接', equity_or_affiliate:'股权关联传导', concept_assembly:'概念组装弱关联', insufficient_evidence:'信息不足'};
const BUY_SIDE_CN = {independent_catalyst:'自身独立催化', sector_follow:'板块联动跟随', high_board_relay:'高位卡位/情绪接力', pure_sentiment:'纯情绪修复', insufficient:'信息不足'};
const FRESH_CN = {fresh_catalyst:'新鲜', continuing:'延续', none:'无明确催化', unclear:'信息不足'};
const numOr = (v, d) => (typeof v === 'number' && isFinite(v)) ? v : d;
const fmtYi = v => { const n = numOr(v, null); return n == null ? '--' : (n / 1e8).toFixed(2); };
const fmtPctChg = v => { const n = numOr(v, null); return n == null ? '--' : (n > 0 ? '+' : '') + n.toFixed(2) + '%'; };
const pctColor = v => { const n = numOr(v, null); return n == null ? 'var(--text)' : n > 0 ? 'var(--red)' : n < 0 ? 'var(--green)' : 'var(--text)'; };
const moneyColor = v => { const n = numOr(v, null); return n == null ? 'var(--muted)' : n > 0 ? 'var(--red)' : n < 0 ? 'var(--green)' : 'var(--muted)'; };

const badge = (txt, cls, tip) => txt ? `<span class="badge ${cls}"${tip ? ` title="${esc(tip)}"` : ''}>${esc(txt)}</span>` : '<span class="badge b-gray">-</span>';
const gapBadge = r => {
  const p = (r && r.anchorGaps) || [], d = (r && r.anchorGapsDerived) || [];
  if (!p.length) return '';
  const tip = `关键数据缺失：${p.join('、')}`
    + (d.length ? `；部分明细缺失：${d.join('、')}` : '');
  return `<span class="badge b-amber" title="${esc(tip)}">锚缺位×${p.length}</span>`;
};
const phaseB = v => badge(PHASE_CN[v]||v, v==='relay_heat'?'b-green':v==='divergence'?'b-amber':v==='collapse'?'b-red':v==='launch'?'b-blue':'b-gray');
const momB = v => badge(MOM_CN[v]||v, v==='accelerating'?'b-green':v==='holding'?'b-gray':v==='weakening'?'b-amber':'b-purple');
const ladderB = v => badge(LADDER_CN[v]||v, v==='pyramid'||v==='balanced'?'b-green':v==='fracture'?'b-amber':v==='inverted'?'b-red':'b-gray');
const moneyB = v => badge(MONEY_CN[v]||v, v==='strong'?'b-green':v==='neutral'?'b-gray':'b-red');
const gapDetailCell = d => {
  const p = (d && d.anchorGaps) || [], dv = (d && d.anchorGapsDerived) || [];
  if (!p.length && !dv.length) return '';
  const v = [];
  if (p.length) v.push(`<span style="color:#b45309">主锚：${esc(p.join('、'))}</span>`);
  if (dv.length) v.push(`<span style="color:var(--muted2)">子项：${esc(dv.join('、'))}</span>`);
  return `<div><div class="k">数据缺位</div><div class="v">${v.join(' ｜ ')}</div></div>`;
};
const stageColor = s => ({ice:'#38bdf8',start:'#34d399',ferment:'#f59e0b',climax:'#ef4444',retreat:'#94a3b8'}[s] || '#94a3b8');
const tempColor = v => v>=80?'#dc2626':v>=65?'#f59e0b':v>=45?'#2563eb':'#38bdf8';
// confChip/confTitle 共用
const confPct = c => (c == null || typeof c !== 'number' || !isFinite(c)) ? null : Math.round(c * 100);
const CONF_LOW = 0.35;   // 低于此值=模型两可（红芯片警示）
const CONF_OK = 0.6;     // 不低于此值=正常可读（灰芯片）
const confTitle = c => {
  const p = confPct(c);
  return p == null ? '' : `模型置信度 P${p}${c < CONF_LOW ? '（两可，勿当结论）' : ''}`;
};
const confAttr = c => { const t = confTitle(c); return t ? ` title="${esc(t)}"` : ''; };
const confChip = c => {
  const p = confPct(c);
  if (p == null) return '';
  const col = c >= CONF_OK ? 'var(--muted2)' : c >= CONF_LOW ? '#b45309' : '#dc2626';
  return ` <span title="${esc(confTitle(c))}" style="font-size:11px;font-weight:400;color:${col}">P${p}</span>`;
};
// 绿 idx≥60 / 红 idx<25 / 黄 40-60 且温度≥56
const zoneIdxColor = r => {
  return { green: 'var(--green)', toxic: 'var(--amber)', ice: 'var(--red)',
    mid: 'var(--muted)', neutral: 'var(--muted)', na: 'var(--muted)' }[zoneKey(zoneOf(r))] || 'var(--muted)';
};

const PHASE_COLOR = {relay_heat:'#16a34a', divergence:'#f59e0b', collapse:'#dc2626',
                     launch:'#2563eb', bottoming:'#0891b2', insufficient_evidence:'#cbd5e1'};
const MONEY_COLOR = {strong:'#16a34a', neutral:'#94a3b8', losing:'#dc2626',
                     insufficient_evidence:'#e2e8f0'};
const MONEY_ORDER = ['strong','neutral','losing','insufficient_evidence'];
const BAND_ORDER = ['0-25','25-40','40-60','≥60'];
const BAND_COLOR = {'0-25':'#38bdf8','25-40':'#94a3b8','40-60':'#f59e0b','≥60':'#16a34a'};
const MC_TURN_CN = {confirmed:'真转折', pending:'待确认', false:'假信号',
                    not_in_window:'非窗口', insufficient_evidence:'证据不足'};
const MC_RISK_CN = {high_collapse:'高位崩塌', space_compress:'空间压缩', none:'无显著',
                    insufficient_evidence:'证据不足'};
const MC_TURN_COLOR = {confirmed:'#16a34a', pending:'#f59e0b', false:'#dc2626',
                       not_in_window:'#94a3b8', insufficient_evidence:'#cbd5e1'};
const MC_RISK_COLOR = {high_collapse:'#dc2626', space_compress:'#f59e0b', none:'#16a34a',
                       insufficient_evidence:'#cbd5e1'};
// 判定分区 ZONE_DEF：分区列/筛选/KPI 定位/毒带命中清单
// 与分带观察五区赔率分区（ZONES_DEF）label 刻意不重名
const ZONE_DEF = {
  green:{label:'绿灯区', cls:'b-green', color:'#16a34a',
    tip:'指数≥60：历史次日溢价与盈亏比最优的强势区（观察线索，非买卖规则）'},
  toxic:{label:'毒带观察', cls:'b-amber', color:'#d97706',
    tip:'指数40-60且温度≥56：退潮期高温叠加区，历史次日表现偏负，谨慎观察'},
  ice:{label:'冰点观察', cls:'b-red', color:'#dc2626',
    tip:'指数<25：冰点区，历史次日大面比例偏高（观察线索，非买卖规则）'},
  mid:{label:'中性带 40-60', cls:'b-gray', color:'#94a3b8',
    tip:'指数40-60且温度<56（或当日无温度）：中性区，不判毒带'},
  neutral:{label:'中性带 25-40', cls:'b-gray', color:'#94a3b8',
    tip:'指数25-40：中性区'},
  na:{label:'—', cls:'b-gray', color:'#94a3b8', tip:'当日无连板指数数据'},
};
// 分区判定唯一实现，KPI/明细/命中清单共用
function zoneOf(r){
  if (!r || r.relayIndex == null) return ZONE_DEF.na;
  const idx = r.relayIndex, t = r.dayTemperature;
  if (idx >= 60) return ZONE_DEF.green;
  if (idx < 25) return ZONE_DEF.ice;
  if (idx >= 40 && t != null && t >= 56) return ZONE_DEF.toxic;
  if (idx >= 40) return ZONE_DEF.mid;
  return ZONE_DEF.neutral;
}
const zoneBadge = r => { const z = zoneOf(r);
  return `<span class="badge ${z.cls}" title="${esc(z.tip)}">${esc(z.label)}</span>`; };
const median = arr => { if (!arr || !arr.length) return null;
  const a = arr.slice().sort((p, q) => p - q), m = a.length >> 1;
  return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2; };
const meanOf = arr => (arr && arr.length) ? arr.reduce((p, q) => p + q, 0) / arr.length : null;
const fx1 = (v, suffix) => v == null || !isFinite(v) ? '--' : (v > 0 ? '+' : '') + v.toFixed(1) + (suffix || '');
const f0 = (v, suffix) => v == null || !isFinite(v) ? '--' : (v > 0 ? '+' : '') + v.toFixed(0) + (suffix || '');
const fp = (v, d) => v == null || !isFinite(v) ? '--' : v.toFixed(d == null ? 1 : d) + '%';   // 恒非负率值
const bandDoc = () => (STATE.band && STATE.band.ok && Array.isArray(STATE.band.days)) ? STATE.band : null;
const bandDays = () => { const b = bandDoc(); return b ? b.days.slice().sort((x, y) => x.d < y.d ? -1 : 1) : []; };
const bandDayMap = () => { const m = {}; for (const o of bandDays()) m[o.d] = o; return m; };
// 有次日实测的判定日（premA 非空⇔次日池/棒齐），客户端统计统一口径
const measurable = rows => rows.filter(o => o.premA != null);
let _bandMissingKey = '';
const bandDiagMissing = () => { const b = STATE.band || {};
  if (b.ok){ _bandMissingKey = ''; return ''; }
  // 后端长 hint 进 console；页内只留刷新按钮
  const key = (b.reason || '') + '|' + (b.hint || '');
  if (key !== _bandMissingKey){
    _bandMissingKey = key;
    if (window.sbLog) sbLog('warn', '[分带观察] 离线分带表未就绪（' + (b.reason || 'unknown') + '）——可点页内「刷新分带表」按钮');
    if (b.hint && window.console && console.log) console.log('[分带观察] 未就绪 hint\n' + b.hint);
  }
  return bandRefreshBtn(); };

// 分带表一键重算：后端后台任务跑诊断脚本（零模型调用），页面 5s 轮询
const bandRefreshBusy = () => !!(STATE.bandRefresh && STATE.bandRefresh.running);
const bandElapsed = ts => { if (!ts) return '?';
  const s = Math.max(0, Math.floor((Date.now() - new Date(ts).getTime()) / 1000));
  return s >= 60 ? `${Math.floor(s / 60)}m${s % 60}s` : `${s}s`; };
const bandRefreshBtn = (label) => {
  const st = STATE.bandRefresh || {};
  return `<button class="rerun"${st.running ? ' disabled' : ''}
    title="全窗约 5–9 分钟，完成后本页自动刷新"
    onclick="event.stopPropagation(); bandRefresh()">${esc(st.running ? `刷新中…（${bandElapsed(st.startedAt)}）` : (label || '刷新分带表'))}</button>`;
};
let _bandWarnKey = '';
function bandRefreshWarnHtml(){
  const st = STATE.bandRefresh || {};
  const latestD = ((STATE.series || []).slice(-1)[0] || {}).tradingDate || '';
  const w = (bandDoc() || {}).window || {};
  const lag = !!(latestD && w.end && latestD > w.end);
  if (!lag && !st.running && !st.error){ _bandWarnKey = ''; return ''; }
  const key = st.running ? 'running' : st.error ? 'error:' + st.error : 'lag:' + latestD + '>' + w.end;
  if (key !== _bandWarnKey){
    _bandWarnKey = key;
    if (st.running){
      if (window.sbLog) sbLog('info', '[分带观察] 分带表刷新中…（'
        + (st.startedAt ? String(st.startedAt).replace('T', ' ') + ' 起，已 ' + bandElapsed(st.startedAt) : '正在启动')
        + '），完成后本页自动刷新');
    } else if (st.error){
      if (window.sbLog) sbLog('error', '[分带观察] 分带表刷新失败（' + st.error + '）——旧表保留，可在页内重试');
    } else {
      if (window.sbLog) sbLog('warn', '[分带观察] 分带表与当前序列不同步（滞后：序列已到 ' + latestD
        + '，分带表止于 ' + w.end + '）——盘后链 16:00 会自动重算，或点页内「刷新分带表」按钮');
    }
    if (st.logTail && window.console && console.log) console.log('[分带观察] 刷新任务日志尾部\n' + st.logTail);
  }
  return bandRefreshBtn();
}
function renderBandRefreshWarn(){ const el = $('diagWarn'); if (el) el.innerHTML = bandRefreshWarnHtml(); }
// 接管已在跑的任务（多标签/重入不断链）
function bandRefreshAdopt(startedAt){
  STATE.bandRefresh = { running: true, startedAt: startedAt || null };
  renderBandRefreshWarn(); pollBandRefresh();
}
function bandRefreshSync(){
  if (bandRefreshBusy()) return;
  jget('/api/hotlist-jev/relay-band/refresh').then(st => {
    if (st && st.running) bandRefreshAdopt(st.startedAt);
  }).catch(() => {});
}
function bandRefresh(){
  if (bandRefreshBusy()) return;
  // 先占位再弹确认，防并发 POST
  STATE.bandRefresh = { running: true, startedAt: null };
  renderBandRefreshWarn();
  const ok = window.confirm('刷新离线分带表？\n\n全窗约 5–9 分钟。\n期间本页每 5 秒自动查询进度，完成后自动刷新。');
  if (!ok){ STATE.bandRefresh = null; renderBandRefreshWarn(); return; }
  jpost('/api/hotlist-jev/relay-band/refresh', {})
    .then(r => {
      if (r && r.ok){ bandRefreshAdopt(r.startedAt); return; }
      if (r && r.reason === 'already_running'){ bandRefreshAdopt(r.startedAt); return; }
      STATE.bandRefresh = { running: false, error: (r && (r.reason || r.error)) || 'unknown' };
      renderBandRefreshWarn();
    })
    .catch(err => {
      STATE.bandRefresh = { running: false, error: '请求失败：' + (err && err.message ? err.message : err) };
      renderBandRefreshWarn();
    });
}
function pollBandRefresh(){
  clearTimeout(STATE.bandRefreshTimer);
  STATE.bandRefreshTimer = setTimeout(() => {
    jget('/api/hotlist-jev/relay-band/refresh').then(st => {
      if (st && st.running){
        STATE.bandRefresh = { running: true, startedAt: st.startedAt, logTail: st.logTail };
        renderBandRefreshWarn(); pollBandRefresh(); return;
      }
      if (st && st.ok){ STATE.bandRefresh = null; renderBandRefreshWarn(); loadAll(); return; }
      const err = st && st.error ? st.error
        : (st && st.returncode != null) ? `exit ${st.returncode}`
        : '任务状态丢失（服务可能已重启），可重试';
      STATE.bandRefresh = { running: false, error: err, logTail: st && st.logTail };
      renderBandRefreshWarn(); loadAll();
    }).catch(err => {
      STATE.bandRefresh = { running: false, error: '轮询失败：' + (err && err.message ? err.message : err) };
      renderBandRefreshWarn();
    });
  }, 5000);
}

// 离线分带 JSON 为全窗预聚合；本页按窗口内逐日行客户端重算（与诊断脚本同式）
// BANDS/BAND_TXT 与诊断脚本同源
const bandKeyOf = v => v == null || !isFinite(v) ? null
  : (v < 25 ? '0-25' : v < 40 ? '25-40' : v < 60 ? '40-60' : '≥60');
// 五区赔率切口（与脚本 ZONE_* 同源；回避=温度叠加切分）
const ZONES_DEF = [
  ['绿灯 ≥60', o => o.idx >= 60],
  ['半绿 55-60', o => o.idx >= 55 && o.idx < 60],
  ['黄灯 25-55', o => o.idx >= 25 && o.idx < 55],
  ['回避 40-60∧温≥56', o => o.idx >= 40 && o.idx < 60 && o.temp != null && o.temp >= 56],
  ['红灯 <25', o => o.idx < 25],
];
const numOf = v => (typeof v === 'number' && isFinite(v)) ? v : null;
const meanOfN = (vs, d) => { const a = vs.filter(v => v != null);
  return a.length ? +(a.reduce((p, q) => p + q, 0) / a.length).toFixed(d == null ? 1 : d) : null; };
function pearsonOf(xs, ys){
  const n = xs.length; if (n < 3) return null;
  const mx = xs.reduce((a,b)=>a+b,0)/n, my = ys.reduce((a,b)=>a+b,0)/n;
  const sx = Math.sqrt(xs.reduce((a,b)=>a+(b-mx)**2,0)), sy = Math.sqrt(ys.reduce((a,b)=>a+(b-my)**2,0));
  if (!sx || !sy) return null;
  return +(xs.reduce((a,b,i)=>a+(b-mx)*(ys[i]-my),0)/(sx*sy)).toFixed(3);
}
function rankOf(xs){
  const idx = xs.map((v, i) => [v, i]).sort((a, b) => a[0] - b[0]);
  const r = new Array(xs.length); let i = 0;
  while (i < idx.length){ let j = i;
    while (j + 1 < idx.length && idx[j+1][0] === idx[i][0]) j++;
    const avg = (i + j) / 2 + 1; for (let k = i; k <= j; k++) r[idx[k][1]] = avg;
    i = j + 1; }
  return r;
}
const spearmanOf = (xs, ys) => xs.length < 3 ? null : pearsonOf(rankOf(xs), rankOf(ys));
// have 口径与脚本同式：premA!=null || promo!=null
function bandAgg(rows){
  rows = rows || bandDays();   // 分带观察等聚合行源=全量分带日（日期区间仅相位分线消费）
  const have = rows.filter(o => o.premA != null || o.promo != null);
  const agg = (keyFn) => {
    const g = {};
    for (const o of have){ const k = keyFn(o); if (k != null) (g[k] = g[k] || []).push(o); }
    return Object.keys(g).sort().map(k => {
      const a = g[k];
      return { name: k, n: a.length,
        promo: meanOfN(a.map(o => numOf(o.promo)), 1),
        hiPromo: meanOfN(a.map(o => numOf(o.hi_promo)), 1),
        premA: meanOfN(a.map(o => numOf(o.premA)), 1),
        premB: meanOfN(a.map(o => numOf(o.premB)), 1),
        bigface: meanOfN(a.map(o => numOf(o.bigface)), 1),
        negA: a.filter(o => (numOf(o.premA) || 0) < 0).length };
    });
  };
  const zones = ZONES_DEF.map(([name, pred]) => {
    const g = have.filter(o => pred(o) && o.premA != null);
    const pos = g.map(o => o.premA).filter(v => v > 0), neg = g.map(o => o.premA).filter(v => v <= 0);
    return { zone: name, n: g.length, mean: meanOfN(g.map(o => o.premA), 2),
      pos: pos.length, neg: neg.length, winAvg: meanOfN(pos, 2), loseAvg: meanOfN(neg, 2),
      bigface: meanOfN(g.map(o => numOf(o.bigface)), 2) };
  });
  const pair = (fx, fy) => { const xs = [], ys = [];
    for (const o of rows){ const a = fx(o), b = fy(o); if (a != null && b != null){ xs.push(a); ys.push(b); } }
    return { pearson: pearsonOf(xs, ys), spearman: spearmanOf(xs, ys), n: xs.length }; };
  const corr = {
    idx_premA: pair(o => numOf(o.idx), o => numOf(o.premA)),
    idx_premB: pair(o => numOf(o.idx), o => numOf(o.premB)),
    idx_promo: pair(o => numOf(o.idx), o => numOf(o.promo)),
    didx_premA: pair(o => numOf(o.didx), o => numOf(o.premA)),
    temp_premA: pair(o => numOf(o.temp), o => numOf(o.premA)),
  };
  return { rows, have, bands: agg(o => bandKeyOf(o.idx)), bandsTemp: agg(o => bandKeyOf(o.temp)),
    bandsPhase: agg(o => o.phase || null), bandsMoney: agg(o => o.money || null), zones, corr };
}
// 相位分段：连续同相位日聚为一段
function phaseSegments(rows){
  const out = [];
  for (const r of rows){
    const ph = r.phase || '?', last = out[out.length - 1];
    if (last && last.phase === ph){ last.end = r.d; last.n++; if (r.idx != null) last.idx.push(r.idx); }
    else out.push({phase: ph, start: r.d, end: r.d, n: 1, idx: r.idx == null ? [] : [r.idx]});
  }
  return out;
}
// timeoutMs=读口兜底超时（毫秒）：不传=行为不变；超时抛 AbortError 由调用方按读口失败降级。
// 页面超时须大于 :8008 代理 GET 自带上限（hotlist/market 20s、kpl 30s），
// 让代理的结构化降级包先行到达；页面超时只兜代理自身挂死/建连黑洞。
async function jget(path, timeoutMs){
  const r = await fetch(path, timeoutMs ? {signal: AbortSignal.timeout(timeoutMs)} : undefined);
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}
async function jpost(path, body, timeoutMs){
  const opt = {method: 'POST', headers: {'Content-Type': 'application/json'},
               body: JSON.stringify(body || {})};
  if (timeoutMs) opt.signal = AbortSignal.timeout(timeoutMs);
  const r = await fetch(path, opt);
  const txt = await r.text();
  try { return JSON.parse(txt); } catch (e) { throw new Error('HTTP ' + r.status); }
}

// EOD 全 null 按不可用走盘中降级（renderKpis/renderEod 共用）
const isEodUsable = e => !!(e && (e.answers || e.scores));

// 上一交易日只认严格早于选中日的条目；否则退回末条改称「最近可得」
function selectedDate(){ const el = $('date'); return el ? el.value : ''; }
function prevTradingDayRef(date){
  const ref = date || selectedDate();
  const before = STATE.series.filter(s => s && s.tradingDate && (!ref || s.tradingDate < ref));
  if (before.length) return { row: before[before.length - 1], label: '上一交易日' };
  const last = STATE.series.length ? STATE.series[STATE.series.length - 1] : null;
  return last ? { row: last, label: '最近可得' } : { row: null, label: '' };
}

const PCT_TITLE = '温度分位 = 当前温度在近 20 个交易日收盘温度中的排名；早期数据不足时为空';

let _loadSeq = 0;
async function loadAll(){
  const seq = ++_loadSeq;
  await calEnsure();   // 交易日历保鲜（节假日定位依赖；24h 内复用不重拉）
  // 空=实时当日：复盘/标签读口 date 必填，空日期归一为今天（盘中无档由读口回退链锚定最新档）
  const date = $('date').value || ymdLocal(new Date());
  
  try {
    [series, slots, labels, band, dieban, rise] = await Promise.all([
      jget('/api/hotlist-jev/relay-index?days=400' + (date ? '&date=' + date : '')),
      jget('/api/hotlist-jev/series' + (date ? '?date=' + date : '')),
      jget('/api/hotlist-jev/limitup-labels' + (date ? '?date=' + date + '&with_raw=1' : '?with_raw=1')),
      jget('/api/hotlist-jev/relay-band').catch(e => ({ ok: false, degraded: true,
        reason: 'band_read_failed: ' + (e && e.message ? e.message : '?') })),
      jget('/api/hotlist-jev/dieban-review' + (date ? '?date=' + date : '')).catch(e => ({ ok: false, degraded: true,
        reason: 'dieban_read_failed: ' + (e && e.message ? e.message : '?') })),
      jget('/api/hotlist-jev/rise-review' + (date ? '?date=' + encodeURIComponent(date) : '')).catch(e => ({ ok: false, degraded: true,
        reason: 'rise_read_failed: ' + (e && e.message ? e.message : '?') })),
    ]);
  } catch (err) {
    if (seq !== _loadSeq) return;
    $('srcPill').className = 'pill bad';
    $('srcPill').innerHTML = '<span class="dot"></span>数据源异常';
    $('refreshAt').textContent = '失败 ' + new Date().toLocaleTimeString('zh-CN', {hour12:false});
    return;
  }
  if (seq !== _loadSeq) return; // 过期响应不覆盖（切日期竞态守卫）
  // HTTP 200 + ok:false = 服务端读库失败，不得当作无数据
  if (series && series.ok === false) {
    $('srcPill').className = 'pill bad';
    $('srcPill').innerHTML = '<span class="dot"></span>数据暂不可用';
    $('refreshAt').textContent = '数据暂不可用 ' + new Date().toLocaleTimeString('zh-CN', {hour12:false})
      + (series.reason ? '（' + series.reason + '）' : '');
  }
  $('srcPill').className = (series && series.ok === false) ? 'pill bad' : 'pill';
  $('srcPill').innerHTML = (series && series.ok === false)
    ? '<span class="dot"></span>数据暂不可用' : '<span class="dot"></span>数据源正常';
  // 档期定位（日期分页）：requested 无档 → 框值定位生效日并重载，本回合渲染作废
  if (applyDateSnap(date, series, slots)) return;
  STATE.series = series.series || [];
  STATE.day = series.day || null;
  STATE.wzsBaseline = series.wzsBaseline || null;
  STATE.rawSlots = slots.slots || [];
  STATE.slots = STATE.rawSlots.filter(s => s.status === 'ok');
  STATE.eod = slots.eod;
  STATE.labels = labels;
  STATE.band = band;
  STATE.dieban = dieban;
  STATE.rise = rise;
  bandRefreshSync();
  // 当日完整存档预入缓存（展开零请求）
  if (STATE.day && STATE.day.tradingDate) STATE.relayDocs[STATE.day.tradingDate] = STATE.day;
  renderKpis(); renderSlots(); renderEod(); renderRelayMini();
  renderRelayTab(); renderLabels(); renderDieban(); renderRise();
  tlFetch();
  alFetch();
  nodesFetch(date);
  cycleFetch(date);
  if (STATE.view === 'relay') setView('relay/' + STATE.relayView);
  else renderCharts();
  $('refreshAt').textContent = '刷新 ' + new Date().toLocaleTimeString('zh-CN', {hour12:false});
}

function renderKpis(){
  // EOD 优先；未生成降级最新 ok 槽同题目读数，标签「盘中口径·最新槽 HH:MM」
  // isEodUsable 共用 renderKpis/renderEod，防口径分裂
  const eod = isEodUsable(STATE.eod) ? STATE.eod : null;
  const slot = STATE.slots.length ? STATE.slots[STATE.slots.length - 1] : null;
  const intraday = !eod && !!slot;
  const ea = eod ? (eod.answers || {}) : {};
  const sa = slot ? (slot.answers || {}) : {};
  // 日级↔槽级同题目映射：day_stage↔sequence_stage、day_temperature↔temperature、day_crowding↔crowding
  const stageAns = intraday ? (sa.sequence_stage || {}) : (ea.day_stage || {});
  const crowdAns = intraday ? (sa.crowding || {}) : (ea.day_crowding || {});
  const tempAns = intraday ? (sa.temperature || {}) : (ea.day_temperature || {});
  const tempRaw = intraday
    ? (slot.scores ? slot.scores.temperature : null)
    : (eod && eod.scores ? eod.scores.day_temperature : null);
  const temp = tempRaw != null ? Math.round(tempRaw) : null;
  const stage = stageAns.choice;
  const crowd = crowdAns.choice;
  const conf = stageAns.confidence;
  const frame = intraday ? (sa.frame_stage || {}).choice : null;
  const stageTxt = STAGE_CN[stage] || stage || '-';
  const stamp = intraday ? `盘中 · 最新槽 ${esc(slot.slotTime || '?')}` : '收盘数据';
  // 帧档与序列档分歧=瞬时冲击信号
  const stageSub = frame && frame !== stage ? `${stamp} · 当前帧 ${STAGE_CN[frame] || frame}` : stamp;
  const d = STATE.day || {};
  const relayReady = d.relayIndex != null;
  const prevRef = relayReady ? { row: null, label: '' } : prevTradingDayRef();
  const prev = prevRef.row;
  const relaySub = relayReady
    ? esc(d.tradingDate || '')
    : `收盘口径 · 15:30 后出数${prev ? `（${prevRef.label} ${esc(String(prev.tradingDate || '').slice(5))} = ${prev.relayIndex ?? '-'}）` : ''}`;
  const relayCard = (k, v, sub) => `<div class="kpi"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${sub}</div></div>`;
  const why = [];
  if (intraday) why.push('EOD 日级文档未生成（daily:15:30 收盘快照后出数），前四张卡取最新 ok 槽的同题目实时读数');
  const note = why.length ? `<div class="kpi-note">⏳ 盘中降级：${why.join('；')}。</div>` : '';
  $('kpiRow').innerHTML = note + `
    <div class="kpi"><div class="k">市场阶段${intraday ? '（盘中）' : '（收盘）'}</div><div class="v" style="color:${stage==='climax'?'#dc2626':stage==='ferment'?'#a16207':stage==='retreat'?'#64748b':'#2563eb'}">${stageTxt}</div><div class="s">${intraday ? stageSub : (PATTERN_CN[(ea.day_pattern||{}).choice] || '收盘数据')}</div></div>
    <div class="kpi"><div class="k">日级温度</div><div class="v" style="color:${tempColor(temp)}">${temp ?? '-'}${confChip(tempAns.confidence)}</div><div class="s">${stamp === '收盘数据' ? '0-100 · 参照20日' : stamp}</div></div>
    <div class="kpi"><div class="k">拥挤形态</div><div class="v" style="font-size:15px">${CROWD_CN[crowd]||'-'}${confChip(crowdAns.confidence)}</div><div class="s">${stamp}</div></div>
    <div class="kpi"><div class="k">档位置信</div><div class="v">P${conf!=null?Math.round(conf*100):'-'}</div><div class="s">${intraday ? 'sequence_stage' : 'day_stage'}</div></div>
    ${relayCard('连板情绪指数（观察）', `<span style="color:${zoneIdxColor(d)}">${d.relayIndex ?? '-'}</span>`, relaySub)}
    ${relayCard('接力相位', `${phaseB(d.relayPhase)}${confChip(((d.answers||{}).relay_phase||{}).confidence)}`, relaySub)}
    ${relayCard('接力边际', `${momB(d.relayMomentum)}${confChip(((d.answers||{}).relay_momentum||{}).confidence)}`, relaySub)}
    ${relayCard('梯队 / 钱效', `${ladderB(d.ladderHealth)} ${moneyB(d.moneyEffect)}`, relaySub)}
    ${nodesKpiCard()}`;
}

function nodesKpiCard(){
  const d = STATE.nodesData;
  const doc = d && d.doc;
  let v = '-', sub = '盘后链未跑 / 非交易日 / 无存档';
  if (doc){
    const dist = {};
    for (const r of (doc.rows || [])) dist[r.node] = (dist[r.node] || 0) + 1;
    v = `<span style="color:${dist.wzs ? '#16a34a' : 'var(--muted2)'}">弱转强 ${dist.wzs || 0}</span>`
      + (doc.status === 'degraded' ? ' <span class="badge b-amber" title="当日数据部分缺失">降级</span>' : '');
    sub = `主升 ${dist.mainline || 0} · 发酵 ${dist.fermenting || 0} · 冰点 ${dist.ice || 0} · 退潮 ${dist.collapse || 0}`
      + ` · ${esc(String(doc.tradingDate || '').slice(5))} 收盘定档`;
  } else if (d && d.error){
    v = '?'; sub = '读口异常：' + d.error;
  }
  return `<div class="kpi" style="cursor:pointer" title="点击进入板块节点页签（含盘中红盘提示）"
    onclick="setView('relay/nodes')"><div class="k">板块节点</div><div class="v">${v}</div><div class="s">${sub}</div></div>`;
}

function renderSlots(){
  const ui = STATE.detailUi.slot;
  STATE.slotEntries = STATE.rawSlots.map(s => ({ key: String(s._id || ('slot:' + s.slotTime)),
    kind: 'slot', label: String(s.slotTime || '?'), doc: s }));
  if (STATE.eod) STATE.slotEntries.push({ key: String(STATE.eod._id || 'eod'), kind: 'eod',
    label: 'EOD 情绪', doc: STATE.eod });
  const rows = STATE.rawSlots.map(s => {
    const a = s.answers || {};
    const stage = (a.frame_stage||{}).choice;
    const seq = (a.sequence_stage||{}).choice;
    const crowd = (a.crowding||{}).choice;
    const pct = (a.temperature||{}).percentile;
    // 温度唯一口径=scores.temperature（0-100）；answers.temperature.score 为 0-9 原始档，不可比
    const temp = s.scores ? s.scores.temperature : null;
    const t = temp != null ? Math.round(temp) : null;
    const entry = STATE.slotEntries.find(x => x.doc === s);
    const open = ui.openKey === entry.key;
    const stBadge = s.status !== 'ok'
      ? ` ${badge(s.status || '-', 'b-amber')}` : '';
    return `<tr class="lg-row${open ? ' open' : ''}" onclick="lgRow('slot', '${js(entry.key)}')">
    <td><span class="lg-caret">▶</span><span class="num">${esc(s.slotTime||'')}</span>${stBadge}</td>
    <td style="color:${stageColor(stage)};font-weight:700">${STAGE_CN[stage]||stage||'-'}${confChip((a.frame_stage||{}).confidence)}</td>
    <td>${seq && seq!==stage ? `<span style="color:${stageColor(seq)}">${STAGE_CN[seq]||seq}</span>${confChip((a.sequence_stage||{}).confidence)}` : ''}</td>
    <td><div class="flex"><span class="num" style="color:${tempColor(t)}">${t??'-'}</span><div class="bar"><i style="width:${t??0}%;background:${tempColor(t)}"></i></div></div>${confChip((a.temperature||{}).confidence)}</td>
    <td>${badge(CROWD_CN[crowd]||'-', crowd==='breadth_climax'?'b-red':crowd==='top_acceleration'?'b-amber':crowd==='late_seal_weakness'?'b-purple':'b-gray')}${confChip((a.crowding||{}).confidence)}</td>
    <td class="num" title="${PCT_TITLE}">${pct!=null?'P'+Math.round(pct*100):'-'}</td></tr>`
    + (open ? `<tr class="lg-detail"><td colspan="6">${detailHtml(entry, 'slot')}</td></tr>` : '');
  }).join('');
  const e = STATE.eod;
  let eodRow = '';
  if (e){
    const entry = STATE.slotEntries.find(x => x.kind === 'eod');
    const open = ui.openKey === entry.key;
    const u = e.usage || {};
    const cov = e.frameCoverage || {};
    const covGap = cov.hasCloseFrame === false || (cov.missingSlots || []).length || (cov.emptyEvidenceSlots || []).length;
    const covBadge = covGap
      ? ` ${badge(cov.frameCount === 0 ? '无帧'
          : cov.hasCloseFrame === false ? '无收盘帧'
          : `覆盖${cov.frameCount ?? '?'}/${cov.expectedCount ?? '?'}`, 'b-amber')}`
      : '';
    const legacyBadge = e.evidenceRawUnavailable
      ? ` ${badge('历史证据未落档', 'b-amber')}` : '';
    eodRow = `<tr class="lg-row${open ? ' open' : ''}" onclick="lgRow('slot', '${js(entry.key)}')">
    <td><span class="lg-caret">▶</span><span class="num">收盘</span>${badge(e.status || '-', e.status === 'ok' ? 'b-green' : 'b-amber')}${legacyBadge}${covBadge}</td>
    <td style="color:${stageColor(((e.answers||{}).day_stage||{}).choice)};font-weight:700">${STAGE_CN[((e.answers||{}).day_stage||{}).choice] || '-'}${confChip(((e.answers||{}).day_stage||{}).confidence)}</td>
    <td>日级</td>
    <td><div class="flex"><span class="num" style="color:${tempColor(e.scores ? Math.round(e.scores.day_temperature ?? NaN) : null)}">${e.scores && e.scores.day_temperature != null ? Math.round(e.scores.day_temperature) : '-'}</span></div>${confChip(((e.answers||{}).day_temperature||{}).confidence)}</td>
    <td>${badge(CROWD_CN[((e.answers||{}).day_crowding||{}).choice] || '-', 'b-gray')}${confChip(((e.answers||{}).day_crowding||{}).confidence)}</td>
    <td class="num" style="color:var(--muted)">${fmtTime(e.computedAt)}</td></tr>`
    + (open ? `<tr class="lg-detail"><td colspan="6">${detailHtml(entry, 'slot')}</td></tr>` : '');
  }
  $('slotTable').innerHTML = `<tr><th>槽位</th><th>框架阶段</th><th>序列</th><th>温度 0-100</th><th>拥挤形态</th><th title="${PCT_TITLE}">分位</th></tr>${rows || '<tr><td colspan="6" class="empty">当日无 ok 槽位文档</td></tr>'}${eodRow}`;
  $('slotHint').textContent = `${STATE.slots.length} 槽 · ${STATE.slots[0]?.slotTime||''} ~ ${STATE.slots.at(-1)?.slotTime||''} · 点击行查看调用日志 · P=模型置信度（红<35 两可勿当结论）`;
}

function renderEod(){
  const e = isEodUsable(STATE.eod) ? STATE.eod : null;
  const slot = STATE.slots.length ? STATE.slots[STATE.slots.length - 1] : null;
  const intraday = !e && !!slot;
  const a = e ? (e.answers || {}) : (slot ? (slot.answers || {}) : {});
  const sc = e ? (e.scores || {}) : (slot ? (slot.scores || {}) : {});
  const stageKey = intraday ? 'sequence_stage' : 'day_stage';
  const crowdKey = intraday ? 'crowding' : 'day_crowding';
  const tempKey = intraday ? 'temperature' : 'day_temperature';
  const head = intraday
    ? `<tr><th>维度</th><th>结论（盘中口径 · ${esc(slot.slotTime || '?')}）</th><th colspan=2>置信</th></tr>`
    : `<tr><th>维度</th><th>结论</th><th colspan=2>置信</th></tr>`;
  const rows = [
    ['日级档位', STAGE_CN[(a[stageKey]||{}).choice] || '-', (a[stageKey]||{}).confidence],
    // day_pattern 全日路径形态，槽级无对应题，盘中如实标不可算
    ['路径形态', intraday ? 'EOD 后判' : (PATTERN_CN[(a.day_pattern||{}).choice] || '-'),
     intraday ? null : (a.day_pattern||{}).confidence],
    ['拥挤形态', CROWD_CN[(a[crowdKey]||{}).choice] || '-', (a[crowdKey]||{}).confidence],
    ['日级温度', sc[tempKey] != null ? Math.round(sc[tempKey]) : '-', (a[tempKey]||{}).confidence],
  ].map(([k,v,c]) => `<tr><td style="color:var(--muted)">${k}</td><td class="num">${v}</td>
     <td>${c!=null?`<div class="bar"><i style="width:${Math.round(c*100)}%;background:#2563eb"></i></div>`:''}</td>
     <td class="num">${c!=null?'P'+Math.round(c*100):''}</td></tr>`).join('');
  // 缺槽/空证据/无帧分别披露
  const cov = e && e.frameCoverage;
  const emptySlots = ((cov && cov.emptyEvidenceSlots) || [])
    .map(x => typeof x === 'string' ? x : (x && x.slot)).filter(Boolean);
  const missingSlots = (cov && cov.missingSlots) || [];
  let covBits = [];
  if (e && e.evidenceRawUnavailable) {
    covBits.push('历史证据未落档（旧代文档），覆盖度不可核验');
  } else if (cov) {
    if (cov.frameCount === 0) covBits.push('当日无帧');
    if (cov.hasCloseFrame === false && cov.frameCount !== 0) covBits.push(`缺 15:00 收盘帧（末帧 ${esc(cov.lastSlot || '?')}）`);
    if (missingSlots.length) covBits.push(`缺槽位 ${esc(missingSlots.join('、'))}`);
    if (emptySlots.length) covBits.push(`空证据帧 ${esc(emptySlots.join('、'))}`);
  }
  const covCount = cov ? `（覆盖 ${cov.frameCount ?? '?'}/${cov.expectedCount ?? '?'}）` : '';
  const covNote = covBits.length
    ? `<div class="kpi-note">⚠️ 日级语料覆盖：${covBits.join('；')}${covCount}</div>`
    : '';
  $('eodCovNote').innerHTML = covNote;
  $('eodTable').innerHTML = head + rows;
}

function renderRelayMini(){
  const d = STATE.day;
  if (!d || d.relayIndex == null) {
    // 收盘池口径盘中无源：说清出数时点+参照日
    const ref = prevTradingDayRef();
    const prev = ref.row;
    const refTxt = prev ? `；${ref.label} ${esc(String(prev.tradingDate||'').slice(5))} 指数 ${prev.relayIndex ?? '-'}` : '';
    $('relayMini').innerHTML =
      `<div class="empty">当日无连板指数存档</div>
       <div style="font-size:12px;color:var(--muted2);margin-top:6px">收盘池口径（涨停/晋级/炸板），盘后 15:30 出数${refTxt}</div>`;
    return;
  }
  $('relayMini').innerHTML = `<div class="phase-big" style="color:${zoneIdxColor(d)}">${d.relayIndex}</div>
    <div class="flex" style="margin-top:8px">${phaseB(d.relayPhase)}${momB(d.relayMomentum)}${ladderB(d.ladderHealth)}${moneyB(d.moneyEffect)}</div>
    <div style="font-size:12px;color:var(--muted);margin-top:8px">${esc(d.model||'')}</div>`;
}

const RELAY_ENUM = { phase: Object.entries(PHASE_CN), momentum: Object.entries(MOM_CN),
  ladder: Object.entries(LADDER_CN), money: Object.entries(MONEY_CN) };
function rSel(label, key){
  const cur = STATE.relayFilter[key];
  const list = [['', label + ' · 全部']].concat(RELAY_ENUM[key]);
  return `<select title="${esc(label)}筛选" onchange="rSet('${key}', this.value)">`
    + list.map(([v, t2]) => `<option value="${esc(v)}"${cur === v ? ' selected' : ''}>${esc(t2)}</option>`).join('') + '</select>';
}
function rSet(k, v){ STATE.relayFilter[k] = v; STATE.relayPage = 1; renderRelayTab(); }
function rClear(){ STATE.relayFilter = { phase: '', momentum: '', wzs: '', ladder: '', money: '', zone: '' };
  STATE.relayPage = 1; renderRelayTab(); }
// 本表每页 20 条；KPI/分带等仍吃全量筛选集
const RELAY_PAGE_SIZE = 20;
function relayPageTotal(n){ return Math.max(1, Math.ceil(n / RELAY_PAGE_SIZE)); }
function relayPageSlice(rows, page){
  const total = relayPageTotal(rows.length);
  const p = Math.min(Math.max(1, page || 1), total);
  return {page: p, total: total, rows: rows.slice((p - 1) * RELAY_PAGE_SIZE, p * RELAY_PAGE_SIZE)};
}
function rPage(v){ STATE.relayPage = v; renderRelayTab(); }
function relayPager(page, total){
  const nav = total > 1
    ? `<button onclick="rPage(${page-1})"${page <= 1 ? ' disabled' : ''}>‹ 上一页</button>`
      + `<select class="pgjump" title="跳页" onchange="rPage(parseInt(this.value,10))">`
      + Array.from({length: total}, (_, i) => `<option value="${i+1}"${page === i+1 ? ' selected' : ''}>第 ${i+1} / ${total} 页</option>`).join('')
      + `</select>`
      + `<button onclick="rPage(${page+1})"${page >= total ? ' disabled' : ''}>下一页 ›</button>`
    : '';
  return `<span class="pager" id="relayPager">${nav}<span class="cnt">共 ${total} 页</span></span>`;
}
// series 客户端过滤；end=null 跟随最新
function ymdLocal(d){ return d.getFullYear() + '-' + String(d.getMonth()+1).padStart(2,'0') + '-' + String(d.getDate()).padStart(2,'0'); }
// 相位分线局部日期区间——仅相位分线页消费；
// 分带观察/情绪周期/龙头等行源=全量 series
function phaseRangeSeries(){
  if (!STATE.phaseRange){
    const last = (STATE.series[STATE.series.length-1] || {}).tradingDate;
    if (last) STATE.phaseRange = defaultRange();   // 默认与预设回退同源（近1月）；序列未到位不钉死空态
  }
  const {start, end} = STATE.phaseRange || {};
  return STATE.series.filter(r => { const dt = r.tradingDate || '';
    return (!start || dt >= start) && (!end || dt <= end); });
}
function rangeRefresh(){
  // 相位分线局部区间：只刷新相位页（图 + 分段统计）；其余子页行源不随区间联动
  renderCharts();
  renderPhasePanel();
}
function rRange(k, v){
  if (!STATE.phaseRange) STATE.phaseRange = {};
  STATE.phaseRange[k] = v || null;
  STATE.relayPreset = null;
  rangeRefresh();
}
function presetRange(kind){
  const last = (STATE.series[STATE.series.length-1] || {}).tradingDate;
  if (kind === 'all') return { start: null, end: null };
  if (!last) return null;
  const d = new Date(last + 'T00:00:00');
  d.setMonth(d.getMonth() - (kind === 'm1' ? 1 : 3)); d.setDate(d.getDate() + 1);
  return { start: ymdLocal(d), end: null };
}
const sameRange = (a, b) => !!a && !!b
  && (a.start || null) === (b.start || null) && (a.end || null) === (b.end || null);
function activePreset(){
  const rg = STATE.phaseRange;
  if (!rg) return null;
  return ['m1', 'm3', 'all'].find(k => sameRange(rg, presetRange(k))) || null;
}
function defaultRange(){ return presetRange('m1') || { start: null, end: null }; }
const presetOn = kind => activePreset() === kind;
function rPreset(kind){
  if (presetOn(kind)){
    const back = STATE.relayBack;
    STATE.phaseRange = back ? { start: back.start || null, end: back.end || null } : defaultRange();
    STATE.relayBack = null; STATE.relayPreset = null;
  } else {
    const rg = STATE.phaseRange;
    // 回退点仅在非预设区间进预设时记录，防死循环
    if (!activePreset()) STATE.relayBack = rg ? { start: rg.start || null, end: rg.end || null } : null;
    const next = presetRange(kind);
    if (next) STATE.phaseRange = next;
    STATE.relayPreset = kind;
  }
  rangeRefresh();
}
function rRangeBar(){
  const rg = STATE.phaseRange || { start: null, end: null };
  const last = (STATE.series[STATE.series.length-1] || {}).tradingDate || '';
  const pbtn = (kind, label) => `<button data-preset="${kind}" class="${presetOn(kind) ? 'on' : ''}"
      title="${presetOn(kind) ? '再点一次恢复上次区间' : '点选' + label}"
      onclick="rPreset('${kind}')">${label}</button>`;
  return `<input type="date" title="开始日期（留空=最早）" value="${esc(rg.start || '')}" onchange="rRange('start', this.value)">`
    + `<span class="sep">→</span>`
    + `<input type="date" title="结束日期（留空=跟随最新）" value="${esc(rg.end || last)}" onchange="rRange('end', this.value)">`
    + pbtn('m1', '近1月') + pbtn('m3', '近3月') + pbtn('all', '全部');
}
function winMount(){
  const holder = $('phaseRangeBar');
  if (!holder) return;
  const ae = document.activeElement;
  // 日期控件持焦→不重建 input（保原生选日器/光标）
  if (ae && ae.tagName === 'INPUT' && ae.type === 'date' && holder.contains(ae)){
    for (const btn of holder.querySelectorAll('button'))
      btn.classList.toggle('on', presetOn(btn.dataset.preset));
    return;
  }
  holder.innerHTML = rRangeBar();
}
// 相位分线窗口内的分带日（与全窗口 bandDays 同口径，叠加局部区间）
function phaseBandDays(){
  const set = new Set(phaseRangeSeries().map(r => r.tradingDate));
  return bandDays().filter(o => set.has(o.d));
}
function setRelaySort(key){
  const s = STATE.relaySort;
  if (s.key === key) s.dir = -s.dir; else { s.key = key; s.dir = key === 'date' || key === 'time' ? -1 : 1; }
  STATE.relayPage = 1;   // 排序键变更→回第 1 页
  renderRelayTab();
}
function sortMark(sortState, key){ return sortState.key === key ? (sortState.dir === 1 ? ' ▲' : ' ▼') : ''; }
// 领涨强度：龙一=3/龙二=2/龙三=1；缺位→null 恒垫后
function leadStrength(role){ return role === '龙一' ? 3 : role === '龙二' ? 2 : role === '龙三' ? 1 : null; }
function renderRelayTab(){
  // 周期五列数据源=market-cycle series，按 tradingDate 合并
  const cyc = (STATE.cycleData && STATE.cycleData.api && STATE.cycleData.api.series) || [];
  const cycleMap = {};
  for (const s of cyc) cycleMap[String(s.tradingDate)] = s;
  const cycMissTip = !STATE.cycleData
    ? '周期数据待加载'
    : STATE.cycleData.error
      ? '周期数据暂不可用'
      : (STATE.cycleData.loading && !STATE.cycleData.api)
        ? '周期数据加载中'
        : '该日无周期数据';
  const cycMiss = `<span style="color:var(--muted2)" title="${esc(cycMissTip)}">—</span>`;
  const mcCell = (v, cn, colors, qid, conf) => {
    if (v == null) return '<span style="color:var(--muted2)" title="该日无周期融合判定（早期历史日期）">—</span>';
    const col = colors && colors[v] ? ` style="color:${colors[v]};font-weight:600"` : '';
    return `<span${critConfTip(qid, v, cn[v] || v, null, conf)}${col}>${esc(cn[v] || v)}</span>`;
  };
  const f = STATE.relayFilter;
  const all = STATE.series;   // 判定明细行源=全量（区间为相位分线局部条件，不再全局）
  const shown = all.filter(r =>
    (!f.phase || (r.relayPhase || '') === f.phase)
    && (!f.momentum || (r.relayMomentum || '') === f.momentum)
    && (!f.ladder || (r.ladderHealth || '') === f.ladder)
    && (!f.money || (r.moneyEffect || '') === f.money)
    && (!f.wzs || (r.wzs && r.wzs.state === f.wzs))
    && (!f.zone || zoneKey(zoneOf(r)) === f.zone));
  renderRelayKpi(shown);
  renderLeaders();
  const s = STATE.relaySort;
  const wzsB = r => {
    const w = r.wzs;
    if (!w || !w.state) return '<span style="color:var(--muted2)">-</span>';
    if (w.state === 'wzs') return `<span class="badge b-green" title="弱转强（收盘确定）：昨日指数 ${esc(w.prevIdx)} → 今日 ${esc(w.idx)}，结构确认：${(w.confirm||[]).map(x=>x==='dt_down'?'跌停家数下降':'涨停家数上升').join('+')||'无'}">弱转强</span>`;
    if (w.state === 'strong') {
      const B = STATE.wzsBaseline;
      const cont = w.continuation
        ? `；弱转强次日延续（历史延续 ${B ? B.contOk + '/' + B.contTotal : '少见'}，多为一日游）` : '';
      return `<span class="badge b-blue" title="强势区（指数≥50）${cont}">强</span>`;
    }
    if (w.state === 'weak') return `<span class="badge b-amber" title="弱势区（指数≤40，含冰点）">弱</span>`;
    return '-';   // 未知枚举显式不标，不 fall-through
  };
  const wzsKey = r => ({ wzs: 3, strong: 2, weak: 1 }[(r.wzs || {}).state] || 0);
  const kv = { date: r => r.tradingDate || '', idx: r => r.relayIndex == null ? -1 : r.relayIndex,
    zone: r => zoneOf(r).label || '', wzs: wzsKey };
  const rows = shown.slice().sort((a, b) => { const va = kv[s.key](a), vb = kv[s.key](b);
    return (va < vb ? -1 : va > vb ? 1 : 0) * s.dir; });
  const pg = relayPageSlice(rows, STATE.relayPage);
  STATE.relayPage = pg.page;
  const pageRows = pg.rows;
  const th = (label, key) => `<th class="sortable" onclick="setRelaySort('${key}')">${label}${sortMark(s, key)}</th>`;
  const body = pageRows.map(r => {
    const open = STATE.detailUi.relay.openKey === (r.tradingDate || '');
    const focused = STATE.relayFocus === r.tradingDate;
    const dkey = js(r.tradingDate || '');
    const a = r.answers || {};
    const cy = cycleMap[String(r.tradingDate || '')];
    const ceil = (cy && cy.ceiling) || {};
    const ev = cy ? ((cy.eventTypes || []).map(t => CYCLE_EV_MARK[t] || esc(t)).join(' ')
      || '<span style="color:var(--muted2)">—</span>') : cycMiss;
    // 展开/收敛只归左侧三角（stopPropagation）
    return `<tr class="lg-row${open ? ' open' : ''}${focused ? ' focus' : ''}" onclick="relayRow('${dkey}')">
    <td class="num"><span class="lg-caret" title="展开/收起判定日志"
      onclick="event.stopPropagation(); relayToggle('${dkey}')">▶</span>${(r.tradingDate||'').slice(5)}${gapBadge(r)}</td>
    <td class="num" style="color:${zoneIdxColor(r)};font-size:14px"><span${confAttr((a.relay_index||{}).confidence)}>${r.relayIndex ?? '-'}</span></td>
    <td>${zoneBadge(r)}</td>
    <td><span${critConfTip('relay_phase', r.relayPhase, '相位', PHASE_DESC[r.relayPhase], (a.relay_phase||{}).confidence)}>${phaseB(r.relayPhase)}</span></td>
    <td><span${critConfTip('relay_momentum', r.relayMomentum, '边际', MOM_DESC[r.relayMomentum], (a.relay_momentum||{}).confidence)}>${momB(r.relayMomentum)}</span></td>
    <td>${wzsB(r)}</td>
    <td><span${critConfTip('ladder_health', r.ladderHealth, '梯队', LADDER_DESC[r.ladderHealth], (a.ladder_health||{}).confidence)}>${ladderB(r.ladderHealth)}</span></td>
    <td><span${critConfTip('money_effect', r.moneyEffect, '钱效', MONEY_DESC[r.moneyEffect], (a.money_effect||{}).confidence)}>${moneyB(r.moneyEffect)}</span></td>
    <td>${mcCell(r.turnQuality, MC_TURN_CN, MC_TURN_COLOR, 'turn_quality', (a.turn_quality||{}).confidence)}</td>
    <td>${mcCell(r.riskAhead, MC_RISK_CN, MC_RISK_COLOR, 'risk_ahead', (a.risk_ahead||{}).confidence)}</td>
    <td class="num">${ceil.maxBoard != null ? ceil.maxBoard : (cy ? '—' : cycMiss)}</td>
    <td class="num">${ceil.threePlusN != null ? ceil.threePlusN : (cy ? '—' : cycMiss)}</td>
    <td>${cy ? cycleAnchorCell(cy.anchor && cy.anchor.main) : cycMiss}</td>
    <td>${cy ? cycleAnchorCell(cy.anchor && cy.anchor.growth) : cycMiss}</td>
    <td>${ev}</td></tr>`
    + (open ? `<tr class="lg-detail"><td colspan="15">${detailHtml(relayEntryOf(r), 'relay')}</td></tr>` : '');
  }).join('');
  STATE.relayEntries = shown.map(r => relayEntryOf(r));
  const bar = $('relayFilterBar');
  const ae = document.activeElement;
  if (!(ae && bar.contains(ae) && ae.tagName === 'SELECT' && !ae.classList.contains('pgjump')))
    bar.innerHTML = rSel('相位', 'phase') + rSel('边际', 'momentum')
      + rWzsSel() + rSel('梯队', 'ladder')
      + rSel('钱效', 'money')
      + rZoneSel()
      + `<button onclick="rClear()">清除筛选</button>` + relayPager(pg.page, pg.total);
  else {
    // 筛选 select 持焦时 bar 不重建；分页单独刷新
    const pgEl = $('relayPager'); if (pgEl) pgEl.innerHTML = relayPager(pg.page, pg.total);
  }
  $('relayTable').innerHTML = `<tr>${th('日期', 'date')}${th('指数', 'idx')}${th('分区', 'zone')}<th>相位</th><th>边际</th><th>节点</th><th>梯队</th><th>钱效</th><th>转折质量</th><th>前瞻风险</th><th>天花板</th><th>≥3板</th><th>主板龙一</th><th>双创龙一</th><th>事件</th></tr>`
    + (body || '<tr><td colspan="15" class="empty">无匹配判定（调整区间或筛选条件）</td></tr>');
  const ch = $('relayCycleHint');
  if (ch){
    const cd = STATE.cycleData;
    if (cd && cd.error) ch.textContent = '周期五列数据暂缺：' + cd.error + '（其余列不受影响，顶栏刷新可重试）';
    else if (cd && cd.api) ch.textContent = `周期五列：覆盖 ${cyc.length} 个交易日 · ${cd.api.degradedCount || 0} 日数据暂缺（缺日显 —）`;
    else if (cd && cd.loading) ch.textContent = '周期五列加载中…';
    else ch.textContent = '周期五列待取数';
  }
  renderRelayAnalysis();
}
// 分区筛选枚举与 zoneOf 同源
const ZONE_FILTER_LIST = ['green', 'toxic', 'mid', 'neutral', 'ice', 'na']
  .map(k => [k, ZONE_DEF[k].label === '—' ? '无指数' : ZONE_DEF[k].label]);
function rWzsSel(){
  const cur = STATE.relayFilter.wzs || '';
  return `<select title="弱转强筛选（按规则计算，非 AI 判断）" onchange="rSet('wzs', this.value)">`
    + [['', '节点 · 全部'], ['wzs', '弱转强'], ['strong', '强'], ['weak', '弱']]
        .map(([v, t]) => `<option value="${esc(v)}"${cur === v ? ' selected' : ''}>${esc(t)}</option>`).join('')
    + `</select>`;
}
function rZoneSel(){
  const cur = STATE.relayFilter.zone;
  return `<select title="分区筛选（判定分区，非分带观察页的赔率分区）" onchange="rSet('zone', this.value)">`
    + [['', '判定分区 · 全部']].concat(ZONE_FILTER_LIST)
        .map(([v, t]) => `<option value="${esc(v)}"${cur === v ? ' selected' : ''}>${esc(t)}</option>`).join('')
    + `</select>`;
}
const critText = (qid, choice) => {
  const c = STATE.criteria && STATE.criteria[qid];
  return (c && c[choice]) || null;
};
const tierDesc = (qid, choice, fallback) => bizTip(critText(qid, choice) || fallback || '—');
// 两段以「；」拼接，缺段只出在场段
const bizTip = t => String(t || '')
  .replace(/状态机未判 wzs\/突破/g, '规则未判弱转强/突破')
  .replace(/（V2d 收紧）/g, '（收紧口径）')
  .replace(/\bwzs\b/g, '弱转强');
const critConfTip = (qid, choice, label, fallback, conf) => {
  const parts = [];
  const t = bizTip(critText(qid, choice) || fallback);
  if (t) parts.push(label + '判据：' + t);
  const ct = confTitle(conf);
  if (ct) parts.push(ct);
  return parts.length ? ` title="${esc(parts.join('；'))}"` : '';
};
function renderRelayKpi(shown){
  const rows = shown || [];
  const focus = (STATE.relayFocus && rows.find(r => r.tradingDate === STATE.relayFocus)) || null;
  const dayOk = STATE.day && STATE.day.relayIndex != null;
  const fallback = !focus && !dayOk ? (rows[rows.length - 1] || null) : null;
  const d = focus || (dayOk ? STATE.day : fallback) || STATE.day || {};
  const label = focus ? `行选 ${String(d.tradingDate || '').slice(5)}`
    : dayOk ? '' : (fallback ? `最新 ${String(d.tradingDate || '').slice(5)}` : '无存档');
  const dateBig = focus || fallback ? String(d.tradingDate || '').slice(5) : '';
  const src = focus ? '行选' : fallback ? '最新' : '';
  const aOf = k => ((d.answers || {})[k] || {});
  const tipMode = STATE.relayView === 'detail';
  const cf = c => tipMode ? '' : confChip(c);
  const cv = c => tipMode ? confAttr(c) : '';
  const card = (k, v, sub, conf) => `<div class="kpi"><div class="k">${k}</div><div class="v" style="font-size:16px"${cv(conf)}>${v}</div><div class="s kpi-desc" title="${esc(sub)}">${esc(sub)}</div></div>`;
  $('relayKpi').innerHTML =
    `<div class="kpi"><div class="k">连板情绪指数（观察）</div><div class="v phase-big" style="color:${zoneIdxColor(d)}"${cv(aOf('relay_index').confidence)}>${d.relayIndex ?? '-'}${cf(aOf('relay_index').confidence)}</div>`
    + `<div class="kpi-day">${dateBig ? `${dateBig}${src ? ` <span class="kpi-src-tag">${src}</span>` : ''}` : ''}</div>`
    + `<div class="s kpi-desc">${d.relayIndex == null ? '无指数存档' : `0-100 · ${esc(zoneOf(d).label)} · ${esc(label || '当日存档')}`}</div></div>`
    + card('接力相位', `${phaseB(d.relayPhase)}${cf(aOf('relay_phase').confidence)}`, tierDesc('relay_phase', d.relayPhase, PHASE_DESC[d.relayPhase]), aOf('relay_phase').confidence)
    + card('边际方向', `${momB(d.relayMomentum)}${cf(aOf('relay_momentum').confidence)}`, tierDesc('relay_momentum', d.relayMomentum, MOM_DESC[d.relayMomentum]), aOf('relay_momentum').confidence)
    + card('梯队结构', `${ladderB(d.ladderHealth)}${cf(aOf('ladder_health').confidence)}`, tierDesc('ladder_health', d.ladderHealth, LADDER_DESC[d.ladderHealth]), aOf('ladder_health').confidence)
    + card('接力钱效', `${moneyB(d.moneyEffect)}${cf(aOf('money_effect').confidence)}`, tierDesc('money_effect', d.moneyEffect, MONEY_DESC[d.moneyEffect]), aOf('money_effect').confidence)
    + `<div class="kpi" title="${esc(zoneOf(d).tip)}"><div class="k">分区定位</div><div class="v" style="font-size:16px">${zoneBadge(d)}</div><div class="s kpi-desc">${d.dayTemperature != null ? '温度 ' + d.dayTemperature.toFixed(1) : '温度缺'}</div></div>`
    + (d.turnQuality != null ? card('转折质量', `<span style="color:${MC_TURN_COLOR[d.turnQuality]||'#94a3b8'}">${MC_TURN_CN[d.turnQuality]||d.turnQuality}</span>${cf(aOf('turn_quality').confidence)}`, tierDesc('turn_quality', d.turnQuality, MC_TURN_CN[d.turnQuality]), aOf('turn_quality').confidence) : '')
    + (d.riskAhead != null ? card('前瞻风险', `<span style="color:${MC_RISK_COLOR[d.riskAhead]||'#94a3b8'}">${MC_RISK_CN[d.riskAhead]||d.riskAhead}</span>${cf(aOf('risk_ahead').confidence)}`, tierDesc('risk_ahead', d.riskAhead, MC_RISK_CN[d.riskAhead]), aOf('risk_ahead').confidence) : '');
}

// 数据=该日存档 relayStructure；旧代档无此字段
