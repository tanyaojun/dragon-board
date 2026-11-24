const SECTOR_BASIS_CN = {
  three_day_survivors: '三日链存活股归属最多',
  promoted: '存活是真零（三日链可算），改用今日晋级股归属',
  d0_count: '存活与晋级均为真零（三日链可算），改用今日板块涨停家数',
  chain_na: '三日链不可算，改用今日板块涨停家数',
};
const PSEUDO_BOARDS = new Set(['其他', '公告', '新股']);
const STATUS_CN = { sealed: '封板', broken: '断板', suspended: '停牌跳过', unknown: '不可验' };
const rangeTextOf = (boards, days) => (!boards || boards <= 1) ? '首板' : (days ? days + '天' + boards + '板' : boards + '板');
const streakText = v => (typeof v === 'number' && isFinite(v)) ? v : '不可算';

function leadersKey(){
  const rows = (typeof rangedSeries === 'function' ? rangedSeries() : STATE.series) || [];
  if (STATE.relayFocus && rows.some(r => r.tradingDate === STATE.relayFocus)) return STATE.relayFocus;
  const dayOk = STATE.day && STATE.day.relayIndex != null;
  if (dayOk) return STATE.day.tradingDate || '';
  const last = rows.length ? rows[rows.length - 1] : null;
  return (last && last.tradingDate) || (STATE.day && STATE.day.tradingDate) || '';
}
function renderLeaders(){
  const key = leadersKey();
  const hostS = $('sectorChain'), hostL = $('leaderStruct');
  const hintS = $('sectorChainHint'), hintL = $('leaderStructHint');
  if (!key){
    hostS.innerHTML = '<div class="prov">无连板指数存档，无法展示板块/龙头结构。</div>';
    hostL.innerHTML = ''; hintS.textContent = ''; hintL.textContent = '';
    return;
  }
  const raw = STATE.relayDocs[key];
  if (raw === undefined || (raw && raw.__loading)){
    relayDocFetch(key);   // 占位防并发；拉回后重跑
    hostS.innerHTML = '<div class="prov">加载中…</div>'; hostL.innerHTML = '';
    hintS.textContent = ''; hintL.textContent = '';
    return;
  }
  if (relayDocIsErr(raw)){
    hostS.innerHTML = '<div class="prov" style="color:var(--red)">该日存档拉取失败（点判定明细行可重试）。</div>';
    hostL.innerHTML = ''; hintS.textContent = ''; hintL.textContent = '';
    return;
  }
  if (raw === null){
    hostS.innerHTML = '<div class="prov">该日无连板指数存档（服务端确认），无法展示板块/龙头结构。</div>';
    hostL.innerHTML = ''; hintS.textContent = ''; hintL.textContent = '';
    return;
  }
  const doc = raw;
  const st = doc.relayStructure;
  if (!st){
    const ver = doc.questionSetVersion ? esc(doc.questionSetVersion) : '旧代';
    hostS.innerHTML = `<div class="prov">该日档案为 ${ver}，未采集板块/龙头结构（relayStructure 字段缺失）。</div>`;
    hostL.innerHTML = ''; hintS.textContent = ''; hintL.textContent = '旧代文档不回改，需重放该日';
    return;
  }
  const main = st.mainline || {};
  const dates = st.dates || {};
  const chain = st.chain || {};
  const chainOk = !!chain.ok;
  const chainReason = chain.reason || '链日数据缺失';
  hintS.textContent = main.name
    ? `主线 ${main.name} · 依据 ${SECTOR_BASIS_CN[main.basis] || '—'}`
    : '主线不可算';
  const dayCell = d => (d == null ? '缺失'
    : (!d.count ? '0 只（未上榜）' : `${d.count} 只 / 最高 ${d.maxBoardText || '?'}`));
  const rows = st.sectors || [];
  if (!rows.length){
    hostS.innerHTML = `<div class="prov">板块结构不可算：${esc((st.degraded || []).join('；') || '韭研 final 缺失')}</div>`;
  } else {
    const heads = ['d2', 'd1', 'd0'].map(k => {
      if (k === 'd0') return String(dates.d0 || '').slice(5) || 'D0';
      return dates[k] ? String(dates[k]).slice(5) : (k === 'd2' ? 'D-2 历史不足' : 'D-1 历史不足');
    });
    hostS.innerHTML = '<div class="lg-table"><table><tr><th>板块</th>'
      + heads.map(h => `<th>${esc(h)}</th>`).join('')
      + '<th>三日存活</th><th>今日晋级</th><th>连续top3</th><th>龙一</th></tr>'
      + rows.map(s => {
          const isMain = !!main.name && s.name === main.name;
          const dg = s.dragon || {};
          const isPseudo = PSEUDO_BOARDS.has(s.name);
          const mainTag = isPseudo ? '主线·泛板块' : '主线';
          const tag = isMain ? ` <span class="badge b-purple">${mainTag}</span>`
            : (isPseudo ? ' <span class="badge b-gray" title="韭研泛板块（非题材），不参与主线选择">泛板块</span>' : '');
          const surv = !chainOk ? `<span style="color:var(--muted)">不可算（${esc(chainReason)}）</span>`
            : `${s.survivors || 0}${s.survivors ? ' · ' + esc((s.survivorNames || []).join('、')) : ''}`;
          const prom = !chainOk ? '不可算' : `${s.promoted || 0}`;
          const drg = dg.name || dg.code
            ? `${esc(dg.name || dg.code)}（${esc(rangeTextOf(dg.boards, dg.days))}·连板${esc(String(streakText(dg.streak)))}）`
            : '—';
          return `<tr${isMain ? ' style="background:#f5f3ff"' : ''}>`
            + `<td>${esc(s.name)}${tag}</td>`
            + ['d2', 'd1', 'd0'].map(k => `<td class="num">${esc(dayCell(s[k]))}</td>`).join('')
            + `<td class="num">${surv}</td><td class="num">${prom}</td>`
            + `<td class="num">${s.top3Streak || 0}</td><td>${drg}</td></tr>`;
        }).join('') + '</table></div>'
      + (main.pseudoExcluded
          ? `<div class="prov" style="margin-top:6px">泛板块「${esc(main.pseudoExcluded)}」家数/存活更多但非题材口径，主线已排除。</div>`
          : '')
      + ((main.name && PSEUDO_BOARDS.has(main.name))
          ? '<div class="prov" style="margin-top:6px">真题材全无证据，主线为泛板块兜底。</div>' : '');
  }

  const tl = st.totalLeader, sl = st.sentimentLeader, gen = st.genesis || {};
  const succ = st.succession || {}, pl = succ.prevLeader;
  const kv = (k, v, cls) => `<div><div class="k">${esc(k)}</div><div class="v${cls ? ' ' + cls : ''}">${v}</div></div>`;
  if (!tl){
    hostL.innerHTML = `<div class="prov">龙头结构不可算：${esc((st.degraded || []).join('；') || '韭研 final 缺失')}</div>`;
    hintL.textContent = '';
    return;
  }
  hintL.textContent = `该日 ${esc(String(doc.tradingDate || key).slice(5))} · ${esc(doc.questionSetVersion || '')}`;
  const totalTxt = `${esc(tl.name)}（${esc(tl.code)}）· ${esc(tl.rangeText)} · 真连板 ${esc(String(streakText(tl.streak)))}`
    + ` · ${esc(tl.sector || '?')}板块 · 封板 ${esc(tl.time || '?')} · 板内带动 ${tl.pull || 0} 只`
    + ` · 热榜${tl.rank ? '第' + tl.rank + '名' : '未上榜'}`
    + (tl.label ? ` · 标签 ${esc(tl.label)}/${esc(tl.freshness || '')}` : '');
  const sentTxt = sl
    ? `${esc(sl.name)}（${esc(sl.code)}）· 真连板 ${esc(String(sl.streak))} · ${esc(sl.rangeText)}`
      + ` · ${esc(sl.sector || '?')}板块 · 封板 ${esc(sl.time || '?')}`
    : '<span style="color:var(--muted)">不可算（池内无真连板可验）</span>';
  const sameTxt = !sl ? '不可判'
    : (st.sameStock === true ? '同一只'
       : (st.sameStock === false ? '不同（总龙头区间高度最高、情绪龙头真连板最高）' : '不可判'));
  const dragonName = (main.dragon || {}).name;
  const riseTxt = !main.name ? '不可判（主线不可算）'
    : (st.leaderIsMainlineDragon
        ? `是主线板块「${esc(main.name)}」的龙一 → 由主线板块龙头升位`
        : `不是主线板块「${esc(main.name)}」的龙一（该板块龙一为 ${esc(dragonName || '不可算')}）→ 龙头与主线分离`);
  const genTxt = gen.firstBoardDate
    ? `首板 ${esc(gen.firstBoardDate.slice(5))}（${gen.tradingDaysAgo === 0 ? '当日' : gen.tradingDaysAgo + ' 个交易日前'}）→ 区间 ${esc(tl.rangeText)}`
      + `（${gen.breaks == null ? '断板次数不可算' : '区间内断板 ' + gen.breaks + ' 次'}）→ 当前真连板 ${esc(String(streakText(gen.streak)))}`
      + (gen.degraded ? ` <span style="color:var(--muted)">· ${esc(gen.degraded)}</span>` : '')
    : `<span style="color:var(--muted)">不可算（${esc(gen.degraded || '首板日不可得')}）</span>`;
  const succTxt = pl
    ? (succ.changed
        ? `${esc(String(succ.prevDate || '').slice(5))} ${esc(pl.name)} → 今日换龙头（${succ.prevStatus === 'sealed' ? '旧龙头仍封板、位次被超越' : '旧龙头今日' + (STATUS_CN[succ.prevStatus] || '不可验')}）`
        : `${esc(String(succ.prevDate || '').slice(5))} ${esc(pl.name)} → 今日延续`)
    : `不可算（${esc(succ.degraded || '无上一交易日/韭研 final 缺失')}）`;
  hostL.innerHTML = `<div class="grid g2" style="gap:10px 18px">`
    + kv('总龙头', totalTxt)
    + kv('情绪龙头', sentTxt)
    + kv('一致性', sameTxt)
    + kv('升位关系', riseTxt)
    + `<div style="grid-column:1/-1">${kv('诞生轨迹', genTxt)}</div>`
    + `<div style="grid-column:1/-1">${kv('更替', succTxt)}</div>`
    + '</div>'
    + ((st.degraded || []).length
        ? `<div class="prov" style="margin-top:8px;color:#b45309">降级披露：${esc((st.degraded || []).join('；'))}</div>` : '');
}
// 判定明细展开：按日懒拉完整存档（relayDocs 缓存）
// relayDocs 三态：undefined=未拉；{__err:true}=失败可重试；对象/null=已拉（null=无档）
function relayDocIsErr(v){ return !!(v && v.__err); }
function relayEntryOf(r){
  const date = String(r.tradingDate || '');
  const raw = STATE.relayDocs[date];
  const doc = (raw === undefined || relayDocIsErr(raw)) ? r : (raw || r);
  return { key: date, kind: 'relay', label: date + ' 连板指数', doc: doc || r,
           docErr: relayDocIsErr(raw) };
}
function relayRow(key){
  // 点行=只选中（KPI 联动）；再点取消
  STATE.relayFocus = STATE.relayFocus === key ? null : key;
  renderRelayTab();
}
// 左侧三角：展开/收敛调用日志（不动选中态）
function relayToggle(key){
  const ui = STATE.detailUi.relay;
  if (ui.openKey === key){ ui.openKey = null; ui.q1 = ''; ui.q2 = ''; renderRelayTab(); return; }
  ui.openKey = key; ui.q1 = ''; ui.q2 = '';
  relayDocFetch(key);
  renderRelayTab();
}
function relayDocFetch(key){
  const cur = STATE.relayDocs[key];
  if (cur !== undefined && !relayDocIsErr(cur)) return;
  STATE.relayDocs[key] = { __err: false, __loading: true };
  jget('/api/hotlist-jev/relay-index?days=1&date=' + encodeURIComponent(key))
    .then(r => {
      STATE.relayDocs[key] = (r && r.ok === false) ? { __err: true } : (r.day || null);
      renderRelayTab();
    })
    .catch(() => { STATE.relayDocs[key] = { __err: true }; renderRelayTab(); });
}
// 真实 jev 调用（≈7.5K tokens）POST /relay-index/rerun；成功丢弃旧存档刷新
function relayRerun(key){
  if (STATE.rerunBusy) return;   // 防并发：模型调用有成本，全局同时只允许一次
  const ok = window.confirm(`重跑 ${key} 连板指数？\n\n将真实调用 jev 模型（约 7.5K tokens）重新判定该日并覆盖存档。\n建议仅在数据异常或需要更新时使用。`);
  if (!ok) return;
  STATE.rerunBusy = key;
  STATE.rerunMsg = null;
  renderRelayTab();
  jpost('/api/hotlist-jev/relay-index/rerun', { date: key, force: true })
    .then(r => {
      STATE.rerunBusy = null;
      STATE.rerunMsg = { key: key, ok: !!(r && r.ok), text: (r && r.ok)
        ? `重跑成功：指数 ${r.relayIndex ?? '-'} · ${r.relayPhase || '-'}（${r.errorCode || 'ok'}）`
        : `重跑未成功（${rerunErrHead(r)}）：${rerunErrBody(r)}` };
      delete STATE.relayDocs[key];
      return loadAll();
    })
    .then(() => relayDocFetch(key))
    .catch(err => {
      STATE.rerunBusy = null;
      STATE.rerunMsg = { key: key, ok: false,
        text: '重跑请求失败：' + (err && err.message ? err.message : err) };
      renderRelayTab();
    });
}
// 真实 jev 调用（≈3K tokens）POST /slots/rerun；成功重拉当日全部槽
function slotRerun(key){
  if (STATE.rerunBusy) return;
  const e = (STATE.slotEntries || []).find(x => x.key === key);
  const d = e && e.doc;
  if (!d) return;
  const label = `${d.tradingDate || ''} ${d.slotTime || ''}`.trim();
  const ok = window.confirm(`重跑 ${label} 盘中槽位情绪？\n\n将真实调用 jev 模型（约 3K tokens）重新判定该槽并覆盖存档。\n建议仅在数据异常或缺失时使用。`);
  if (!ok) return;
  STATE.rerunBusy = key;
  STATE.rerunMsg = null;
  renderSlots();
  jpost('/api/hotlist-jev/slots/rerun', { tradingDate: d.tradingDate, slotTime: d.slotTime,
    snapshotType: d.snapshotType || 'half_hour', datasetId: d.datasetId || 'dragonboard_live' })
    .then(r => {
      STATE.rerunBusy = null;
      STATE.rerunMsg = { key: key, ok: !!(r && r.ok), text: (r && r.ok)
        ? `重跑成功：槽位 ${d.slotTime} · 温度 ${(r.slot && r.slot.scores && r.slot.scores.temperature) ?? '-'}`
        : `重跑未成功（${rerunErrHead(r)}）：${rerunErrBody(r)}` };
      return loadAll();
    })
    .catch(err => {
      STATE.rerunBusy = null;
      STATE.rerunMsg = { key: key, ok: false,
        text: '重跑请求失败：' + (err && err.message ? err.message : err) };
      renderSlots();
    });
}
// POST /eod/rerun；成功重拉当日 EOD
function eodRerun(key){
  if (STATE.rerunBusy) return;
  const e = (STATE.slotEntries || []).find(x => x.key === key && x.kind === 'eod');
  const d = e && e.doc;
  if (!d) return;
  const ok = window.confirm(`重跑 ${d.tradingDate || ''} 日级情绪？\n\n将真实调用 jev 模型（约 4K tokens）重新判定当日收盘数据并覆盖存档。\n建议仅在数据异常或缺失时使用。`);
  if (!ok) return;
  STATE.rerunBusy = key;
  STATE.rerunMsg = null;
  renderSlots();
  jpost('/api/hotlist-jev/eod/rerun', { tradingDate: d.tradingDate,
    snapshotType: d.snapshotType || 'half_hour', datasetId: d.datasetId || 'dragonboard_live' })
    .then(r => {
      STATE.rerunBusy = null;
      STATE.rerunMsg = { key: key, ok: !!(r && r.ok), text: (r && r.ok)
        ? `重跑成功：EOD 温度 ${(r.eod && r.eod.scores && r.eod.scores.day_temperature) ?? '-'}`
        : `重跑未成功（${rerunErrHead(r)}）：${rerunErrBody(r)}` };
      return loadAll();
    })
    .catch(err => {
      STATE.rerunBusy = null;
      STATE.rerunMsg = { key: key, ok: false,
        text: '重跑请求失败：' + (err && err.message ? err.message : err) };
      renderSlots();
    });
}

