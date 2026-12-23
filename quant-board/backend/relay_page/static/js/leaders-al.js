const AL_CHOICE_CN = {
  high_ge65: '高',
  mid_45_65: '中',
  low_25_45: '低',
  verylow_lt25: '极低',
  vhigh_ge65: '极高',
  high_35_65: '高',
  mid_15_35: '中',
  low_8_15: '低',
  vlow_lt8: '极低',
  low_lt15: '低',
  insufficient: '证据不足',
}
const AL_CHOICE_RANGE = {
  high_ge65: '≥65%',
  mid_45_65: '45-65%',
  low_25_45: '25-45%',
  verylow_lt25: '<25%',
  vhigh_ge65: '≥65%',
  high_35_65: '35-65%',
  mid_15_35: '15-35%',
  low_8_15: '8-15%',
  vlow_lt8: '<8%',
  low_lt15: '<15%',
}
// 旧档筛选项退役（旧四档键不再入选；行内徽章/概率加权仍消费 CN/RANGE/MIDPOINTS）
const AL_CHOICE_DD_KEYS = ['vhigh_ge65', 'high_35_65', 'low_lt15', 'insufficient']
const AL_HARD_CN = {
  hard_fact: '硬催化',
  sector_story: '板块叙事',
  soft_meme: '软催化',
  insufficient: '证据不足',
}
const AL_HARD_BADGE = {
  hard_fact: 'b-red',
  sector_story: 'b-amber',
  soft_meme: 'b-blue',
  insufficient: 'b-gray',
}
// 过程形态（09:25 前可观测的集合竞价形态；两轴规则=撮合位高低×首帧是否回落）
const AL_SHAPE_CN = {
  steady_strong: '稳强',
  high_fade: '高位回落',
  low_flat: '低位平稳',
  low_fade: '低位回落',
  spike_fade: '冲高回落',
  weak_open: '弱开',
  oneword_seal: '一字封板',
  insufficient: '证据不足',
}
const AL_SHAPE_BADGE = {
  steady_strong: 'b-red',
  high_fade: 'b-amber',
  low_flat: 'b-blue',
  low_fade: 'b-gray',
  spike_fade: 'b-amber',
  weak_open: 'b-blue',
  oneword_seal: 'b-purple',
  insufficient: 'b-gray',
}
// 续板基础（昨日已成立事实对今日续板的支撑强弱）
const AL_CARRY_CN = {
  carry_strong: '强',
  carry_normal: '中性',
  carry_weak: '弱',
  insufficient: '证据不足',
}
const AL_CARRY_BADGE = {
  carry_strong: 'b-red',
  carry_normal: 'b-amber',
  carry_weak: 'b-blue',
  insufficient: 'b-gray',
}
// 档位代表概率（与后端结构锚档刻度表同源，按题集代际取表）：现行代三档；
// 上一代五档；更早代际四档（历史档概率加权仍按其所属代际的中点换算）
const AL_CURRENT_QS = 'vA11'
const AL_QS_VA10 = 'vA10'
const AL_MIDPOINTS = { vhigh_ge65: 0.824, high_35_65: 0.5, low_lt15: 0.072 }
const AL_MIDPOINTS_VA10 = { vhigh_ge65: 0.789, high_35_65: 0.375, mid_15_35: 0.28, low_8_15: 0.095, vlow_lt8: 0.049 }
const AL_MIDPOINTS_LEGACY4 = { high_ge65: 0.75, mid_45_65: 0.55, low_25_45: 0.35, verylow_lt25: 0.125 }
function alMidpointsOf(row) {
  return row.questionSetVersion === AL_QS_VA10
    ? { ...AL_MIDPOINTS_VA10, ...AL_MIDPOINTS_LEGACY4 }
    : { ...AL_MIDPOINTS, ...AL_MIDPOINTS_LEGACY4 }
}
// 选股源徽章（多源选股：selectionSources 首位=主来源；历史档源殿后）
// 展示文案精简（播/机）；读口注册表徽章保持原文案（语料不变）
const AL_SOURCE_CN = {
  manual_pick: '手动',
  auction_push: '播',
  preopen_opportunity: '机',
  tomorrow_topic: '明',
  zt_first_board: '首',
  zt_body_board: '连',
  auction_trial_strength: '试盘强度',
  jiuyan_dragon_t1: '龙序',
}
const AL_SOURCE_BADGE = {
  manual_pick: 'b-purple',
  auction_push: 'b-blue',
  preopen_opportunity: 'b-amber',
  tomorrow_topic: 'b-teal',
  zt_first_board: 'b-orange',
  zt_body_board: 'b-red',
  auction_trial_strength: 'b-gray',
  jiuyan_dragon_t1: 'b-gray',
}
function alSourceKey(row) {
  const s = row.selectionSources || []
  return s[0] || ''
}
// 来源徽章 tooltip 逐源详情（sourcePayload 纯数据事实，旧档载荷缺 → 空串）：
// 机/明＝叙事机会/明天行同口径（栏目《标题》（时点）【题材锚】；原文要点，分段
// 缺席不出现）；播＝推送概念与推送涨幅；首/连＝昨日涨停分组/涨停时间/价格/
// 回封；手动＝勾选时间；msgId/eventId 等审计字段不进 tooltip
function alSourceTip(row, id) {
  const p = (row.sourcePayload || {})[id]
  if (!p || typeof p !== 'object') return ''
  if (id === 'preopen_opportunity' || id === 'tomorrow_topic') {
    const board = id === 'preopen_opportunity' ? row.opportunityBoard : row.topicBoard
    const title = String(p.title || '').trim()
    const hm = String(p.ctimeHHMM || '').trim()
    const b = String(board || '').trim()
    let head = id === 'preopen_opportunity' ? '盘前机会早知道：' : '明天炒什么：'
    if (title) head += '《' + title + '》'
    if (hm) head += '（' + hm + '）'
    if (b) head += '【' + b + '】'
    const segs = title || hm || b ? [head] : []
    const note = String(p.note || '').trim()
    if (note) segs.push('原文要点：' + note)
    return segs.join('；')
  }
  if (id === 'auction_push') {
    let seg = '09:15 竞价看龙头直播推送'
    const b = String(row.pushBoard || '').trim()
    if (b) seg += '【' + b + '】'
    if (typeof p.pct === 'number') seg += '；推送时涨幅 ' + p.pct.toFixed(2) + '%'
    return seg
  }
  if (id === 'zt_first_board' || id === 'zt_body_board') {
    const segs = [id === 'zt_first_board' ? '昨日涨停首板' : '昨日连板']
    const b = String(p.board || '').trim()
    const others = (Array.isArray(p.boards) ? p.boards : []).filter(
      (x) => String(x || '').trim() && String(x).trim() !== b,
    )
    if (b) segs.push('分组 ' + b + (others.length ? '（另属 ' + others.join('、') + '）' : ''))
    if (p.time) segs.push('涨停时间 ' + p.time)
    if (typeof p.price === 'number') segs.push('涨停价 ' + p.price)
    if (p.resealed) segs.push('曾炸板尾盘回封')
    return segs.join('；')
  }
  if (id === 'manual_pick') {
    return p.pickedAt ? '手动勾选（' + p.pickedAt + '）' : '手动勾选'
  }
  return ''
}
function alSourceBadges(row) {
  const s = row.selectionSources || []
  if (!s.length) return ''
  return s
    .map((id) => {
      const detail = alSourceTip(row, id)
      const tip =
        '选股源' +
        (id === (s[0] || '') ? '（主来源）' : '') +
        (detail ? '\n' + detail : '')
      return (
        '<span class="badge ' +
        (AL_SOURCE_BADGE[id] || 'b-gray') +
        '" title="' +
        esc(tip) +
        '">' +
        esc(AL_SOURCE_CN[id] || id) +
        '</span>'
      )
    })
    .join(' ')
}
function alRows() {
  const all = (STATE.alData && STATE.alData.rows) || []
  // 兜底：jev 不可用/网络故障未打标的选股行仍入表——冻结人群缺档行
  // （labelMissing，含试盘对比载荷）与手动名单待打标行（status=pending）；
  // 二者皆显示选股与竞价数据；无载荷缺档行（无 trialStrength 且非 pending）
  // 与门禁被剔股（不打标不进列表，计数披露于 nodeFilter.excludedRows）不进表
  return all.filter(
    (r) =>
      !r.labelMissing ||
      r.trialStrength ||
      r.status === 'pending',
  )
}
function alKey(r) {
  return (r.tradingDate || '') + ':' + (r.code || '')
}
// 峰值额格文本：原料缺位（null）显 '-'，不转 0；金额格式与竞价试盘页同一出口 kfmtAmt
function alMaxAmtTxt(v) {
  return v == null ? '-' : kfmtAmt(v)
}
function alProb(row) {
  const p = row.probabilities || {}
  const parts = Object.entries(alMidpointsOf(row)).map((kv) => [Number(p[kv[0]] || 0), kv[1]])
  const total = parts.reduce((a, kv) => a + kv[0], 0)
  if (total <= 0.0001) return { text: '-', val: null }
  const est = parts.reduce((a, kv) => a + kv[0] * kv[1], 0) / total
  return { text: Math.round(est * 100) + '%', val: est }
}
// 涨幅格式化：缺位/非有限→'-'
function alPctTxt(v) {
  const n = typeof v === 'number' ? v : parseFloat(v)
  if (v == null || !isFinite(n)) return '-'
  return (n > 0 ? '+' : '') + n.toFixed(2) + '%'
}
// 档位审计 ⚠（只披露不覆盖档位）：历史代=档位×形态方向；结构锚档代=禁令/偏移两档/移档证据不足
function alChoiceAudit(r) {
  const isAnchored = r.structAnchorLevel != null
  if (!isAnchored) {
    return r.sealShapeMismatch === true
      ? '<span class="badge b-amber" title="档位与形态方向不一致：档位判高而形态非稳强，或档位判低而形态稳强（只披露，不覆盖模型档位）">⚠</span>'
      : ''
  }
  const g = r.sealAnchorGap
  let tip = ''
  if (r.sealAnchorProhibition === true)
    tip =
      r.questionSetVersion === AL_QS_VA10
        ? '触犯禁令：锚档 L1/L2 不得判高/极高，锚档 L5 不得判极低/低'
        : '触犯禁令：锚档 L1–L3 不得判极高，锚档 L5 不得判低'
  else if (g != null && Math.abs(g) >= 2)
    tip = '相对锚档偏移两档及以上'
  else if ((g === 1 || g === -1) && r.sealMoveSupported === false)
    tip =
      '移档清单证据不足：上调须 2 条（涨停委买额≥1亿、板内排位前1/4），' +
      '下调须 2 条（涨停委买额<0.1亿、板内排位后1/4、昨日未封板）'
  return tip
    ? '<span class="badge b-amber" title="' + esc(tip) + '">⚠</span>'
    : ''
}
// 一字轴标（结构锚档四轴 + 开盘位）：无底色单字，悬停出全称与读数；改字只动本表
const AL_GLYPH = { limit: '板', thin: '薄', followNone: '孤', noBoard: '散', queue: '虚' }
function alGlyph(key, cls, tip) {
  return (
    '<span class="al-glyph ' + cls + '" title="' + esc(tip) + '">' + esc(AL_GLYPH[key]) + '</span>'
  )
}
// 开盘位轴标（开盘涨幅格）：涨停价开盘出「板」；未到为默认态不出字，
// 开盘位事实由行渲染并入开盘涨幅格 title；不可判不出
function alOpenLimitTag(r) {
  if (r.openAtLimit === true) return alGlyph('limit', 'al-glyph-blue', '开盘价＝当日涨停价')
  return ''
}
// 结构锚档四轴轴标（档位格，审计 ⚠ 之后；承接/同板块跟风/板块归属/封单，只披露判档载荷读数，不覆盖档位）
function alRiskBadges(r) {
  const tail =
    (r.absorbOnRead ? '（读口现算）' : '') +
    (r.questionSetVersion !== AL_CURRENT_QS ? '（该档为旧规则判档）' : '')
  const pct = (v, d) => (typeof v === 'number' && isFinite(v) ? v.toFixed(d) + '%' : '-')
  const mult = (v) => (typeof v === 'number' && isFinite(v) ? v.toFixed(2) : '不可判')
  const out = []
  if (r.absorbThin === true)
    out.push(
      alGlyph(
        'thin',
        'al-glyph-amber',
        '承接薄：成交消耗率 ' + pct(r.consumePct, 1) + '；剩余封单占实际流通 ' + pct(r.residualFloatPct, 2) + tail,
      ),
    )
  if (r.sectorFollowState === 'counted' && r.sectorFollowN === 0)
    out.push(alGlyph('followNone', 'al-glyph-amber', '无跟风：同板块撮合涨幅不低于限制一半 0 只' + tail))
  if (r.sectorFollowState === 'no_board')
    out.push(alGlyph('noBoard', 'al-glyph-muted', '无板块归属，同板块跟风不可判' + tail))
  if (r.breakRiskLevel === 'high')
    out.push(
      alGlyph('queue', 'al-glyph-red',
        '封单不稳：09:20 后队列重建 ' + mult(r.queueRebuildX) + ' 倍' + tail),
    )
  else if (r.breakRiskLevel === 'mid')
    out.push(alGlyph('queue', 'al-glyph-amber',
        '封单波动：09:20 后队列重建 ' + mult(r.queueRebuildX) + ' 倍' + tail))
  return out.join('')
}
function alConfTip(r, key) {
  if (r.gate && r.gate.applied && (r.gate.forcedKeys || []).includes(key))
    return '证据不足：该题由规则直接判定（非模型置信）'
  const a = {
    auction_leader_seal_today: r.choiceConfidence,
    leader_catalyst_hardness: r.leaderCatalystHardnessConfidence,
    auction_process_shape: r.auctionProcessShapeConfidence,
    leader_carry_base: r.leaderCarryBaseConfidence,
  }[key]
  if (a == null || typeof a !== 'number' || !isFinite(a)) return ''
  const p = Math.round(a * 100)
  return '模型置信度 P' + p + (a < 0.35 ? '（两可，勿当结论）' : a < 0.6 ? '（存疑）' : '')
}
function alOutcomeKey(row) {
  if (row.outcomeSealedToday === null || row.outcomeSealedToday === undefined) return 'pending'
  return row.outcomeSealedToday ? 'sealed' : 'broken'
}
function alPickOn(sel) {
  return Array.isArray(sel) && sel.length > 0
}
function alMatches(row, f) {
  // 复选下拉统一并集语义：不勾=全部；命中任一勾选值即保留
  if (alPickOn(f.board) && !f.board.includes(row.board || '未归属')) return false
  if (alPickOn(f.source) && !(row.selectionSources || []).some((s) => f.source.includes(s))) return false
  if (alPickOn(f.choice)) {
    const ck = row.choice || ''
    if (!f.choice.some((k) => (k === '--' ? !ck : k === ck))) return false
  }
  if (alPickOn(f.evid) && !f.evid.some((k) => alEvidKeys(row).includes(k))) return false
  if (alPickOn(f.shape) && !f.shape.includes(row.auctionProcessShape || '')) return false
  if (alPickOn(f.carry) && !f.carry.includes(row.leaderCarryBase || '')) return false
  if (alPickOn(f.hard) && !f.hard.includes(row.leaderCatalystHardness || '')) return false
  if (alPickOn(f.outcome) && !f.outcome.includes(alOutcomeKey(row))) return false
  if (alPickOn(f.openVs) && !f.openVs.includes(alOpenVsKey(row))) return false
  if (alPickOn(f.absorb) && !f.absorb.includes(alAbsorbKey(row))) return false
  if (alPickOn(f.follow) && !f.follow.includes(alFollowKey(row))) return false
  if (f.q) {
    const q = f.q.toLowerCase()
    // 名称/代码/拼音首字母走 kplStockHit 统一出口（首字母映射缺席退回名称/代码）；板块仅包含匹配
    if (!kplStockHit(row.name, row.code, q) && !String(row.board || '').toLowerCase().includes(q)) return false
  }
  return true
}
function alFiltered() {
  return alRows().filter((r) => alMatches(r, STATE.alUi))
}
function alSorted(list) {
  const st = STATE.alSort
  const kv = {
    date: (r) => r.tradingDate || '',
    code: (r) => r.code || '',
    name: (r) => r.name || '',
    board: (r) => r.board || '',
    pct: (r) =>
      r.pct0915 != null ? r.pct0915 : r.realtimePct != null ? r.realtimePct : -999,
    open: (r) => (r.pct0925 != null ? r.pct0925 : r.auctionPct == null ? -999 : r.auctionPct),
    max: (r) => atNum(r.maxAmount),
    lb: (r) => r.lbState || '',
    prob: (r) => alProb(r).val,
  }
  if (!kv[st.key]) return list
  const nullLast = st.key === 'prob' || st.key === 'max'
  return list.slice().sort((a, b) => {
    const va = kv[st.key](a),
      vb = kv[st.key](b)
    if (nullLast) {
      const ma = va == null,
        mb = vb == null
      if (ma && mb) return 0
      if (ma) return 1
      if (mb) return -1
    }
    return (va < vb ? -1 : va > vb ? 1 : 0) * st.dir
  })
}
function alBoard(name) {
  const sel = STATE.alUi.board
  const i = sel.indexOf(name)
  if (i >= 0) sel.splice(i, 1)
  else sel.push(name)
  STATE.alUi.page = 1
  alRefresh()
}
function alPage(v) {
  STATE.alUi.page = v
  alRefresh()
}
function alSortBy(key) {
  const st = STATE.alSort
  if (st.key === key) st.dir = -st.dir
  else {
    st.key = key
    st.dir = key === 'code' || key === 'name' || key === 'board' || key === 'lb' ? 1 : -1
  }
  STATE.alUi.page = 1
  alRefresh()
}
function alClear() {
  const u = { q: '', openKey: null, page: 1, mode: STATE.alUi.mode, q1: '', q2: '' }
  for (const key of Object.keys(AL_DD)) {
    u[key] = []
    u[key + 'DDOpen'] = false
  }
  STATE.alUi = u
  alRefresh()
}
function alQ(v) {
  STATE.alUi.q = v
  STATE.alUi.page = 1
  alRenderRows()
}
let _alSeq = 0
function alDateKey() {
  return selectedDate() || ''
}
async function alFetch() {
  if (!STATE.series || !STATE.series.length) return
  const seq = ++_alSeq
  // 行源按顶部日期单日取（与板块节点同模式；date=空走全量）
  const date = selectedDate()
  const qs = []
  if (date) qs.push('date=' + encodeURIComponent(date))
  const key = alDateKey()
  // 旧数据保持可见；日期真正变化才显加载态
  const bg = STATE.alData && STATE.alData.rangeKey === key && (STATE.alData.rows || []).length > 0
  STATE.alData = {
    loading: !bg,
    error: null,
    rangeKey: key,
    doc: bg ? STATE.alData.doc : null,
    rows: STATE.alData.rows || [],
  }
  alRefresh()
  try {
    const doc = await jget(
      '/api/hotlist-jev/auction-leaders' + (qs.length ? '?' + qs.join('&') : ''),
    )
    if (seq !== _alSeq) return
    STATE.alData = {
      loading: false,
      rangeKey: key,
      error: doc && doc.ok === false ? doc.reason || '数据暂不可用' : null,
      doc: doc,
      rows: (doc && doc.leaders) || [],
    }
  } catch (e) {
    if (seq !== _alSeq) return
    if (bg) {
      STATE.alData = {
        loading: false,
        rangeKey: key,
        error: 'auction_leaders_read_failed: ' + (e && e.message ? e.message : e),
        doc: STATE.alData.doc,
        rows: STATE.alData.rows,
      }
    } else {
      STATE.alData = {
        loading: false,
        rangeKey: key,
        error: 'auction_leaders_read_failed: ' + (e && e.message ? e.message : e),
        doc: null,
        rows: [],
      }
    }
  }
  alRefresh()
}
function alRefresh() {
  alRenderBanner()
  alRenderBoards()
  alRenderBar()
  alRenderRows()
}
function alRenderBanner() {
  leaderStatusNotice(
    '[竞价龙头] ',
    STATE.alData,
    '该日无竞价龙头投喂记录（09:26 槽位未跑 / 当日推送缺席 / 非交易日，或早于投产日 2026-11-13）',
    '_alSbKey',
  )
}
function alRenderBoards() {
  const el = $('alBoardRow')
  if (!el) return
  const f = STATE.alUi
  const pool = alRows().filter((r) => alMatches(r, Object.assign({}, f, { board: [] })))
  const dist = {}
  for (const r of pool) {
    const b = r.board || '未归属'
    dist[b] = (dist[b] || 0) + 1
  }
  const arr = Object.entries(dist).sort((a, b) => b[1] - a[1])
  const top = arr.slice(0, 10),
    rest = arr.length - top.length
  el.innerHTML =
    '<span class="k">板块分布</span>' +
    top
      .map(
        (kv) =>
          '<span class="chip' +
          ((f.board || []).includes(kv[0]) ? ' on' : '') +
          '" title="点击筛选该板块" onclick="alBoard(' +
          JSON.stringify(kv[0]).replace(/"/g, '&quot;') +
          ')">' +
          esc(kv[0]) +
          ' ' +
          kv[1] +
          '</span>',
      )
      .join('') +
    (rest > 0 ? '<span class="chip plain">其他 ' + rest + ' 类</span>' : '')
}
function alChoiceCnt() {
  const cnt = {}
  for (const r of alRows()) {
    const k = r.choice || '--'
    cnt[k] = (cnt[k] || 0) + 1
  }
  return cnt
}
// 事件筛选键集（与事件列 evidenceCellHtml 展示分支同源：三证据在场性 +
// 已归属无证据 / 未归属带缺料原因；监管徽章为异步档不纳入筛选）
const AL_EVID_CN = { evt: '有事件', news: '有新闻', tag: '有题材', none: '无证据', missing: '证据缺料' }
function alEvidKeys(r) {
  const keys = []
  if ((r.evidenceEventTitles || []).length) keys.push('evt')
  if ((r.evidenceNewsTitles || []).length) keys.push('news')
  if ((r.evidenceKwordTags || []).length) keys.push('tag')
  if (!keys.length) {
    keys.push(r.evidenceIndustry || r.evidenceBoardResolved || !r.evidenceMissingReason ? 'none' : 'missing')
  }
  return keys
}
function alEvidCnt() {
  const cnt = {}
  for (const r of alRows()) for (const k of alEvidKeys(r)) cnt[k] = (cnt[k] || 0) + 1
  return cnt
}
// 复选下拉表驱动（不勾=全部并集；候选带计数；渲染签名跳过防轮询重建打断弹层）
const alMapOpts = (m) => Object.entries(m).map(([k, cn]) => ({ k, label: cn }))
function alValCnt(key) {
  return () => {
    const cnt = {}
    for (const r of alRows()) {
      const v = r[key]
      if (v != null && v !== '') cnt[v] = (cnt[v] || 0) + 1
    }
    return cnt
  }
}
function alBoardCnt() {
  const cnt = {}
  for (const r of alRows()) {
    const b = r.board || '未归属'
    cnt[b] = (cnt[b] || 0) + 1
  }
  return cnt
}
function alSourceCnt() {
  const cnt = {}
  for (const r of alRows()) for (const s of r.selectionSources || []) cnt[s] = (cnt[s] || 0) + 1
  return cnt
}
function alOutcomeCnt() {
  const cnt = {}
  for (const r of alRows()) {
    const k = alOutcomeKey(r)
    cnt[k] = (cnt[k] || 0) + 1
  }
  return cnt
}
// 开盘涨幅×竞价涨幅相对关系三态（与两列显示同源：竞价=pct0915→realtimePct、
// 开盘=pct0925→auctionPct 回退）；相等=两位小数显示口径同值；任一侧缺值不归任何档
const AL_OPEN_VS_CN = { lt: '<竞价涨幅', eq: '=竞价涨幅', gt: '>竞价涨幅' }
function alOpenVsKey(r) {
  const o = r.pct0925 != null ? r.pct0925 : r.auctionPct
  const a = r.pct0915 != null ? r.pct0915 : r.realtimePct
  if (o == null || a == null) return ''
  return o.toFixed(2) === a.toFixed(2) ? 'eq' : o > a ? 'gt' : 'lt'
}
function alOpenVsCnt() {
  const cnt = {}
  for (const r of alRows()) {
    const k = alOpenVsKey(r)
    if (k) cnt[k] = (cnt[k] || 0) + 1
  }
  return cnt
}
// 承接/同板块跟风筛选键（读判档载荷读数：承接薄=成交消耗率≥50% 或剩余封单占实际流通<0.3%；
// 跟风=同板块撮合涨幅不低于限制一半的家数；不可判归「无数据」）
const AL_ABSORB_CN = { thin: '薄 承接薄', thick: '承接厚', na: '无数据' }
function alAbsorbKey(r) {
  return r.absorbThin === true ? 'thin' : r.absorbThin === false ? 'thick' : 'na'
}
function alAbsorbCnt() {
  const cnt = {}
  for (const r of alRows()) {
    const k = alAbsorbKey(r)
    cnt[k] = (cnt[k] || 0) + 1
  }
  return cnt
}
const AL_FOLLOW_CN = { none: '孤 无跟风（0 只）', some: '有跟风（≥1 只）', noboard: '散 无板块归属', na: '无数据' }
function alFollowKey(r) {
  if (r.sectorFollowState === 'counted') return r.sectorFollowN === 0 ? 'none' : 'some'
  return r.sectorFollowState === 'no_board' ? 'noboard' : 'na'
}
function alFollowCnt() {
  const cnt = {}
  for (const r of alRows()) {
    const k = alFollowKey(r)
    cnt[k] = (cnt[k] || 0) + 1
  }
  return cnt
}
const AL_DD = {
  board: {
    box: 'alBoardDD',
    label: '板块',
    cnt: alBoardCnt,
    opts: () =>
      Array.from(new Set(alRows().map((r) => r.board || '未归属')))
        .sort((a, b) => a.localeCompare(b))
        .map((v) => ({ k: v, label: v })),
  },
  source: {
    box: 'alSourceDD',
    label: '来源',
    cnt: alSourceCnt,
    opts: () =>
      Array.from(new Set(alRows().flatMap((r) => r.selectionSources || []).filter(Boolean)))
        .sort()
        .map((v) => ({ k: v, label: AL_SOURCE_CN[v] || v })),
  },
  choice: {
    box: 'alChoiceDD',
    label: '档位',
    cnt: alChoiceCnt,
    opts: () =>
      AL_CHOICE_DD_KEYS.concat(['--']).map((k) => ({
        k,
        label: k === '--' ? '--（无档位）' : AL_CHOICE_CN[k] + ' ' + (AL_CHOICE_RANGE[k] || ''),
      })),
  },
  evid: {
    box: 'alEvidDD',
    label: '事件',
    cnt: alEvidCnt,
    opts: () => alMapOpts(AL_EVID_CN),
  },
  shape: {
    box: 'alShapeDD',
    label: '形态',
    cnt: alValCnt('auctionProcessShape'),
    opts: () => alMapOpts(AL_SHAPE_CN),
  },
  carry: {
    box: 'alCarryDD',
    label: '续板基础',
    cnt: alValCnt('leaderCarryBase'),
    opts: () => alMapOpts(AL_CARRY_CN),
  },
  hard: {
    box: 'alHardDD',
    label: '催化',
    cnt: alValCnt('leaderCatalystHardness'),
    opts: () => alMapOpts(AL_HARD_CN),
  },
  outcome: {
    box: 'alOutcomeDD',
    label: '结局',
    cnt: alOutcomeCnt,
    opts: () => alMapOpts({ sealed: '当日封板', broken: '未封', pending: '待结算' }),
  },
  openVs: {
    box: 'alOpenVsDD',
    label: '开盘涨幅',
    cnt: alOpenVsCnt,
    opts: () => alMapOpts(AL_OPEN_VS_CN),
  },
  absorb: {
    box: 'alAbsorbDD',
    label: '承接',
    cnt: alAbsorbCnt,
    opts: () => alMapOpts(AL_ABSORB_CN),
  },
  follow: {
    box: 'alFollowDD',
    label: '跟风',
    cnt: alFollowCnt,
    opts: () => alMapOpts(AL_FOLLOW_CN),
  },
}
function alDDHtml(key) {
  const cfg = AL_DD[key]
  const sel = STATE.alUi[key]
  const cnt = cfg.cnt()
  const items = cfg
    .opts()
    .map((o) => (
      '<label class="at-dd-item"><input type="checkbox" ' +
      (sel.includes(o.k) ? 'checked' : '') +
      ' onchange="alDDPick(\'' +
      key +
      '\',\'' +
      o.k +
      '\', this.checked)">' +
      esc(o.label) +
      '<span class="at-dd-cnt kpl-uni">' +
      (cnt[o.k] || 0) +
      '</span></label>'
    ))
    .join('')
  const open = STATE.alUi[key + 'DDOpen']
  const btn =
    '<button type="button" class="at-dd-btn' +
    (sel.length ? ' on' : '') +
    '" onclick="alDDToggle(\'' +
    key +
    '\',event)">' +
    cfg.label +
    (sel.length ? ' · 已选 ' + sel.length : ' · 全部') +
    ' ▾</button>'
  return btn + '<div class="at-dd-menu' + (open ? ' open' : '') + '">' + items + '</div>'
}
function alDDMount(key) {
  const el = $(AL_DD[key].box)
  if (!el) return
  const html = alDDHtml(key)
  if (el.dataset.h !== html) {
    el.dataset.h = html
    el.innerHTML = html
  }
}
function alDDToggle(key, e) {
  if (e) e.stopPropagation()
  STATE.alUi[key + 'DDOpen'] = !STATE.alUi[key + 'DDOpen']
  alDDMount(key)
}
function alDDPick(key, k, on) {
  const s = new Set(STATE.alUi[key])
  if (on) s.add(k)
  else s.delete(k)
  STATE.alUi[key] = [...s]
  STATE.alUi.page = 1
  alDDMount(key) // 只重绘下拉（按钮态/计数），不整 bar 重建打断弹层
  alRenderBoards() // 板块分布计数随过滤联动
  alRenderRows()
}
if (!window.alDDOutsideBound) {
  window.alDDOutsideBound = true
  document.addEventListener('click', (e) => {
    const boxes = Object.values(AL_DD).map((c) => '#' + c.box).join(',')
    if (e.target.closest && e.target.closest(boxes)) return
    for (const key of Object.keys(AL_DD)) {
      if (STATE.alUi[key + 'DDOpen']) {
        STATE.alUi[key + 'DDOpen'] = false
        alDDMount(key)
      }
    }
  })
}
function alRenderBar() {
  const bar = $('alFilterBar')
  if (!bar) return
  const ae = document.activeElement
  if (ae && bar.contains(ae) && (ae.tagName === 'INPUT' || ae.tagName === 'SELECT')) return
  for (const key of Object.keys(AL_DD)) if (STATE.alUi[key + 'DDOpen']) return // 任一弹层打开态不整 bar 重建（防轮询吞弹层）
  const rows = alRows()
  if (!rows.length) {
    bar.innerHTML = ''
    return
  }
  bar.innerHTML =
    '<input class="lf-q" placeholder="搜代码 / 名称（拼音首字母） / 板块…" value="' +
    esc(STATE.alUi.q) +
    '" oninput="alQ(this.value)">' +
    Object.keys(AL_DD)
      .map((key) => '<span class="at-dd" id="' + AL_DD[key].box + '"></span>')
      .join('') +
    '<button onclick="alClear()">清除筛选</button>'
  for (const key of Object.keys(AL_DD)) alDDMount(key)
}

function alRenderRows() {
  const el = $('alTable')
  if (!el) return
  const d = STATE.alData || {}
  const f = STATE.alUi
  if (d.loading && !(d.rows || []).length) {
    el.innerHTML = '<tr><td class="empty">竞价龙头投喂加载中…</td></tr>'
    const ph0 = $('alPagerHost')
    if (ph0) ph0.innerHTML = ''
    return
  }
  if (d.error && !(d.rows || []).length) {
    el.innerHTML = '<tr><td class="empty">数据加载失败（并非区间内没有记录）</td></tr>'
    const ph1 = $('alPagerHost')
    if (ph1) ph1.innerHTML = ''
    return
  }
  const doc = d.doc || {}
  if (doc.no_data) {
    el.innerHTML =
      '<tr><td class="empty">' +
      esc(selectedDate() || '所选日期') +
      ' 无竞价龙头判定记录（当日 09:26 任务未运行 / 推送缺席 / 非交易日，或早于功能上线）</td></tr>'
    const ph2 = $('alPagerHost')
    if (ph2) ph2.innerHTML = ''
    return
  }
  const rows = alSorted(alFiltered())
  const pg = relayPageSlice(rows, f.page)
  f.page = pg.page
  const th = (label, key) =>
    '<th class="sortable" onclick="alSortBy(\'' +
    key +
    '\')">' +
    esc(label) +
    sortMark(STATE.alSort, key) +
    '</th>'
  el.innerHTML =
    '<tr>' +
    th('日期', 'date') +
    th('代码', 'code') +
    th('名称', 'name') +
    th('板块', 'board') +
    th('连板', 'lb') +
    th('竞价涨幅', 'pct') +
    th('开盘涨幅', 'open') +
    th('峰值额', 'max') +
    th('封板概率', 'prob') +
    '<th title="选股源命中（主来源在前；播＝09:15 竞价看龙头直播推送；手动＝已勾选；机＝盘前机会早知道文章；明＝KPL 热点话题「明天炒什么」；首＝昨日涨停首板；连＝昨日连板）">来源</th>' +
    '<th>档位</th><th>形态</th><th>续板基础</th><th>催化</th>' +
    '<th title="事件/新闻/题材证据与监管风险徽章（昨收盘数据；悬停看明细）">事件</th><th>结局</th></tr>' +
    (pg.rows.length
      ? pg.rows.map((r) => alRowHtml(r, f)).join('')
      : '<tr><td class="empty" colspan="16">无匹配竞价龙头（调整区间或筛选条件）</td></tr>')
  const ph = $('alPagerHost')
  if (ph) ph.innerHTML = alPager(pg.page, pg.total)
  regEnsureDates(
    pg.rows.map((r) => (r.corpusState || {}).prevDate),
    alRenderRows,
  )
}
function alPager(page, total) {
  const nav =
    total > 1
      ? '<button onclick="alPage(' +
        (page - 1) +
        ')"' +
        (page <= 1 ? ' disabled' : '') +
        '>‹ 上一页</button>' +
        '<select class="pgjump" title="跳页" onchange="alPage(parseInt(this.value,10))">' +
        Array.from(
          { length: total },
          (_, i) =>
            '<option value="' +
            (i + 1) +
            '"' +
            (page === i + 1 ? ' selected' : '') +
            '>第 ' +
            (i + 1) +
            ' / ' +
            total +
            ' 页</option>',
        ).join('') +
        '</select>' +
        '<button onclick="alPage(' +
        (page + 1) +
        ')"' +
        (page >= total ? ' disabled' : '') +
        '>下一页 ›</button>'
      : ''
  return (
    '<span class="pager" id="alPagerEl">' +
    nav +
    '<span class="cnt">共 ' +
    total +
    ' 页</span></span>'
  )
}
function alRowHtml(r, f) {
  const p = alProb(r)
  const open = f.openKey === alKey(r)
  const outKey = alOutcomeKey(r)
  const outcome =
    outKey === 'pending'
      ? badge('待结算', 'b-gray')
      : outKey === 'sealed'
        ? badge('当日封板', 'b-green')
        : badge('未封', 'b-red')
  const choiceTip = [
    AL_CHOICE_RANGE[r.choice] ? '当日封板概率区间 ' + AL_CHOICE_RANGE[r.choice] : '',
    alConfTip(r, 'auction_leader_seal_today'),
  ]
    .filter(Boolean)
    .join('；')
  const choice = badge(
    AL_CHOICE_CN[r.choice] || r.choice || '-',
    r.choice === 'vhigh_ge65' || r.choice === 'high_ge65'
      ? 'b-red'
      : r.choice === 'high_35_65' || r.choice === 'mid_45_65'
        ? 'b-amber'
        : r.choice === 'insufficient'
          ? 'b-gray'
          : 'b-blue',
    choiceTip,
  )
  const hardCell = badge(
    AL_HARD_CN[r.leaderCatalystHardness] || r.leaderCatalystHardness || '-',
    AL_HARD_BADGE[r.leaderCatalystHardness] || 'b-gray',
    alConfTip(r, 'leader_catalyst_hardness'),
  )
  const shapeCell = badge(
    AL_SHAPE_CN[r.auctionProcessShape] || r.auctionProcessShape || '-',
    AL_SHAPE_BADGE[r.auctionProcessShape] || 'b-gray',
    alConfTip(r, 'auction_process_shape'),
  )
  // 形态审计 ⚠：模型形态判答与程序两轴规则形态不同（只披露）
  const ruleCn =
    r.structFacts && r.structFacts.shapeRule
      ? AL_SHAPE_CN[r.structFacts.shapeRule] || r.structFacts.shapeRule
      : null
  const shapeWarn =
    r.shapeRuleMismatch === true
      ? '<span class="badge b-amber" title="程序规则形态：' +
        esc(ruleCn || '不可判') +
        '（撮合位×首帧→撮合是否回落≥3个百分点）">⚠</span>'
      : ''
  const carryCell = badge(
    AL_CARRY_CN[r.leaderCarryBase] || r.leaderCarryBase || '-',
    AL_CARRY_BADGE[r.leaderCarryBase] || 'b-gray',
    alConfTip(r, 'leader_carry_base'),
  )
  // 涨幅两列与竞价试盘页同字段同值：竞价涨幅=pct0915（09:15 序列首帧）、
  // 开盘涨幅=pct0925（09:25 撮合终值）；无试盘行的旧档回落落库值
  // （realtimePct=旧档 09:15 竞价推送值、auctionPct=09:25 竞价通道值，语义同列）；
  // 显示文本与色类取同一值：涨红跌绿（kcls，与试盘页同两列同色）
  const pctV = r.pct0915 != null ? r.pct0915 : r.realtimePct
  const pctTxt = alPctTxt(pctV)
  const openSrcNote =
    r.open0925Src === 'tencent_open'
      ? '；来源：腾讯开盘价补充'
      : r.open0925Src === 'tencent_live'
        ? '；来源：腾讯实时快照'
        : r.open0925Src === 'series_last'
          ? '；来源：序列末帧观测'
          : ''
  const openV = r.pct0925 != null ? r.pct0925 : r.auctionPct
  const openTxt = alPctTxt(openV)
  // 开盘位事实并入开盘涨幅格 title（默认态不出字，只留 title 文案）
  const openLimitNote =
    r.openAtLimit === true
      ? '；开盘价＝当日涨停价'
      : r.openAtLimit === false
        ? '；开盘价低于当日涨停价' + (r.absorbOnRead ? '（读口现算）' : '')
        : ''
  // 峰值额＝竞价期间委买金额最高观测值（与竞价试盘页同字段；试盘行原料缺位显 -）
  const maxV = atNum(r.maxAmount)
  const maxTip =
    '峰值额＝竞价期间委买金额的最高观测值（元）。与竞价试盘页「峰值额」同字段；无数据显 -。'
  const lbTxt = r.lbState || '-'
  const evid = evidenceCellHtml(r, (r.corpusState || {}).prevDate) // 监管徽章=T−1 收盘档
  const dkey = js(r.tradingDate || '')
  const sourceCell = r.status === 'pending'
    ? badge('待打标', 'b-amber', '手动选股已入名单，待晨跑/即时打标')
    : (alSourceBadges(r) || '-')
  // 行级产出状态：叙事被重建过 / 当日撮合终值缺席的降级产出
  const rebuiltBadge = r.rebuiltAt
    ? badge('已重建', 'b-blue', r.rebuiltAt + (r.rebuildReason ? '；' + r.rebuildReason : ''))
    : ''
  const degradedBadge =
    r.matchedReady === false
      ? badge('撮合档缺席', 'b-amber', '当日撮合终值缺席，按降级产出判定')
      : ''
  return (
    '<tr class="lg-row' +
    (open ? ' open' : '') +
    (STATE.relayFocus === r.tradingDate ? ' focus' : '') +
    '" onclick="alRow(\'' +
    dkey +
    '\')">' +
    '<td class="num"><span class="lg-caret" title="展开/收起判定日志"' +
    ' onclick="event.stopPropagation(); alToggle(\'' +
    js(alKey(r)) +
    '\')">▶</span>' +
    esc((r.tradingDate || '').slice(5)) +
    '</td>' +
    '<td>' +
    esc(r.code) +
    '</td>' +
    '<td>' +
    esc(r.name || '') +
    rebuiltBadge +
    degradedBadge +
    '</td>' +
    '<td>' +
    esc(r.board || '未归属') +
    (r.boardSource === 'kpl_theme'
      ? ' ' + ((r.boardMapping || {}).pickedBy === 'kpl_theme_fallback'
        ? badge('KPL', 'b-blue', '板块归属＝KPL题材库兜底（昨日涨停分组与来源线索均未命中）')
        : badge('KPL', 'b-gray', '题材库兜底未解析（该股无题材映射或题材库读口不可用）'))
      : '') +
    '</td>' +
    '<td class="num" title="连板状态（KPL 竞价通道；带「昨」为昨日口径）">' +
    esc(lbTxt) +
    '</td>' +
    '<td class="num ' +
    kcls(pctV) +
    '" title="竞价涨幅＝09:15 竞价（与竞价试盘页同字段）">' +
    pctTxt +
    '</td>' +
    '<td class="num ' +
    kcls(openV) +
    '" title="开盘涨幅＝09:25 撮合（与竞价试盘页同字段' +
    openSrcNote +
    '）' +
    openLimitNote +
    '">' +
    openTxt +
    alOpenLimitTag(r) +
    '</td>' +
    '<td class="num" title="' +
    esc(maxTip) +
    '">' +
    alMaxAmtTxt(maxV) +
    '</td>' +
    '<td class="num" title="封板概率＝模型档位概率加权换算"><b>' +
    p.text +
    '</b></td>' +
    '<td>' +
    sourceCell +
    '</td><td>' +
    choice +
    alChoiceAudit(r) +
    alRiskBadges(r) +
    '</td><td>' +
    shapeCell +
    shapeWarn +
    '</td><td>' +
    carryCell +
    '</td><td>' +
    hardCell +
    '</td>' +
    '<td>' +
    evid +
    '</td><td>' +
    outcome +
    '</td></tr>' +
    (open ? '<tr class="lg-detail"><td colspan="16">' + alDetailHtml(r) + '</td></tr>' : '')
  )
}
function alOpenRow() {
  const k = STATE.alUi.openKey
  if (!k) return null
  return alRows().find((r) => alKey(r) === k) || null
}
function alNarrOf(key) {
  const store = STATE.alNarr || {}
  return store[key] && store[key] !== null ? store[key] : null
}
function alEntryReq(r) {
  const got = alNarrOf(alKey(r)) || {}
  if (got.error != null)
    return {
      state: null,
      model: r.model != null ? r.model : null,
      questions: { _err: '语料拉取失败：' + got.error + '（收起后重开该行可重试）' },
    }
  return {
    state: got.narrative != null ? got.narrative : null,
    model: r.model != null ? r.model : null,
    questions:
      got.questionsRaw != null ? got.questionsRaw : { _note: '该存档未落 questionsRaw（旧文档）' },
  }
}
function alEntryResp(r) {
  const got = alNarrOf(alKey(r)) || {}
  if (got.responseRaw) return got.responseRaw
  return {
    _note: 'responseRaw 未存档（成功路径仅存解析结果）',
    answers: { auction_leader_seal_today: { choice: r.choice, probabilities: r.probabilities } },
    modelAnswers: {
      auction_leader_seal_today: { choice: r.modelChoice, probabilities: r.modelProbabilities },
    },
    gate: r.gate || null,
    evidenceMissing: r.evidenceMissing,
    evidenceMissingReason: r.evidenceMissingReason,
    model: r.model,
    usage: r.usage,
  }
}
function alDetailDoc(r) {
  const got = alNarrOf(alKey(r)) || {}
  const doc = Object.assign({}, r)
  if (got.narrative != null) doc.narrative = got.narrative
  if (got.questionsRaw != null) doc.questionsRaw = got.questionsRaw
  if (got.responseRaw != null) doc.responseRaw = got.responseRaw
  return doc
}
function alMode(m, ev) {
  if (ev) ev.stopPropagation()
  STATE.alUi.mode = m
  alRenderRows()
}
function alFilter(side, v) {
  const ui = STATE.alUi
  if (side === 'req') ui.q1 = v
  else ui.q2 = v
  alRedrawTrees()
}
function alRedrawTrees() {
  const r = alOpenRow()
  if (!r) return
  const ui = STATE.alUi
  const a = $('alReqTree'),
    b = $('alRespTree')
  if (a) a.innerHTML = treeHtml(alEntryReq(r), ui.q1 || '')
  if (b) b.innerHTML = treeHtml(alEntryResp(r), ui.q2 || '')
}
function alCopy(what, ev) {
  if (ev) ev.stopPropagation()
  const r = alOpenRow()
  if (!r) return
  const txt = JSON.stringify(
    what === 'doc' ? alDetailDoc(r) : what === 'req' ? alEntryReq(r) : alEntryResp(r),
    null,
    2,
  )
  copyText(txt, ev.currentTarget)
}
// 证据门原因标签：industry_tree_unmapped 且无板块＝旧口径误标，实为归属缺失；
// 仅显示层映射不改库；其余照 TL_GATE_CN。
function alGateLabel(r) {
  const reason = (r.gate || {}).reason
  if (reason === 'industry_tree_unmapped' && !r.board) return '板块归属缺失'
  return TL_GATE_CN[reason] || reason || '-'
}
function alDetailHtml(r) {
  const ui = STATE.alUi
  const mode = ui.mode || 'detail'
  const loading = alNarrOf(alKey(r)) === null
  const st = r.status || '-'
  const stColor = st === 'ok' ? '#16a34a'
    : st === 'degraded' || st === 'pending' ? '#a16207' : '#dc2626'
  const u = r.usage || {}
  const outKey = alOutcomeKey(r)
  const outTxt = outKey === 'pending' ? '待结算' : outKey === 'sealed' ? '当日封板' : '未封'
  const gated = r.gate && r.gate.applied
  const aKey = alKey(r)
  const anyBusy = !!STATE.rerunBusy
  const busy = STATE.rerunBusy === aKey
  const rerunBtnHtml =
    '<button class="rerun"' +
    (busy
      ? ' disabled'
      : anyBusy
        ? ' disabled title="另有重跑进行中，请稍候"'
        : ' title="AI 重新判定该竞价龙头"') +
    ' onclick="event.stopPropagation(); alRerun(\'' +
    js(aKey) +
    '\')">' +
    (busy ? '重跑中…' : '重跑') +
    '</button>'
  const rm =
    STATE.rerunMsg && STATE.rerunMsg.key === aKey
      ? '<div class="prov" style="margin:10px 0 0;color:' +
        (STATE.rerunMsg.ok ? 'var(--green)' : 'var(--amber)') +
        '">' +
        esc(STATE.rerunMsg.text) +
        '</div>'
      : ''
  const head =
    '<div class="lg-head"><div class="lg-title">⚡' +
    esc(r.tradingDate || '') +
    ' · ' +
    esc(r.name || '') +
    '（' +
    esc(r.code) +
    '）· ' +
    esc(r.board || '未归属') +
    '<span class="lg-asof">' +
    esc(r.computedAt || '') +
    '</span></div>' +
    '<div class="lg-toggle">' +
    rerunBtnHtml +
    '<button class="' +
    (mode === 'detail' ? 'on' : '') +
    '" onclick="alMode(\'detail\', event)">详细信息</button>' +
    '<button class="' +
    (mode === 'raw' ? 'on' : '') +
    '" onclick="alMode(\'raw\', event)">原始 JSON</button></div></div>'
  const cs = r.corpusState || {}
  const meta =
    '<div class="lg-meta">' +
    '<div><div class="k">持续时间</div><div class="v">' +
    (r.latencyMs != null ? esc(String(r.latencyMs)) + ' ms' : '-') +
    '</div></div>' +
    '<div><div class="k">输入 tokens</div><div class="v">' +
    (u.input_tokens != null ? Number(u.input_tokens).toLocaleString() : '-') +
    '</div></div>' +
    '<div><div class="k">输出 tokens</div><div class="v">' +
    (u.output_tokens != null ? Number(u.output_tokens).toLocaleString() : '-') +
    '</div></div>' +
    '<div><div class="k">状态</div><div class="v" style="color:' +
    stColor +
    '">' +
    esc(st) +
    '</div></div>' +
    '<div><div class="k">版本</div><div class="v">' +
    esc(r.questionSetVersion || '旧代') +
    '</div></div>' +
    '<div><div class="k">结局</div><div class="v">' +
    esc(outTxt) +
    (r.outcomeSource ? '（' + esc(r.outcomeSource) + '）' : '') +
    '</div></div>' +
    '<div><div class="k">竞价通道</div><div class="v">' +
    esc(cs.bidLane || '-') +
    '</div></div>' +
    '<div><div class="k">龙虎榜日期</div><div class="v">' +
    esc(cs.lhbDate || '-') +
    '</div></div>' +
    (gated
      ? '<div><div class="k">证据门</div><div class="v" style="color:#a16207">' +
        esc(alGateLabel(r)) +
        '</div></div>'
      : '') +
    (r.errorCode
      ? '<div><div class="k">错误码</div><div class="v" style="color:#dc2626">' +
        esc(r.errorCode) +
        '</div></div>'
      : '') +
    '</div>'
  let body
  if (mode === 'raw') {
    body =
      '<div class="lg-raw"><div class="lg-phead" style="border-bottom:none;padding:10px 0 0">' +
      '<b>存档文档 JSON（原始）</b>' +
      '<button class="lg-copy" onclick="alCopy(\'doc\', event)">⧉ 复制</button></div>' +
      '<pre>' +
      esc(JSON.stringify(alDetailDoc(r), null, 2)) +
      '</pre></div>'
  } else if (loading) {
    body = '<div class="lg-empty" style="padding:18px">投喂语料载入中…</div>'
  } else {
    body =
      '<div class="lg-panels">' +
      '<div class="lg-panel"><div class="lg-phead"><b>请求</b>' +
      '<span class="st">state+model+questions</span>' +
      '<button class="lg-copy" onclick="alCopy(\'req\', event)">⧉ 复制</button></div>' +
      '<input class="lg-filter" placeholder="筛选 JSON..." value="' +
      esc(ui.q1 || '') +
      '" oninput="alFilter(\'req\', this.value)">' +
      '<div class="lg-tree" id="alReqTree">' +
      treeHtml(alEntryReq(r), ui.q1 || '') +
      '</div></div>' +
      '<div class="lg-panel"><div class="lg-phead"><b>响应</b>' +
      '<span class="dot" style="background:' +
      stColor +
      '"></span>' +
      '<span class="st">' +
      esc(st) +
      '</span>' +
      '<button class="lg-copy" onclick="alCopy(\'resp\', event)">⧉ 复制</button></div>' +
      '<input class="lg-filter" placeholder="筛选 JSON..." value="' +
      esc(ui.q2 || '') +
      '" oninput="alFilter(\'resp\', this.value)">' +
      '<div class="lg-tree" id="alRespTree">' +
      treeHtml(alEntryResp(r), ui.q2 || '') +
      '</div></div>' +
      '</div>'
  }
  const warn = r.modelChoice && r.modelChoice !== r.choice
    ? '<div class="prov" style="margin:10px 0 0;color:var(--amber)">证据门覆盖：模型原答 ' +
      esc(AL_CHOICE_CN[r.modelChoice] || r.modelChoice) +
      ' → 采纳 ' +
      esc(AL_CHOICE_CN[r.choice] || r.choice) +
      '；原始答案已存档备查</div>'
    : ''
  // 晨间叙事块：落库叙事被盘后重建改写时，展示模型判答时所见原文（随叙事
  // 惰性拉取同路取得）；缺席（历史档）不显示，行内「已重建」徽章仍披露重建态
  const gotN = alNarrOf(alKey(r)) || {}
  const morningTxt =
    typeof gotN.narrativeMorning === 'string' && gotN.narrativeMorning !== ''
      ? gotN.narrativeMorning
      : null
  const curTxt = gotN.narrative != null ? gotN.narrative : r.narrative
  const morningHtml =
    morningTxt != null && morningTxt !== curTxt
      ? '<div class="lg-panel" style="margin-top:10px">' +
        '<div class="lg-phead"><b>晨间叙事（模型判答时所见）</b>' +
        (r.rebuiltAt
          ? '<span class="st">当前叙事已于 ' +
            esc(r.rebuiltAt) +
            ' 重建' +
            (r.rebuildReason ? '：' + esc(r.rebuildReason) : '') +
            '</span>'
          : '') +
        '</div><pre style="max-height:360px">' +
        esc(morningTxt) +
        '</pre></div>'
      : ''
  const err = r.errorCode
    ? '<div class="prov" style="margin:10px 0 0;color:var(--red)">调用异常 ' +
      esc(r.errorCode) +
      '：' +
      esc(r.errorDetail || '') +
      '</div>'
    : ''
  const foot =
    '<div class="lg-foot">' +
    '<span><span class="k">模型</span> <code>' +
    esc(r.model || '-') +
    '</code></span>' +
    '<span><span class="k">来源</span> <code>' +
    esc({ live: '前瞻', backfill: '回填' }[r.sampleOrigin] || r.sampleOrigin || '-') +
    '</code></span>' +
    '<span><span class="k">题集版本</span> <code>' +
    esc(r.questionSetVersion || '-') +
    '</code></span>' +
    '</div>'
  return (
    '<div class="lg-card" onclick="event.stopPropagation()">' +
    head +
    meta +
    rm +
    warn +
    err +
    alSeriesSectionHtml(r) +
    morningHtml +
    body +
    foot +
    '</div>'
  )
}
function alRow(date) {
  relayRow(date)
  alRenderRows()
}
function alToggle(key) {
  const ui = STATE.alUi
  if (ui.openKey === key) {
    ui.openKey = null
    ui.q1 = ''
    ui.q2 = ''
    alRenderRows()
    return
  }
  ui.openKey = key
  ui.q1 = ''
  ui.q2 = ''
  alRenderRows()
  const r = alRows().find((x) => alKey(x) === key)
  if (r && !STATE.alNarr[key]) void alLoadNarrative(r)
  if (r) void alSeriesEnsure(r.tradingDate) // 竞价过程序列档（按日缓存）
}
function alRerun(key) {
  if (STATE.rerunBusy) return
  const idx = key.indexOf(':')
  const date = key.slice(0, idx),
    code = key.slice(idx + 1)
  const ok = window.confirm(
    `重跑 ${date} ${code} 竞价龙头判定？\n\n将真实调用 jev 模型重新判定并覆盖当前存档（1 次 jev 调用）；叙事与人群取晨间冻结原件，所属板块档仅缺档/降级时全成员重建。\n结局字段保留（读口按需回填，或脚本手动结算）。竞价窗外仅限晨间出榜股。`,
  )
  if (!ok) return
  STATE.rerunBusy = key
  STATE.rerunMsg = null
  alRenderRows()
  jpost('/api/hotlist-jev/auction-leaders/rerun', { date: date, code: code })
    .then((r) => {
      STATE.rerunBusy = null
      const d = (r && r.doc) || {}
      STATE.rerunMsg = {
        key: key,
        ok: !!(r && r.ok),
        text:
          r && r.ok
            ? '重跑完成：状态 ' +
              (d.status || '-') +
              ' · 档位 ' +
              (AL_CHOICE_CN[d.choice] || d.choice || '-') +
              ' · tokens ' +
              JSON.stringify(d.usage || {})
            : '重跑未成功（' + rerunErrHead(r) + '）：' + rerunErrBody(r),
      }
      delete STATE.alNarr[key]
      return loadAll()
    })
    .then(() => {
      const r = alOpenRow()
      if (r && STATE.alUi.openKey === key) void alLoadNarrative(r)
      alRenderRows()
    })
    .catch((err) => {
      STATE.rerunBusy = null
      STATE.rerunMsg = {
        key: key,
        ok: false,
        text: '重跑请求失败：' + (err && err.message ? err.message : err),
      }
      alRenderRows()
    })
}
async function alLoadNarrative(r) {
  const key = alKey(r)
  if (!r.tradingDate) return
  STATE.alNarr = STATE.alNarr || {}
  if (STATE.alNarr[key] === null) return
  STATE.alNarr[key] = null
  const gen = r.computedAt || ''
  try {
    const doc = await jget(
      '/api/hotlist-jev/auction-leaders?with_narrative=1&date=' + encodeURIComponent(r.tradingDate),
    )
    const row = ((doc && doc.leaders) || []).find((x) => x.code === r.code)
    const cur = alOpenRow()
    if (gen && cur && cur.computedAt && cur.computedAt !== gen) return
    STATE.alNarr[key] = row
      ? { narrative: row.narrative,
          narrativeMorning: row.narrativeMorning,
          questionsRaw: row.questionsRaw,
          responseRaw: row.responseRaw }
      : {}
  } catch (e) {
    STATE.alNarr[key] = { error: String(e) }
  }
  if (STATE.alUi.openKey === key) alRenderRows()
}

// absent=结构化缺席如实展示
// 首帧/峰值/末帧为采集时点快照，不参与判定
async function alSeriesEnsure(date) {
  if (!date) return
  STATE.alSeries = STATE.alSeries || {}
  const cur = STATE.alSeries[date]
  if (cur && !cur.loading) return
  STATE.alSeries[date] = { loading: true }
  alRenderRows()
  try {
    const doc = await jget(
      '/api/hotlist-jev/auction-bidding-series?date=' + encodeURIComponent(date),
    )
    STATE.alSeries[date] = { doc: doc }
  } catch (e) {
    STATE.alSeries[date] = { error: String(e && e.message ? e.message : e) }
  }
  alRenderRows()
}
function alSeriesTs(v) {
  const n = Number(v)
  if (!v || !isFinite(n)) return ''
  const d = new Date(n * 1000)
  const p = (x) => String(x).padStart(2, '0')
  return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds())
}
function alSeriesPct(v) {
  const n = Number(v)
  return isFinite(n) ? n.toFixed(2) + '%' : ''
}
function alSeriesYi(v) {
  const n = Number(v)
  return isFinite(n) ? (n / 1e8).toFixed(2) + '亿' : ''
}
function alSeriesSectionHtml(r) {
  const date = r.tradingDate || ''
  const entry = (STATE.alSeries || {})[date]
  if (!entry) return ''
  let inner
  if (entry.loading) {
    inner = '<span style="color:var(--muted,#888)">竞价序列载入中…</span>'
  } else if (entry.error) {
    inner = '<span style="color:var(--amber)">竞价序列读取失败：' + esc(entry.error) + '</span>'
  } else {
    const doc = entry.doc || {}
    if (doc.absent) {
      inner =
        '<span style="color:var(--muted,#888)">序列档缺席：' +
        esc(doc.reason || 'no_series_today') +
        '</span>'
    } else {
      const sf = doc.stockFacts || {}
      const f = sf[r.code] || sf[String(r.code || '').slice(-6)]
      if (!f) {
        inner =
          '<span style="color:var(--muted,#888)">当日 tick ' +
          esc(String(doc.tickN != null ? doc.tickN : '-')) +
          ' 帧，无该股 tick（未进竞价池或中途退池）</span>'
      } else {
        const segs = []
        if (f.first)
          segs.push(
            '首帧竞价涨幅 ' +
              alSeriesPct(f.first.bidding_pct) +
              '（' +
              alSeriesTs(f.first.ts) +
              '）',
          )
        if (f.max)
          segs.push(
            '委买额峰值 ' + alSeriesYi(f.max.zt_buy_amount) + '（' + alSeriesTs(f.max.ts) + '）',
          )
        if (f.last)
          segs.push('末帧 ' + alSeriesPct(f.last.bidding_pct) + '（' + alSeriesTs(f.last.ts) + '）')
        inner = segs.length
          ? esc(segs.join(' → ')) +
            ' <span style="color:var(--muted,#888)">tick ' +
            esc(String(doc.tickN)) +
            ' 帧</span>'
          : '<span style="color:var(--muted,#888)">tick 存在但该股缺可读字段</span>'
      }
    }
  }
  return (
    '<div class="prov" style="margin:10px 0 0" title="竞价过程观测（09:10-09:35，约每5秒）：' +
    '首笔/峰值/末笔均为观测时点值"><b>竞价过程</b>　' +
    inner +
    '</div>'
  )
}
