# -*- coding: utf-8 -*-
"""竞价列表 KPL 直采器（真源头合同，2026-11-16 MITM 定案）。

合同（冻结，雷电模拟器 mitmproxy 实抓 + st=100 独立重放验证）：
- POST https://apphwhq.kaipanla.com/w1/api/index.php（**kaipanla.com 现行代际域**；
  longhuvip.com 为旧代际，对 DaBanList 族一律返回占位垃圾——2026-11-16 六发矩阵实证）；
- form body: a=MorningBiddingList&c=HomeDingPan&Type=4&PidType=0&Order=1&st=N&Index=M
  + 五件套（apiv=w48/VerSion=6.3.20.2/PhoneOSNew=1/Red=0/DeviceID）+ 凭据（UserID/Token）；
- 响应：{"info": [[行]], "day", "time", "status", "ttag", "errcode":"0"}，
  行=统一数组位 17 列（与 socket 2103 pid=8 同源同族：委买额/竞价净额/竞价成交额
  三字段已与 :8002 快照逐值吻合）；
- 翻页：Index 按页长偏移，rows < st 即末页（2026-11-16 实测 100+14=114 只）。

17 列语义（已对齐 ↔ socket pid=8 具名字段；未对齐列保留原名 colN 不猜）：
  0 code / 1 name / 2 price / 3 pct(实时涨幅) / 4 zt_buy_amount(委买额) /
  5 bidding_pct(竞价涨幅) / 6 bidding_net(竞价净额) / 7 bidding_turnover(竞价换手) /
  8 bidding_amount(竞价成交额) / 9 col9(未破译,09:20后累计量) / 10 col10(col8近似重复) /
  11 plate(板块) / 12 circulated_value(流通市值) / 13 col13(未破译) /
  14 col14(未破译) / 15 col15(未破译) / 16 state(连板态「首板/4连板」)

频控预算（红线 10）：POST 走 _post_form 全局 ≥2s 锁；单次采集 ≤5 页签×MAX_PAGES 页/帧；
调用时点=打标链竞价窗内一次（冻结态快照），页面/读口只读库不触发上游。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from backend.operations.auction_bidding_facts import _postmatch_placeholder_rescue

KBL_MBL_HOST = "https://apphwhq.kaipanla.com/w1/api/index.php"
COLLECTION_MBL_RAW = "kpl_morning_bidding_raw"
_TZ_CST = timezone(timedelta(hours=8))
MAX_PAGES = 5

# 17 列具名映射（未破译列保原名，语义待窗内 App 同屏对拍后补）
_COLUMN_NAMES = ("code", "name", "price", "pct", "zt_buy_amount", "bidding_pct",
                 "bidding_net", "bidding_turnover", "bidding_amount", "col9",
                 "col10", "plate", "circulated_value", "col13", "col14", "col15",
                 "state")


def _post(url: str, params: dict[str, Any]) -> dict[str, Any]:
    from backend.services.kpl_ranking_service import _UA_STOCKS, _post_form
    return _post_form(url, params, _UA_STOCKS)


def _base_params() -> dict[str, Any]:
    from backend.services.theme.mapping_refresh import KPL_APP_BASE_PARAMS
    out = {k: KPL_APP_BASE_PARAMS[k] for k in ("UserID", "DeviceID", "Token")}
    out.update({"apiv": "w48", "VerSion": "6.3.20.2", "PhoneOSNew": 1, "Red": 0})
    return out


def parse_mbl_rows(info: list[list[Any]]) -> dict[str, dict]:
    """统一数组位行 → {code6: 具名字段 dict}（保留 raw 全行；缺列如实缺）。"""
    rows: dict[str, dict] = {}
    for raw in info or []:
        if not isinstance(raw, list) or not raw:
            continue
        c6 = str(raw[0])[-6:] if raw[0] is not None else ""
        if not c6:
            continue
        rec: dict[str, Any] = {"code": c6}
        for i, name in enumerate(_COLUMN_NAMES):
            rec[name] = raw[i] if i < len(raw) else None
        rec["raw"] = list(raw)
        rows[c6] = rec
    return rows


def frame_is_premarket_virtual(rows_raw: Any) -> bool:
    """帧级盘前虚拟态判别（纯函数）：全部条目竞价成交额（17 列位 8）为 0、缺列或
    不可判数值 → 盘前虚拟态（帧时刻虽 ≥09:25 但成交额未翻转，不具撮合终值语义）；
    存在任一非零成交额 → 已翻转（False）。空帧（无条目）恒判虚拟态，与读侧
    rows 空投影 None 同向；非列表 rows_raw 同样按虚拟态处理。"""
    if not isinstance(rows_raw, (list, tuple)):
        return True
    for raw in rows_raw:
        if not isinstance(raw, (list, tuple)) or len(raw) <= 8:
            continue
        v = _f(raw[8])
        if v is not None and v != 0:
            return False
    return True


# 竞价页多筛选页签（PidType=页签, Type=排序字段）：炸板/撤单龙头掉出「涨停委买」
# 页签后仍留在「撮合成交」「近期热门」页签，单页签采集会漏，故按页签并集跟踪。
MBL_TABS: tuple[tuple[int, int, int], ...] = (
    (0, 4, 1),    # 涨停委买
    (1, 10, 1),   # 撮合成交>2000w
    (2, 5, 1),    # 近期热门股
    (3, 6, 1),    # 主力净额>1000w
    (4, 5, 0),    # 竞价砸盘
)


def _fetch_mbl_tab(pid_type: int, type_: int, order: int, page_size: int,
                   max_pages: int, *, valid_guard: bool = False,
                   list_fallback: bool = False) -> dict[str, Any]:
    """单页签分页拉全量（≤max_pages 页；rows < page_size 即末页）。失败结构化返回。"""
    all_rows: dict[str, dict] = {}
    attempts: list[dict] = []
    meta: dict[str, Any] = {}
    truncated = False
    for page in range(max_pages):
        index = page * page_size
        params = _base_params()
        params.update({"a": "MorningBiddingList", "c": "HomeDingPan", "Type": type_,
                       "PidType": pid_type, "Order": order, "st": page_size,
                       "Index": index})
        try:
            data = _post(KBL_MBL_HOST, params)
        except Exception as exc:  # noqa: BLE001 — 结构化记录不重试
            attempts.append({"index": index, "state": f"http_error:{type(exc).__name__}",
                             "message": str(exc)[:120]})
            return {"state": f"http_error:{type(exc).__name__}", "rows": all_rows,
                    "n_rows": len(all_rows), "pages": page, "attempts": attempts,
                    "message": str(exc)[:120]}
        errcode = data.get("errcode")
        if errcode is not None and errcode not in (0, "0"):
            attempts.append({"index": index, "state": f"kpl_errcode:{errcode}",
                             "message": str(data.get("msg") or "")[:120]})
            return {"state": f"kpl_errcode:{errcode}", "rows": all_rows,
                    "n_rows": len(all_rows), "pages": page, "attempts": attempts,
                    "message": str(data.get("msg") or "")[:120]}
        rows_raw = data.get("info")
        if not isinstance(rows_raw, list) and list_fallback:
            rows_raw = data.get("list")   # 同族响应回退键 list（部分响应形态）
        if not isinstance(rows_raw, list):
            attempts.append({"index": index, "state": "parse_error:info_not_list",
                             "got": type(rows_raw).__name__})
            return {"state": "parse_error:info_not_list", "rows": all_rows,
                    "n_rows": len(all_rows), "pages": page, "attempts": attempts,
                    "message": f"info type={type(rows_raw).__name__}"}
        page_rows = parse_mbl_rows(rows_raw)
        if valid_guard:
            # 水印占位行（非 6 位数字码）一律拒收，不写垃圾进终值权威档。
            page_rows = {c: r for c, r in page_rows.items()
                         if len(c) == 6 and c.isdigit()}
            if rows_raw and not page_rows:
                attempts.append({"index": index, "state": "parse_error:no_valid_code_rows",
                                 "n_raw": len(rows_raw),
                                 "sample": str(rows_raw[0])[:120]})
                return {"state": "parse_error:no_valid_code_rows", "rows": {},
                        "n_rows": 0, "pages": len(attempts), "attempts": attempts,
                        "truncated": False, **meta}
        all_rows.update(page_rows)
        meta = {k: data.get(k) for k in ("day", "time", "status") if data.get(k) is not None}
        attempts.append({"index": index, "state": "ok", "n_rows": len(page_rows)})
        if len(rows_raw) < page_size or not page_rows:
            break
    else:   # 页数耗尽且末页仍满页 → 无法确认全量（审计可见）
        truncated = True
    return {"state": "ok", "rows": all_rows, "n_rows": len(all_rows),
            "pages": len(attempts), "attempts": attempts, "truncated": truncated,
            **meta}


def _fetch_mbl_union(page_size: int, max_pages: int, *, valid_guard: bool = False,
                     list_fallback: bool = False) -> dict[str, Any]:
    """多页签并集（code 去重、先见页签优先）；单页签失败不阻断其余（fail-visible）。"""
    all_rows: dict[str, dict] = {}
    tabs_of: dict[str, list[int]] = {}
    tab_counts: dict[str, int] = {}
    attempts: list[dict] = []
    meta: dict[str, Any] = {}
    truncated = False
    ok_any = False
    first_err: str | None = None
    first_err_msg: str | None = None
    for pid_type, type_, order in MBL_TABS:
        tab = _fetch_mbl_tab(pid_type, type_, order, page_size, max_pages,
                             valid_guard=valid_guard, list_fallback=list_fallback)
        tab_rows = tab.get("rows") or {}
        tab_counts[str(pid_type)] = len(tab_rows)
        for c6, rec in tab_rows.items():
            all_rows.setdefault(c6, rec)
            tabs_of.setdefault(c6, []).append(pid_type)
        attempts.extend({"tab": pid_type, **a} for a in (tab.get("attempts") or []))
        if tab.get("state") == "ok":
            ok_any = True
            truncated = truncated or bool(tab.get("truncated"))
            if not meta:
                meta = {k: tab[k] for k in ("day", "time", "status") if k in tab}
        elif first_err is None:
            first_err = tab.get("state")
            first_err_msg = tab.get("message")
    state = "ok" if ok_any else (first_err or "parse_error:info_not_list")
    out = {"state": state, "rows": all_rows, "n_rows": len(all_rows),
           "pages": len(attempts), "attempts": attempts, "truncated": truncated,
           "partial": bool(ok_any and first_err),
           "tabs": tabs_of, "tabCounts": tab_counts,
           **meta}
    if not ok_any and first_err:
        out["message"] = first_err_msg or f"all_tabs_failed:{first_err}"
    return out


def fetch_morning_bidding_list(page_size: int = 100, max_pages: int = MAX_PAGES) -> dict[str, Any]:
    """真源头多页签并集拉全量（≤max_pages 页/页签；rows < page_size 即末页）。"""
    return _fetch_mbl_union(page_size, max_pages)


def persist_morning_bidding_raw(db: Any, date: str, result: dict[str, Any]) -> dict[str, Any]:
    """真源头日档落库（_id=日期，rows 键=6 位代码）。

    红线 1：空档（ok 且 0 行=当日无竞价股）也是事实照写；部分页失败但已取回 rows
    时同样落库并打 partial=true 质量标记；非 ok 且 0 行不写（不覆盖同日既有好档）。
    """
    rows = result.get("rows") or {}
    state = result.get("state")
    partial = bool(state and state != "ok") or bool(result.get("partial"))
    now = datetime.now(_TZ_CST).isoformat(timespec="seconds")
    doc = {"_id": date, "date": date, "source": "kpl_direct_morning_bidding",
           "rows": rows, "n_rows": len(rows),
           "pages": result.get("pages"), "day": result.get("day"),
           "time": result.get("time"), "status": result.get("status"),
           "state": state, "partial": partial,
           "truncated": bool(result.get("truncated")),
           "tabs": result.get("tabs") or {}, "tabCounts": result.get("tabCounts") or {},
           "attempts": result.get("attempts") or [],
           "fetchedAt": now, "updatedAt": now}
    db[COLLECTION_MBL_RAW].replace_one({"_id": date}, doc, upsert=True)
    return {"ok": True, "collection": COLLECTION_MBL_RAW, "n_rows": len(rows),
            "partial": partial, "state": state}


def collect_auction_bidding_direct(db: Any, date: str) -> dict[str, Any]:
    """采集+落库一体（打标链竞价窗内调用；dry-run 由调用方短路）。"""
    result = fetch_morning_bidding_list()
    out = {k: result.get(k) for k in ("state", "n_rows", "pages", "day", "time",
                                      "status", "message") if result.get(k) is not None}
    out["attempts"] = result.get("attempts") or []
    out["truncated"] = bool(result.get("truncated"))
    # 红线 1：ok 照写（含当日无股空档事实）；非 ok 但有部分 rows 也写（partial 标记
    # 在 persist 内）；非 ok 且 0 行不写、不覆盖既有好档
    if result.get("state") == "ok" or result.get("rows"):
        out["persistState"] = persist_morning_bidding_raw(db, date, result)
    return out


def load_morning_bidding_raw(db: Any, date: str) -> dict[str, dict] | None:
    """日档读（纯库读）；无档返回 None（调用方 fail-visible）。"""
    doc = db[COLLECTION_MBL_RAW].find_one({"_id": date})
    if not doc:
        return None
    return doc.get("rows") or {}

# ══════ 窗内多帧采集（2026-11-17 col9 判约定案：主假设证伪，09:20 后累计量）══════
# 频控预算（红线 9）：仅竞价窗 09:15-09:26 内、随 archiver 60s 轮询每轮一帧；
# 帧数硬上限 ≤15/日（≈窗内 11 轮 + 余量），每帧 2 POST（100/页翻页），走 _post_form
# ≥2s 全局锁；窗外/非交易日静默跳过（fail-visible 进返回态）。
COLLECTION_MBL_SERIES = "kpl_mbl_series"
MBL_FRAME_MAX = 15
MBL_WINDOW = ("09:15", "09:26")


def _in_mbl_window(now: Any) -> bool:
    hm = now.strftime("%H:%M")
    return MBL_WINDOW[0] <= hm <= MBL_WINDOW[1]


def collect_mbl_frame_series(db: Any, date: str, now: Any = None) -> dict[str, Any]:
    """窗内一帧 MBL（raw 数组态）追加进 kpl_mbl_series（时变行为观测档）。

    2026-11-17 六帧判约定案：col9 主假设（09:20 撤后余额）证伪——09:20 前恒 0、09:20:18 起从零单调累计（002685: 0→93M→187M→205M→216M），为 09:20 参照的累计量非余额，语义未破译保 colN 原名（§7.7）；col4≈socket zt_buy_amount（多只精确相等锚定）；col10≈col8 非严格重复（帧间时点采样差）。
    通道保留供后续语义勘察。
    """
    from datetime import datetime as _dt
    now = now or _dt.now()
    if not _in_mbl_window(now):
        return {"state": "skipped_out_of_window", "window": list(MBL_WINDOW)}
    doc = db[COLLECTION_MBL_SERIES].find_one({"_id": date}) or {}
    frames = doc.get("frames") or []
    if len(frames) >= MBL_FRAME_MAX:
        return {"state": "skipped_budget_exhausted", "frames": len(frames)}
    res = fetch_morning_bidding_list()
    if res.get("state") != "ok":
        return {"state": res.get("state"), "message": res.get("message"),
                "frames": len(frames)}
    raw_rows = [r["raw"] for r in res["rows"].values()]
    frame = {"ts": now.isoformat(timespec="seconds"), "n_rows": len(raw_rows),
             "day": res.get("day"), "rows": raw_rows,
             "tabs": res.get("tabs") or {}, "tabCounts": res.get("tabCounts") or {}}
    db[COLLECTION_MBL_SERIES].update_one(
        {"_id": date},
        {"$set": {"date": date, "updatedAt": now.isoformat(timespec="seconds")},
         "$push": {"frames": {"$each": [frame], "$slice": -MBL_FRAME_MAX}}},
        upsert=True)
    return {"state": "ok", "frameN": len(frames) + 1, "n_rows": len(raw_rows)}


# ══════ 竞价撮合终值权威（2026-11-20 App 源码定案：Type=7 幻影退役）══════
# 原「盯盘 Type=7」假设被首采实证推翻（DaBanList&Type=7&PidType=8 返回水印占位行）。
# App 源码定案（红线 9，证据链）：竞价页=MorningBiddingFragment→MorningBiddingModel
# 默认 g="0"(PidType)/h=4(Type)/i=1(Order)/d=20(st)→ui0.b→j00.D1("HomeDingPan",
# "MorningBiddingList", PidType/Type/Order/Index/st)；列映射=assets/
# MorningBiddingDynamicQuota（[5]竞价涨幅/[8]竞价成交额/[12]实际流通/[16]状态）
# +ui0.d（indexDatas=原始行数组）——与 2026-11-16 MITM 冻结的 MBL 17 列合同完全吻合。
# 即：终值权威源=本采集器已在用的 MorningBiddingList（Type=4 PidType=0 Order=1），
# 09:25 撮合后 col5/8/7 冻结为撮合终值；col2 价/col3 实时涨幅仅 09:30 前=开盘价/开盘涨幅
# （09:30 后变实时值，不得作开盘口径）。掉池股早退值=App 同屏口径（App 自身亦如此，
# 全面对齐不超 App；原残留 3「Wzs 差异」=Wzs 另源，不在对齐范围）。
# 供给形态（零新增外呼优先）：①投影—— 采集器 09:26 审计槽已落 kpl_morning_bidding_raw
# 冻结快照（fetchedAt≥09:25 即撮合后；原打标链审计线程已移出 run），纯库投影为终值档；
# ②直采兑底——raw 缺档/撮合前快照时直请 MorningBiddingList（实时端点，仅返回最近交易日，day 守卫防错档）。
# 频控预算（红线 10）：仅 09:26 早盘槽启用，常态投影零外呼；
# 直采兑底 ≤2 次/日（≤MAX_PAGES 页），走 _post_form 全局 ≥2s 锁；页面/读口只读库。
# 跨会话合同：rows[code]={pct,price,amount,turnover,end_time}（pct=col5 撮合终值；
# price=<09:30 快照开盘价，≥09:30 快照逐股保留既有开盘价不被实时价覆盖；
# amount=col8，col7/col8 双 0=App 同屏掉池占位 → col10 撮合收敛兜底+换手派生，
# 掉池 0 是缺位非事实）。
COLLECTION_AUCTION_MATCHED = "kpl_auction_matched"


def fetch_auction_matched_list(page_size: int = 100, max_pages: int = MAX_PAGES) -> dict[str, Any]:
    """MorningBiddingList 撮合后多页签并集拉全量（rows<page_size 即末页）。

    与 MBL 窗内采集同合同（多页签并集）；带行键守卫拒收水印占位行。失败结构化返回。
    """
    return _fetch_mbl_union(page_size, max_pages, valid_guard=True, list_fallback=True)


def _matched_terminal_rows(rows: dict[str, dict], *,
                           price_valid: bool = True) -> dict[str, dict]:
    """17 列具名行 → 跨会话终值合同 {pct,price,amount,turnover,end_time}（缺列如实 None）。

    pct=col5 竞价涨幅（09:25 撮合后冻结终值，全天有效）；price=col2 仅快照时点
    <09:30 在场（=开盘价），09:30 后 col2 变实时价→price_valid=False 缺席披露。
    amount=col8；col7/col8 双 0=App 撮合后同屏掉池占位 → 占位抢救单源同
    auction_bidding_facts（col10 撮合收敛兜底+派生换手；抢救行带 amount_src/
    turnover_src 披露）；col10 ≤0/缺保持原值（留池真 0 保留）。
    """
    out: dict[str, dict] = {}
    for c6, r in (rows or {}).items():
        rs: list[str] = []
        amt, tur, rescued = _postmatch_placeholder_rescue(
            _f(r.get("bidding_amount")), _f(r.get("bidding_turnover")),
            _f(r.get("col10")), _f(r.get("circulated_value")), rs)
        row = {"pct": r.get("bidding_pct"),
               "price": r.get("price") if price_valid else None,
               "amount": amt, "turnover": tur,
               "end_time": None}   # 17 列无时点列，fail-visible
        if rescued:
            row["amount_src"] = "col10_converged"
            row["turnover_src"] = "derived_cap"
        out[c6] = row
    return out


def project_matched_from_mbl_raw(db: Any, date: str) -> dict[str, Any] | None:
    """零外呼投影：labeling 链 ~09:26 冻结快照 kpl_morning_bidding_raw → 终值档候选。

    fetchedAt≥09:25（撮合后）才具终值语义；<09:30 快照 price 在场（=开盘价），
    ≥09:30 快照仅 pct/amount/turnover 终值（price 缺席）。raw 缺档/撮合前快照/非 ok
    返回 None（调用方直采兑底）。纯库读，不触发上游（单主链：raw 为唯一上游快照）。
    """
    doc = db[COLLECTION_MBL_RAW].find_one({"_id": date})
    if not doc or doc.get("state") != "ok":
        return None
    rows = doc.get("rows") or {}
    if not rows:
        return None
    try:
        snap = datetime.fromisoformat(str(doc.get("fetchedAt")))
    except (TypeError, ValueError):
        return None
    if snap.tzinfo is None:
        snap = snap.replace(tzinfo=_TZ_CST)
    hm = snap.astimezone(_TZ_CST).hour * 60 + snap.astimezone(_TZ_CST).minute
    if hm < 9 * 60 + 25:
        return None   # 撮合前快照≠终值（fail-visible：不伪装）
    return {"state": "ok", "rows": rows, "n_rows": len(rows), "pages": None,
            "day": doc.get("day"), "time": doc.get("time"),
            "mode": "mbl_raw_projection", "snapshotAt": str(doc.get("fetchedAt")),
            "priceValid": hm < 9 * 60 + 30, "truncated": False,
            "attempts": [{"state": "projection", "n_rows": len(rows),
                          "snapshotAt": str(doc.get("fetchedAt"))}]}


# ── 腾讯补源（2026-11-20 用户裁决：MBL 榜外股 09:26 前补开盘撮合价/涨幅）──
# 红线 9 语义依据：get_auction_snapshot_tencent 2026-11-13 实测台账（预登记 §5）：
# 09:25–09:30 窗口内 field3 现价=竞价撮合价（开盘撮合成交价）、field32=涨跌%、
# field37=竞价成交额、field38=换手%——本日 603030 全筑股份人工对拍
# （今开 2.11/昨收 2.34 → -9.83% = 读数榜 jj_percent 逐值吻合）旁证同源语义。
# 频控预算（红线 10）：仅 gate(09:25:35)/早盘 upgrade(09:26) 两槽启用，窗口门
# [09:25,09:30) 内各 1 轮；批量 100 码/请求（qt.gtimg.cn 逗号合拼），
# 宇宙≤~400 → 最坏 4 请求/轮 × 2 轮 = ≤8 发/日；30s TTL 去重复用。
_TENCENT_SUPPLEMENT_BATCH = 100


# ── 腾讯补源实时通道（2026-11-26 用户裁决：09:15 起 3s 轮询，榜外/掉池股窗内
# 实时开盘涨幅；09:25:35 gate 冻结一次落库不变，单主链保持）──
# 频控预算（红线 10）：窗 [09:15,09:26) 3s/轮≈220 轮；宇宙=序列∪MBL raw−MBL 帧并集
# ≤~400 码、100 码/批 → ≤4 发/轮，日预算≤~900 发；连续失败退避 10/20/30s 封顶。
# 语义边界：[09:15,09:25) field3/32=虚拟撮合价、field37/38=虚拟竞价累计额/换手
# （行情软件同屏口径，板块金额聚合依赖额字段实时在场）；落库仅 latest
# 快照（rows 合并更新，不留 tick 史）；终值权威仍=kpl_auction_matched（gate 槽）。
_TENCENT_LIVE_COLLECTION = "kpl_tencent_supplement_live"
_TENCENT_LIVE_WINDOW = ("09:15", "09:26")
_TENCENT_LIVE_BACKOFF_S = (10.0, 20.0, 30.0)


def _in_tencent_live_window(now: Any = None) -> bool:
    """实时轮询窗 [09:15,09:26) CST：对齐 MBL 窗；窗外零外呼（含夜间/盘后补跑）。"""
    dt = now or datetime.now(_TZ_CST)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_TZ_CST)
    dt = dt.astimezone(_TZ_CST)
    secs = dt.hour * 3600 + dt.minute * 60 + dt.second
    h0, m0 = (int(x) for x in _TENCENT_LIVE_WINDOW[0].split(":"))
    h1, m1 = (int(x) for x in _TENCENT_LIVE_WINDOW[1].split(":"))
    return h0 * 3600 + m0 * 60 <= secs < h1 * 3600 + m1 * 60


def _tencent_live_covered(db: Any, date: str) -> set[str]:
    """MBL 帧并集成员（kpl_mbl_series frames[].tabs 键=6 位代码串）：
    终值将归 MBL 主源，live 通道不重复轮询（成员制不回收，帧内在场≈终值在场）。"""
    doc = db["kpl_mbl_series"].find_one({"_id": date}, {"frames.tabs": 1}) or {}
    out: set[str] = set()
    for fr in doc.get("frames") or []:
        out.update(str(c)[-6:] for c in ((fr or {}).get("tabs") or {}))
    return out


def collect_tencent_supplement_live(db: Any, date: str, *, now: Any = None) -> dict[str, Any]:
    """腾讯实时快照轮询 → kpl_tencent_supplement_live 日档（latest 合并覆写）。

    窗外零外呼；宇宙读失败/批量失败 → 结构化 state+退避，不抛不阻断归档循环；
    行={pct,price,amount,turnover,end_time=None}（field3/32/37/38 窗内虚拟撮合
    同屏口径，板块金额聚合依赖额字段实时在场；与终值合同行同形）。
    rows 合并更新：单轮缺席股保留上次值（≤3s 陈旧，窗界内终值仍胜）。"""
    from datetime import datetime as _dt
    now = now or _dt.now()
    if not _in_tencent_live_window(now):
        return {"state": "skipped_out_of_window", "window": list(_TENCENT_LIVE_WINDOW)}
    if now.tzinfo is None:
        now = now.replace(tzinfo=_TZ_CST)
    epoch = now.timestamp()
    col = db[_TENCENT_LIVE_COLLECTION]
    doc = col.find_one({"_id": date}) or {}
    fail_streak = int(doc.get("failStreak") or 0)
    nxt = float(doc.get("nextPollAt") or 0)
    if epoch < nxt:
        return {"state": "backoff", "failStreak": fail_streak,
                "nextPollAt": nxt, "pollN": int(doc.get("pollN") or 0)}

    def _fail(state: str) -> dict[str, Any]:
        """连续失败按序列退避（封顶 30s），状态留痕不抛（归档循环不阻断）。"""
        streak = min(fail_streak + 1, len(_TENCENT_LIVE_BACKOFF_S))
        delay = _TENCENT_LIVE_BACKOFF_S[min(fail_streak, len(_TENCENT_LIVE_BACKOFF_S) - 1)]
        out = {"state": state, "failStreak": streak,
               "nextPollAt": epoch + delay, "pollN": int(doc.get("pollN") or 0),
               "updatedAt": epoch}
        out["rows"] = doc.get("rows") or {}
        out["snapshotAt"] = doc.get("snapshotAt")
        col.replace_one({"_id": date}, {**out, "_id": date}, upsert=True)
        return out

    try:
        universe = _trial_universe(db, date)
    except Exception as exc:  # noqa: BLE001 — 宇宙读失败不外呼，结构化留痕
        return _fail(f"universe_read_failed:{type(exc).__name__}")
    missing = sorted({str(c)[-6:] for c in universe or []} - _tencent_live_covered(db, date))
    if not missing:
        return {"state": "no_missing", "pollN": int(doc.get("pollN") or 0)}
    rows: dict[str, dict] = {}
    unparsed: list[str] = []
    for i in range(0, len(missing), _TENCENT_SUPPLEMENT_BATCH):
        chunk = missing[i:i + _TENCENT_SUPPLEMENT_BATCH]
        try:
            snap = _tencent_snapshot(chunk)
        except Exception:  # noqa: BLE001 — 单批失败隔离
            unparsed.extend(chunk)
            continue
        items = (snap or {}).get("items") or {}
        for c in chunk:
            it = items.get(c) or {}
            pct = _f(it.get("bidding_pct"))
            price = _f(it.get("price"))
            if pct is None:
                unparsed.append(c)  # 撮合价未更新/畸形行 → 缺席不猜
                continue
            rows[c] = {"pct": pct, "price": price,
                       "amount": _f(it.get("bidding_amount")),
                       "turnover": _f(it.get("bidding_turnover")),
                       "end_time": None}
    merged = {**(doc.get("rows") or {}), **rows}
    out = {"_id": date, "date": date, "state": "ok" if rows else "no_rows",
           "pollN": int(doc.get("pollN") or 0) + 1, "updatedAt": epoch,
           "snapshotAt": epoch, "failStreak": 0, "nextPollAt": 0,
           "rows": merged, "n_rows": len(merged),
           "poll_rows": len(rows), "unparsed_n": len(unparsed),
           "universe_n": len(missing), "window": list(_TENCENT_LIVE_WINDOW)}
    if not rows and unparsed:
        out["failStreak"] = min(fail_streak + 1, len(_TENCENT_LIVE_BACKOFF_S))
        out["nextPollAt"] = epoch + _TENCENT_LIVE_BACKOFF_S[min(
            fail_streak, len(_TENCENT_LIVE_BACKOFF_S) - 1)]
    if unparsed:
        out["unparsed_sample"] = unparsed[:10]
    col.replace_one({"_id": date}, out, upsert=True)
    return {k: v for k, v in out.items() if k != "rows"}


def _f(v: Any) -> float | None:
    """float 消毒（NaN/Inf→None，与 auction_trial_derive._f 同口径，不伪装 0）。"""
    import math
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _tencent_ticks_page0(code: str) -> dict[str, Any]:
    """腾讯逐笔首页薄包装（monkeypatch 点；语义见 kpl_ranking_service 同名）。"""
    from backend.services.kpl_ranking_service import get_auction_ticks_page0
    return get_auction_ticks_page0(code)


def _tencent_snapshot(codes: list[str]) -> dict[str, Any]:
    """薄包装（lazy import 防环；测试 monkeypatch 点）。"""
    from backend.services.kpl_ranking_service import get_auction_snapshot_tencent
    return get_auction_snapshot_tencent(codes)


def _trial_universe(db: Any, date: str) -> list[str]:
    """试盘宇宙（序列∪MBL raw，纯库读；测试 monkeypatch 点）。"""
    from backend.services.market.trial_quote_supplement import trial_universe_codes
    return trial_universe_codes(db, date)


def _in_tencent_supplement_window(now: Any = None) -> bool:
    """窗口门 [09:25,09:30) CST：field3/32 竞价撮合语义实测合同仅在此窗成立；
    窗外（夜间补跑）一律零外呼（盘后现价=连续竞价价≠开盘撮合价）。"""
    dt = now or datetime.now(_TZ_CST)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_TZ_CST)
    dt = dt.astimezone(_TZ_CST)
    secs = dt.hour * 3600 + dt.minute * 60 + dt.second
    return 9 * 3600 + 25 * 60 <= secs < 9 * 3600 + 30 * 60


def supplement_matched_from_tencent(db: Any, date: str, *,
                                    covered_codes: Any = (),
                                    now: Any = None,
                                    allow_eod: bool = False) -> dict[str, Any]:
    """MBL 榜外股开盘撮合价/涨幅补源 → 终值合同行（不触 MBL rows 主源）。

    缺口=试盘宇宙（序列∪MBL raw）− MBL covered；603030 类掉池股由此补齐
    （MBL 成员制不回收 + pid8 掉池断流的双盲区，读数榜对拍实证存在真值）。
    窗外/宇宙读失败/腾讯失败/无码 → 结构化 state 零行（fail-visible，不伪装）。
    行合同与 matched 同形 {pct,price,amount,turnover,end_time=None}；来源披露在
    doc.supplement_state（库）与 derive open0925Src="tencent_open"（读口逐股）。

    allow_eod（2026-11-20 用户裁决：当日盘后补跑）：窗外改用今开(field5)/
    昨收(field4) 现算 pct=(今开-昨收)/昨收×100（两字段全天有效=开盘撮合价
    语义不漂移；603030 本日人工对拍 -9.83% 实证）；amount/turnover 盘后
    field37/38=全天累计≠竞价语义 → 一律 None 不伪装。state.mode="eod_open_field5"
    落 supplement_state 审计。窗内仍走 field32 live 语义（mode=live_window_field32）。"""
    eod = False
    if not _in_tencent_supplement_window(now):
        if not allow_eod:
            return {"state": "out_of_window", "source": "tencent_open",
                    "n_requested": 0, "n_rows": 0, "rows": {}, "missing": []}
        eod = True
    try:
        universe = _trial_universe(db, date)
    except Exception as exc:  # noqa: BLE001 — 宇宙读失败不外呼，结构化透出
        return {"state": f"universe_read_failed:{type(exc).__name__}",
                "source": "tencent_open", "n_requested": 0, "n_rows": 0,
                "rows": {}, "missing": []}
    missing = sorted({str(c)[-6:] for c in universe or []}
                     - {str(c)[-6:] for c in covered_codes})
    if not missing:
        return {"state": "no_missing", "source": "tencent_open",
                "n_requested": 0, "n_rows": 0, "rows": {}, "missing": []}
    rows: dict[str, dict] = {}
    unparsed: list[str] = []
    for i in range(0, len(missing), _TENCENT_SUPPLEMENT_BATCH):
        chunk = missing[i:i + _TENCENT_SUPPLEMENT_BATCH]
        try:
            snap = _tencent_snapshot(chunk)
        except Exception:  # noqa: BLE001 — 单批失败隔离，缺码照记
            unparsed.extend(chunk)
            continue
        items = (snap or {}).get("items") or {}
        for c in chunk:
            it = items.get(c) or {}
            if eod:
                # EOD：今开/昨收现算（field32 盘后语义不成立）；额/换手=逐笔
                # 首页 09:25 竞价 tick（skill §1.4 实测：首笔即竞价撮合，额单位元；
                # 002420 page0 首笔=pid8 冻结值分毫不差）；换手=额/流通市值×100
                # （MBL 同语义，603030 11-17 26669214/2499813743=1.07 实证）；
                # 逐笔缺/市值缺 → None 缺席披露（unparsed 记账，不伪装）
                op, pc = _f(it.get("open_price")), _f(it.get("prev_close"))
                pct = (op - pc) / pc * 100 if (op and pc and op > 0 and pc > 0) else None
                price = op
                amount = turnover = None
                if pct is not None:
                    tr = _tencent_ticks_page0(c)
                    if tr.get("ok"):
                        auc = [t for t in tr.get("ticks") or []
                               if str(t.get("time")) < "09:30:00"]
                        if auc:
                            amount = sum(float(t["amount"]) for t in auc)
                            mc = _f(it.get("float_mktcap_yi"))
                            if mc and mc > 0:
                                turnover = amount / (mc * 1e8) * 100
                    if amount is None:
                        unparsed.append(c)   # 逐笔缺：额度缺席披露
                        continue
            else:
                pct = _f(it.get("bidding_pct"))
                price = _f(it.get("price"))
                amount = _f(it.get("bidding_amount"))
                turnover = _f(it.get("bidding_turnover"))
            if pct is None:
                unparsed.append(c)   # 撮合价未更新/畸形行 → 缺席不猜
                continue
            rows[c] = {"pct": pct, "price": price, "amount": amount,
                       "turnover": turnover, "end_time": None}
    state = "ok" if rows else "no_items"
    return {"state": state, "source": "tencent_open",
            "mode": "eod_open_field5" if eod else "live_window_field32",
            "n_requested": len(missing), "n_rows": len(rows), "rows": rows,
            "missing": unparsed,
            "fetchedAt": datetime.now(_TZ_CST).isoformat(timespec="seconds")}


def persist_auction_matched(db: Any, date: str, result: dict[str, Any],
                            supplement: dict[str, Any] | None = None) -> dict[str, Any]:
    """终值日档落库（_id=date）。ok 照写（含空档事实）；部分 rows 也写(partial)；
    非 ok 且 0 行不写（不覆盖既有好档）。

    supplement（2026-11-20 用户裁决：腾讯补源）：有 rows 写 supplement_rows/
    supplement_state（单写者=:8001 gate/早盘槽）；补源缺席/失败（no_items/
    out_of_window 等）→ 保留既有 supplement 字段（早盘档不被后续覆写，
    fail-visible：state 只透出不在库）。supplement=None（未启用链）整字段不动。
    开盘价保留：新快照 ≥09:30（priceValid=False，col2=实时价非开盘价）时，既有
    <09:30 快照开盘价逐股保留，不被实时价覆盖缺席。"""
    price_valid = bool(result.get("priceValid", True))
    rows = _matched_terminal_rows(result.get("rows") or {}, price_valid=price_valid)
    state = result.get("state")
    partial = bool(state and state != "ok") or bool(result.get("partial"))
    now = datetime.now(_TZ_CST).isoformat(timespec="seconds")
    doc = {"_id": date, "date": date, "source": "kpl_mbl_postmatch_terminal",
           "mode": result.get("mode") or "direct_fetch",
           "snapshotAt": result.get("snapshotAt"), "priceValid": price_valid,
           "rows": rows, "n_rows": len(rows), "pages": result.get("pages"),
           "day": result.get("day"), "time": result.get("time"),
           "state": state, "partial": partial,
           "truncated": bool(result.get("truncated")),
           "attempts": result.get("attempts") or [],
           "fetchedAt": now, "updatedAt": now}
    old = db[COLLECTION_AUCTION_MATCHED].find_one(
        {"_id": date},
        {"rows": 1, "priceValid": 1, "supplement_rows": 1, "supplement_state": 1,
         "supplementUpdatedAt": 1}) or {}
    if not price_valid:
        # ≥09:30 快照（price_valid=False）col2=实时价非开盘价：旧行 price 恒为
        # 开盘价语义（既往 ≥09:30 写档 price 恒 None），逐股回填防多次晚到
        # 快照连击清盘价；新快照 <09:30 时整档走新 col2，不进本门
        old_rows = old.get("rows") or {}
        for c6, r in rows.items():
            op = _f((old_rows.get(c6) or {}).get("price"))
            if op is not None:
                r["price"] = op
    if supplement is not None:
        doc["supplement_state"] = {k: supplement.get(k)
                                   for k in ("state", "source", "mode", "n_requested",
                                             "n_rows", "missing", "fetchedAt")}
        if supplement.get("rows"):
            doc["supplement_rows"] = supplement["rows"]
            doc["supplementUpdatedAt"] = now
        else:   # 无新补源行 → 保留既有补源行（早盘档不被后续槽覆写）
            if "supplement_rows" in old:
                doc["supplement_rows"] = old["supplement_rows"]
            if "supplementUpdatedAt" in old:
                doc["supplementUpdatedAt"] = old["supplementUpdatedAt"]
    else:   # 未启用补源链 → 整字段原样保留
        for k in ("supplement_rows", "supplement_state", "supplementUpdatedAt"):
            if k in old:
                doc[k] = old[k]
    db[COLLECTION_AUCTION_MATCHED].replace_one({"_id": date}, doc, upsert=True)
    return {"ok": True, "collection": COLLECTION_AUCTION_MATCHED, "n_rows": len(rows),
            "partial": partial, "state": state}


def collect_auction_matched_direct(db: Any, date: str, *,
                                   allow_projection: bool = True,
                                   supplement_enabled: bool = False) -> dict[str, Any]:
    """采集+落库一体（09:26 早盘槽调用；dry-run 由调用方短路）。

    供给顺序（2026-11-20 App 源码定案）：①零外呼投影（raw 冻结快照≥09:25）→
    ②直采 MorningBiddingList 兑底（实时端点，仅返回最近交易日）。
    红线护栏（review B1）：响应 day≠请求日或缺 day 时一律不落库，防当日数据
    错标成历史日污染终值权威档（fail-visible 结构化返回）。
    """
    result: dict[str, Any] | None = None
    if allow_projection:
        result = project_matched_from_mbl_raw(db, date)
        if result is not None and str(result.get("day") or "") != date:
            result = None   # raw 档 day 元数据与请求日不符→不投影，直采兑底
    if result is None:
        result = fetch_auction_matched_list()
        if result.get("state") == "ok":
            now = datetime.now(_TZ_CST)
            result["mode"] = "direct_fetch"
            result["priceValid"] = (now.hour * 60 + now.minute) < 9 * 60 + 30
    return _finalize_matched(db, date, result, supplement_enabled=supplement_enabled)


def _finalize_matched(db: Any, date: str, result: dict[str, Any], *,
                      supplement_enabled: bool = False) -> dict[str, Any]:
    """day 守卫 + 落库（collect/gate 共用单实现；review B1 防错档污染）。

    supplement_enabled 仅由 :8001 gate/早盘槽传 True（腾讯补源两槽预算登记，
    fix-plan §12）；测试/其他路径默认 False=补源整链不启用零外呼。"""
    out = {k: result.get(k) for k in ("state", "n_rows", "pages", "day", "time",
                                      "message", "mode", "snapshotAt")
           if result.get(k) is not None}
    out["attempts"] = result.get("attempts") or []
    out["truncated"] = bool(result.get("truncated"))
    fetched_day = str(result.get("day") or "")
    out["fetchedDay"] = fetched_day or None
    if result.get("state") == "ok" or result.get("rows"):
        if not fetched_day:
            out["state"] = "day_missing"
            out["message"] = "MBL 响应缺 day 元数据，无法核对归属日，不落库（fail-visible）"
        elif fetched_day != date:
            out["state"] = "day_mismatch"
            out["requested"] = date
            out["message"] = "MBL 实时端点仅返回最近交易日数据，请求日≠返回日不落库（防错档污染）"
        else:
            sup = None
            if supplement_enabled:
                sup = supplement_matched_from_tencent(
                    db, date, covered_codes=sorted((result.get("rows") or {}).keys()))
                out["supplement"] = {k: sup.get(k)
                                     for k in ("state", "n_requested", "n_rows", "missing")}
            out["persistState"] = persist_auction_matched(db, date, result,
                                                          supplement=sup)
    return out


def project_matched_from_mbl_frame(db: Any, date: str) -> dict[str, Any] | None:
    """零外呼闸门投影：kpl_mbl_series 撮合后首帧（ts≥09:25:00）→ 终值档候选。

    2026-11-20 任务 A 实测（零新增外呼，既有帧对拍冻结档）：09:25:34 帧
    pct/amount **89/89 逐值吻合** 09:26:20 冻结档（终值在 +34s 已全量可用）；
    09:24:29 帧仍盘前虚拟态（pct 10/62、amount 0/62）→ 只取撮合后帧，不盲猜。
    盘前虚拟态帧判别见 frame_is_premarket_virtual：成交额全 0/缺的帧视同撮合前
    帧，不参与选帧（全部候选均虚拟态 → None，调用方走 raw 投影/直采兜底）。
    帧 rows=raw 数组态 → parse_mbl_rows 具名 → 终值合同；day≠date/无撮合后帧
    → None（调用方直采兜底）。price 仅帧时点<09:30 在场（=开盘价）。
    """
    doc = db[COLLECTION_MBL_SERIES].find_one({"_id": date}) or {}
    best: tuple[Any, dict] | None = None
    for f in doc.get("frames") or []:
        try:
            snap = datetime.fromisoformat(str(f.get("ts")))
        except (TypeError, ValueError):
            continue
        if snap.tzinfo is None:
            snap = snap.replace(tzinfo=_TZ_CST)
        snap = snap.astimezone(_TZ_CST)
        if snap.strftime("%Y-%m-%d") != date:
            continue
        if snap.hour * 3600 + snap.minute * 60 + snap.second < 9 * 3600 + 25 * 60:
            continue   # 撮合前帧=盘前虚拟态，非终值
        if str(f.get("day") or "") != date:
            continue
        if frame_is_premarket_virtual(f.get("rows")):
            continue   # 成交额全 0/缺=数值未翻转，非终值帧
        if best is None or snap > best[0]:
            best = (snap, f)
    if best is None:
        return None
    snap, f = best
    rows = parse_mbl_rows(f.get("rows") or [])
    if not rows:
        return None
    hm = snap.hour * 60 + snap.minute
    iso = snap.isoformat(timespec="seconds")
    return {"state": "ok", "rows": rows, "n_rows": len(rows), "pages": None,
            "day": f.get("day"), "mode": "mbl_series_gate_projection",
            "snapshotAt": iso, "priceValid": hm < 9 * 60 + 30, "truncated": False,
            "attempts": [{"state": "gate_projection", "n_rows": len(rows),
                          "snapshotAt": iso}]}


def collect_auction_matched_gate(db: Any, date: str, *,
                                 supplement_enabled: bool = False) -> dict[str, Any]:
    """09:25:35 闸门槽供给（2026-11-20 任务 A/C：09:25:40 硬闸门前提）。

    ①撮合后帧投影（常态零外呼——archiver 60s 轮询帧实测 09:25:34 终值全量）→
    ②raw 投影/直采兜底（≤1 发，同参数无新源；预算登记 fix-plan §11）。
    """
    result = project_matched_from_mbl_frame(db, date)
    if result is not None:
        return _finalize_matched(db, date, result, supplement_enabled=supplement_enabled)
    return collect_auction_matched_direct(db, date, supplement_enabled=supplement_enabled)


def load_auction_matched(db: Any, date: str) -> dict[str, dict] | None:
    """终值日档读（纯库读）；无档返回 None（调用方 fail-visible 回退应急链）。"""
    doc = db[COLLECTION_AUCTION_MATCHED].find_one({"_id": date})
    if not doc:
        return None
    return doc.get("rows") or {}