// 真实 jev 调用（≈2K tokens/股）POST /limitup-labels/rerun 单股
const rerunErrHead = r => {
  if (!r) return 'unknown';
  const v = r.errorCode || r.reason || r.detail || r.status || 'unknown';
  return (v && typeof v === 'object') ? JSON.stringify(v) : String(v);
};
const rerunErrBody = r => {
  if (!r) return '';
  const v = r.errorDetail || r.error || '';
  return (v && typeof v === 'object') ? JSON.stringify(v) : String(v);
};

function labRerun(key){
  if (STATE.rerunBusy) return;
  const e = (STATE.labelEntries || []).find(x => x.key === key);
  const d = e && e.doc;
  if (!d) return;
  const rerunDate = d.tradingDate || String(d._id || '').split(':')[0] || '';
  if (!rerunDate) { STATE.rerunMsg = { key: key, ok: false, text: '重跑未发起：行文档缺归属交易日（tradingDate/_id 均不可得）' }; renderLabels(); return; }
  const ok = window.confirm(`重跑 ${rerunDate} ${d.name || d.code || ''} 驱动打标？\n\n将真实调用 jev 模型（约 2K tokens）重新判定该股并覆盖存档（沿用${d.labelSlot === 'midday' ? '午盘' : '收盘'}槽位）。`);
  if (!ok) return;
  STATE.rerunBusy = key;
  STATE.rerunMsg = null;
  renderLabels();
  jpost('/api/hotlist-jev/limitup-labels/rerun', { date: rerunDate,
    code: String(d.code || '').slice(-6), datasetId: d.datasetId || undefined })
    .then(r => {
      STATE.rerunBusy = null;
      STATE.rerunMsg = { key: key, ok: !!(r && r.ok), text: (r && r.ok)
        ? `重跑成功：${(r.doc && (r.doc.name || r.doc.code)) || d.code} · 驱动 ${DRIVER_CN[((r.doc || {}).label)] || ((r.doc || {}).label) || '-'} · 新鲜度 ${FRESH_CN[((r.doc || {}).freshness)] || ((r.doc || {}).freshness) || '-'} · 深度 ${CAT_DEPTH_CN[((r.doc || {}).catalystDepth)] || ((r.doc || {}).catalystDepth) || '-'} · ${(r.doc && r.doc.labelSlot) || '-'} 槽`
        : `重跑未成功（${rerunErrHead(r)}）：${rerunErrBody(r)}` };
      return loadAll();
    })
    .catch(err => {
      STATE.rerunBusy = null;
      STATE.rerunMsg = { key: key, ok: false,
        text: '重跑请求失败：' + (err && err.message ? err.message : err) };
      renderLabels();
    });
}

// 行源=区间内全部龙头-日（/theme-leaders?start&end），与 rangedSeries 联动
const TL_CHOICE_CN = { high_ge65: '高', mid_45_65: '中', low_25_45: '低',
                       verylow_lt25: '极低', insufficient: '证据不足' };
const TL_CHOICE_RANGE = { high_ge65: '≥65%', mid_45_65: '45-65%', low_25_45: '25-45%',
                          verylow_lt25: '<25%' };
const TL_GATE_CN = { board_unmapped: '板块未归属', industry_tree_unmapped: '产业库未收录',
                     corpus_not_collected: '当日数据未采集', no_content_no_event: '无公告正文且无事件',
                     not_a_theme_bucket: '非题材板块' };
const TL_STAGE_CN = { new_today: '今日新增', ongoing: '持续发酵', stale: '陈旧', none: '无催化',
                      insufficient: '证据不足' };
const TL_DEPTH_CN = { igniting: '启动期', fermenting: '发酵期', climax: '高潮期', ebbing: '退潮期',
                      insufficient: '证据不足' };
// 主升=红/弱转强=绿/转弱=琥珀/终结=灰
const TL_CYCLE_CN = { mainrise: '主升', weakening: '转弱', wzs: '弱转强', terminal: '终结' };
const TL_CYCLE_BADGE = { mainrise: 'b-red', weakening: 'b-amber', wzs: 'b-green', terminal: 'b-gray' };
const TL_CYCLE_TIP = { mainrise: '节点回暖／龙一续板晋级／10日涨幅创新高',
                       weakening: '空间龙一断板（开启 3 日观察窗）或节点转弱',
                       wzs: '弱转强事件命中（新龙再崛起，收盘封板确认）',
                       terminal: '观察窗内无反包且当日冰点，周期终结' };
const TL_CONT_CN = { strong_extend: '强延续', weak_extend: '弱延续', ending: '临近结束',
                     insufficient: '证据不足' };
const TL_HEAD_CN = { space_2plus: '≥2板', space_1: '1板', peak: '已尽',
                     insufficient: '证据不足' };
// 红=热强/琥珀=中/蓝=冷却/灰=不可判
const TL_DEPTH_BADGE = { igniting: 'b-blue', fermenting: 'b-amber', climax: 'b-red',
                         ebbing: 'b-gray', insufficient: 'b-gray' };
const TL_CONT_BADGE = { strong_extend: 'b-red', weak_extend: 'b-amber', ending: 'b-blue',
                        insufficient: 'b-gray' };
const TL_HEAD_BADGE = { space_2plus: 'b-red', space_1: 'b-amber', peak: 'b-gray',
                        insufficient: 'b-gray' };
// 红=硬稳/琥珀=中/蓝=软可替代/灰=不可判
const TL_HARD_CN = { hard_fact: '硬催化', sector_story: '板块叙事', soft_meme: '软催化',
                     insufficient: '证据不足' };
const TL_HARD_BADGE = { hard_fact: 'b-red', sector_story: 'b-amber', soft_meme: 'b-blue',
                        insufficient: 'b-gray' };
const TL_SEAT_CN = { core_seat: '稳固', contested_seat: '被挑战', relay_seat: '接力位',
                     insufficient: '证据不足' };
const TL_SEAT_BADGE = { core_seat: 'b-red', contested_seat: 'b-amber', relay_seat: 'b-blue',
                        insufficient: 'b-gray' };
const TL_SJ_STATE_CN = { injected: '已注入', sector_degraded: '板块档降级',
                         sector_insufficient: '板块判答不足', sector_missing: '板块档缺席' };
const TL_ORIGIN_CN = { live: '前瞻', backfill: '回填' };

function tlRows(){
  const all = (STATE.tlData && STATE.tlData.rows) || [];
  return all.filter(r => !r.labelMissing);
}
function tlKey(r){ return (r.tradingDate || '') + ':' + (r.code || ''); }
// 续板概率=四档中值加权期望（与后端 CONTINUE_BUCKET_MIDPOINTS 同口径）
const TL_MIDPOINTS = { high_ge65: 0.75, mid_45_65: 0.55, low_25_45: 0.35, verylow_lt25: 0.125 };
function tlProb(row){
  const p = row.probabilities || {};
  const parts = Object.entries(TL_MIDPOINTS).map(kv => [Number(p[kv[0]] || 0), kv[1]]);
  const total = parts.reduce((a, kv) => a + kv[0], 0);
  if (total <= 0.0001) return { text: '-' };
  const est = parts.reduce((a, kv) => a + kv[0] * kv[1], 0) / total;
  return { text: Math.round(est * 100) + '%' };
}
// 被证据门强制覆盖的题 confidence=1.0，tooltip 显「门」
function tlConfTip(r, key){
  if (r.gate && r.gate.applied && (r.gate.forcedKeys || []).includes(key))
    return '证据不足：该题由规则直接判定（非模型置信）';
  const a = { leader_nextday_continue: r.choiceConfidence,
              theme_speculation_depth: r.themeSpeculationDepthConfidence,
              theme_continuation: r.themeContinuationConfidence,
              leader_headroom: r.leaderHeadroomConfidence,
              leader_catalyst_hardness: r.leaderCatalystHardnessConfidence,
              leader_seat_durability: r.leaderSeatDurabilityConfidence }[key];
  if (a == null || typeof a !== 'number' || !isFinite(a)) return '';
  const p = Math.round(a * 100);
  return '模型置信度 P' + p + (a < 0.35 ? '（两可，勿当结论）' : a < 0.6 ? '（存疑）' : '');
}
function tlOutcomeKey(row){
  if (row.outcomeSealedNextDay === null || row.outcomeSealedNextDay === undefined) return 'pending';
  return row.outcomeSealedNextDay ? 'sealed' : 'broken';
}
function tlMatches(row, f){
  if (f.board && (row.board || '未分板块') !== f.board) return false;
  if (f.head && (row.leaderHeadroom || '') !== f.head) return false;
  if (f.choice && (row.choice || '') !== f.choice) return false;
  if (f.stage && (row.themeSpeculationDepth || '') !== f.stage) return false;
  if (f.outcome && tlOutcomeKey(row) !== f.outcome) return false;
  if (f.cycle && (row.cycleState || '') !== f.cycle) return false;
  if (f.cont && (row.themeContinuation || '') !== f.cont) return false;
  if (f.q){
    const q = f.q.toLowerCase();
    const hay = String(row.code || '') + String(row.name || '') + String(row.board || '');
    if (!hay.toLowerCase().includes(q)) return false;
  }
  return true;
}
function tlFiltered(){ return tlRows().filter(r => tlMatches(r, STATE.tlUi)); }
function tlSorted(list){
  const st = STATE.tlSort;
  const kv = { date: r => r.tradingDate || '', code: r => r.code || '', name: r => r.name || '',
    board: r => r.board || '', streak: r => r.streak == null ? -1 : r.streak,
    time: r => r.time || '', boardN: r => r.boardN == null ? -1 : r.boardN };
  if (!kv[st.key]) return list;
  return list.slice().sort((a, b) => { const va = kv[st.key](a), vb = kv[st.key](b);
    return (va < vb ? -1 : va > vb ? 1 : 0) * st.dir; });
}
function tlSet(key, value){
  STATE.tlUi[key] = value;
  if (key !== 'page') STATE.tlUi.page = 1;
  tlRefresh();
}
function tlBoard(name){ STATE.tlUi.board = (STATE.tlUi.board === name ? '' : name);
  STATE.tlUi.page = 1; tlRefresh(); }
function tlPage(v){ STATE.tlUi.page = v; tlRefresh(); }
function tlSortBy(key){
  const st = STATE.tlSort;
  if (st.key === key) st.dir = -st.dir; else { st.key = key; st.dir = key === 'date' ? -1 : 1; }
  STATE.tlUi.page = 1;
  tlRefresh();
}
function tlClear(){
  STATE.tlUi = { q: '', board: '', choice: '', stage: '',
                 outcome: '', cycle: '', cont: '', head: '', openKey: null, page: 1,
                 mode: STATE.tlUi.mode, q1: '', q2: '' };
  tlRefresh();
}
// 文本搜索只重渲染表体（不丢焦点）
function tlQ(v){ STATE.tlUi.q = v; STATE.tlUi.page = 1; tlRenderRows(); }

// seq 守卫防过期响应覆盖
let _tlSeq = 0;
function tlRangeKey(){
  const rg = STATE.relayRange || { start: null, end: null };
  return (rg.start || '') + '~' + (rg.end || '');
}
async function tlFetch(){
  if (!STATE.series || !STATE.series.length) return;
  const seq = ++_tlSeq;
  if (!STATE.relayRange) rangedSeries();
  const rg = STATE.relayRange || { start: null, end: null };
  const qs = [];
  if (rg.start) qs.push('start=' + encodeURIComponent(rg.start));
  if (rg.end) qs.push('end=' + encodeURIComponent(rg.end));
  // 旧数据保持可见；区间真正变化才显加载态
  const key = tlRangeKey();
  const bg = STATE.tlData && STATE.tlData.rangeKey === key && (STATE.tlData.rows || []).length > 0;
  STATE.tlData = { loading: !bg, error: null, rangeKey: key,
                   doc: bg ? STATE.tlData.doc : null, rows: STATE.tlData.rows || [] };
  tlRefresh();
  try {
    const doc = await jget('/api/hotlist-jev/theme-leaders' + (qs.length ? '?' + qs.join('&') : ''));
    if (seq !== _tlSeq) return;
    STATE.tlData = { loading: false, rangeKey: key,
                     error: (doc && doc.ok === false) ? (doc.reason || '读库降级') : null,
                     doc: doc, rows: (doc && doc.leaders) || [] };
  } catch (e) {
    if (seq !== _tlSeq) return;
    if (bg){
      STATE.tlData = { loading: false, rangeKey: key, error: 'theme_leaders_read_failed: '
        + (e && e.message ? e.message : e), doc: STATE.tlData.doc, rows: STATE.tlData.rows };
    } else {
      STATE.tlData = { loading: false, rangeKey: key, error: 'theme_leaders_read_failed: '
        + (e && e.message ? e.message : e), doc: null, rows: [] };
    }
  }
  tlRefresh();
}

function renderThemes(){ tlRefresh(); }

// 弱转强=昨日∈{转弱,退潮}
