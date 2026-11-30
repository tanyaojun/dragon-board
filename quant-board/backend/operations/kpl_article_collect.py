# -*- coding: utf-8 -*-
"""KPL 文章栏目采集编排（【盘前机会早知道】；竞价链盘前催化第 3 源，只供 09:26 晨间窗）。

流程：短路（当日 meta.state=ok 在库 → 零 HTTP）→ 预算护栏（`kpl_article_calls`，
`KPL_ARTICLE_DAILY_CALL_BUDGET` 默认 8）→ 栏目发现（GetList 按栏目名精确定位，App
打开页面即拉列表同款）→ 栏目文章列表（GetInfo ColumnID）→ 窗内未入库条目逐篇正文
（ForumsMsgJX/GetInfo，在库去重 + 单次尝试上限）→ 幂等落库 → meta 覆盖档。

fail-visible（AGENTS §1.2-9/§4.0）：
- 栏目缺失/列表失败/正文逐篇失败/窗内覆盖不全 → meta failed 结构化留痕，下一尝试槽
  拾取（在库去重天然幂等）；逐篇失败不连带其余条目；
- 每次 HTTP（首发与退避重试）前预算准入：总调用 ≤ 预算，超出即停不重试；
- 无 socket、无推送面、无轮询风暴（两尝试槽 08:50/09:10；早刊 07:31 发布，首槽即覆盖）；
- 采集与打标解耦：任何失败绝不阻塞 09:26 打标（digest 读窗口，缺档=articleState 披露）；
- App 同页面的 AddReadCount/ArtXT ReaderCount/AddVote/AddShare 写副作用接口不调用。

CLI：
  python -m backend.operations.kpl_article_collect --date 2026-11-30 [--dry-run]

`--dry-run` 完全只读（不写业务库、不写预算计数、不落 meta/articles，只打印统计）。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import threading
import time
from datetime import datetime
from typing import Any, Callable

from backend.operations import kpl_article_fetch as F
from backend.operations import kpl_article_store as S
from backend.operations.jiuyan_theme_collect import THEME_COLLECT_RESULT_MARKER

logger = logging.getLogger(__name__)

SOURCE = "kpl_article"
DEFAULT_DAILY_CALL_BUDGET = 8
DETAILS_PER_ATTEMPT = 3
RETRY_SLEEP_SECONDS = 60.0
# 总时限：必须 < schedule._KPL_ARTICLE_COLLECT_TIMEOUT_SECONDS=300，保证 collect_once
# 在被子进程超时杀死前自行收尾落 meta（ths_flash 2026-11-21 事故同款防线）。
COLLECT_DEADLINE_SECONDS = 240.0
# 单发 HTTP 硬帽：requests/urlopen 超时是读级超时，慢响应可挂起；daemon 线程 join 截断。
FETCH_ATTEMPT_CAP_SECONDS = 45.0


def daily_call_budget() -> int:
    try:
        return max(1, int(os.environ.get("KPL_ARTICLE_DAILY_CALL_BUDGET",
                                         DEFAULT_DAILY_CALL_BUDGET)))
    except ValueError:
        return DEFAULT_DAILY_CALL_BUDGET


def article_enabled() -> bool:
    """栏目采集开关（默认开；`KPL_ARTICLE_COLLECT_ENABLED=0` 关闭）。"""
    return os.environ.get("KPL_ARTICLE_COLLECT_ENABLED", "1") != "0"


def _fetch_attempt(fn: Callable[[], dict], cap: float) -> dict:
    """单发 HTTP 硬帽截断：超时返回结构化失败，不拖死整轮。"""
    box: dict = {}

    def _run() -> None:
        try:
            box["res"] = fn()
        except Exception as exc:  # noqa: BLE001 — 网络异常结构化，不伪造
            box["res"] = {"ok": False, "error": f"kpl_article: {type(exc).__name__}: {exc}"}

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(max(0.0, cap))
    if t.is_alive():
        return {"ok": False, "error": "kpl_article: attempt_timeout"}
    return box.get("res") or {"ok": False, "error": "kpl_article: attempt_no_result"}


def _call_with_backoff(fn: Callable[[], dict], db: Any, fetch_date: str, *, budget: int,
                       dry_run: bool, deadline: float | None, what: str) -> dict:
    """单步拉取 + 失败 60s 退避重试一次（有限次，红线 9）+ 总时限守卫。

    每次 HTTP（首发与退避重试）前预算准入：超出即不发起/不重试。fetch/预算/时限
    出口都回到 collect_once 落 meta（fail-visible）。
    """
    def _remaining() -> float:
        return (deadline - time.monotonic()) if deadline is not None else float("inf")

    if _remaining() <= 0:
        return {"ok": False, "error": "deadline_exceeded"}
    if not dry_run and S.calls_recorded(db, fetch_date) >= budget:
        return {"ok": False, "error": "budget_exhausted"}
    if not dry_run:
        S.record_api_calls(db, fetch_date, 1)
    res = _fetch_attempt(fn, min(FETCH_ATTEMPT_CAP_SECONDS, _remaining()))
    if not res.get("ok"):
        if _remaining() <= RETRY_SLEEP_SECONDS + 1.0:
            logger.warning("kpl_article %s 失败（%s），剩余时限不足，不重试",
                           what, res.get("error"))
            return res
        logger.warning("kpl_article %s 失败（%s），%.0fs 后重试一次", what,
                       res.get("error"), RETRY_SLEEP_SECONDS)
        time.sleep(RETRY_SLEEP_SECONDS)
        if _remaining() <= 0:
            return {"ok": False, "error": "deadline_exceeded"}
        if not dry_run and S.calls_recorded(db, fetch_date) >= budget:
            logger.warning("kpl_article 预算耗尽，放弃重试 %s", what)
            return {"ok": False, "error": "budget_exhausted"}
        if not dry_run:
            S.record_api_calls(db, fetch_date, 1)
        res = _fetch_attempt(fn, min(FETCH_ATTEMPT_CAP_SECONDS, _remaining()))
    return res


def collect_once(*, db: Any = None, fetch_date: str | None = None,
                 dry_run: bool = False, budget: int | None = None) -> dict:
    """栏目采集 + 落库。返回结构化统计；失败进 `degraded`/meta 覆盖档（不抛出）。"""
    fetch_date = fetch_date or datetime.now().strftime("%Y-%m-%d")
    if db is None:
        from backend.data.repositories.repository_factory import get_runtime_mongodb_database
        db = get_runtime_mongodb_database()
    result: dict[str, Any] = {"ok": True, "fetchDate": fetch_date, "source": SOURCE,
                              "skippedByBudget": [], "degraded": []}
    if not article_enabled():
        return {**result, "skipped": True, "reason": "disabled"}
    budget = daily_call_budget() if budget is None else int(budget)
    used = S.calls_recorded(db, fetch_date)
    result["callsUsedToday"] = used
    result["budget"] = budget
    meta = S.get_meta(db, date=fetch_date) or {}
    if str(meta.get("state") or "") == "ok":
        return {**result, "skipped": True, "reason": "already_covered",
                "listed": meta.get("listed"), "written": meta.get("written")}
    if used >= budget:
        if not dry_run:
            prev = S.get_meta(db, date=fetch_date) or {}
            S.save_meta(db, fetch_date=fetch_date, state="failed",
                        listed=int(prev.get("listed") or 0),
                        fetched=int(prev.get("fetched") or 0),
                        written=int(prev.get("written") or 0),
                        skipped=int(prev.get("skippedExisting") or 0),
                        item_errors=int(prev.get("itemErrors") or 0),
                        error="budget_exhausted")
        return {**result, "ok": False,
                "error": {"code": "budget_exhausted",
                          "message": f"当日已用 {used} ≥ 预算 {budget}"},
                "skippedByBudget": [SOURCE]}

    deadline = time.monotonic() + COLLECT_DEADLINE_SECONDS
    start_epoch, end_epoch = S.article_window_epochs(fetch_date)
    written = skipped_existing = fetched_n = item_errors = 0
    column: dict | None = None
    listed_n = in_window_n = 0
    coverage_complete = False
    error: str | None = None
    try:
        # 1) 栏目发现（App 打开文章页即拉列表；按栏目名精确定位，不硬编码 ID）
        res = _call_with_backoff(lambda: F.fetch_column_list(), db, fetch_date,
                                 budget=budget, dry_run=dry_run, deadline=deadline,
                                 what="column_list")
        parsed = None
        if res.get("ok"):
            try:
                parsed = F.parse_column_list(res.get("payload") or {})
            except Exception as exc:  # noqa: BLE001 — 解析异常结构化
                parsed = {"ok": False,
                          "error": f"parse_column_list: {type(exc).__name__}: {exc}"}
        if not res.get("ok") or not (parsed and parsed.get("ok")):
            error = str(res.get("error") or (parsed or {}).get("error")
                        or "column_list_failed")
        else:
            column = F.find_target_column(parsed["columns"])
            if column is None:
                names = [c.get("name") for c in parsed["columns"]]
                error = f"column_not_found:{F.TARGET_COLUMN_NAME} observed={names}"
            else:
                # 2) 栏目文章列表
                res2 = _call_with_backoff(
                    lambda: F.fetch_column_articles(column["id"]), db, fetch_date,
                    budget=budget, dry_run=dry_run, deadline=deadline,
                    what="column_articles")
                parsed2 = None
                if res2.get("ok"):
                    try:
                        parsed2 = F.parse_column_articles(res2.get("payload") or {})
                    except Exception as exc:  # noqa: BLE001
                        parsed2 = {"ok": False,
                                   "error": f"parse_column_articles: "
                                            f"{type(exc).__name__}: {exc}"}
                if not res2.get("ok") or not (parsed2 and parsed2.get("ok")):
                    error = str(res2.get("error") or (parsed2 or {}).get("error")
                                or "column_articles_failed")
                else:
                    listed_n = len(parsed2["items"])
                    # 窗内未入库条目（在库去重，正文不再拉）：单次尝试限量，余量下槽拾取
                    targets = []
                    for it in parsed2["items"]:
                        if not (start_epoch <= it["createTime"] < end_epoch):
                            continue
                        in_window_n += 1
                        if not dry_run and S.article_exists(db, msg_id=it["msgId"],
                                                            ctime_date=it["ctimeDate"]):
                            continue
                        targets.append(it)
                    covered_existing = in_window_n - len(targets)
                    targets = targets[:DETAILS_PER_ATTEMPT]
                    # 3) 逐篇正文（单篇失败不连带；身份字段以列表行为准——列表行已过
                    # 窗口校验，详情 Msg 缺 CreateTime 时不得让条目落不了库还计成已覆盖）
                    for it in targets:
                        res3 = _call_with_backoff(
                            (lambda mid=it["msgId"]: F.fetch_article_detail(mid)),
                            db, fetch_date, budget=budget, dry_run=dry_run,
                            deadline=deadline, what=f"detail:{it['msgId']}")
                        art = None
                        if res3.get("ok"):
                            try:
                                art = F.parse_article_detail(res3.get("payload") or {})
                            except Exception as exc:  # noqa: BLE001
                                logger.warning("kpl_article detail 解析异常 msg=%s: %s",
                                               it["msgId"], exc)
                                art = {"ok": False}
                        if res3.get("ok") and art and art.get("ok") and art.get("article"):
                            fetched_n += 1
                            doc = {**art["article"], "msgId": it["msgId"],
                                   "createTime": it["createTime"],
                                   "ctimeDate": it["ctimeDate"],
                                   "ctimeHHMM": it["ctimeHHMM"],
                                   "columnId": column["id"],
                                   "columnName": column["name"]}
                            if not dry_run:
                                saved = S.save_articles(db, fetch_date=fetch_date,
                                                        items=[doc])
                                written += saved.get("written") or 0
                                skipped_existing += saved.get("skippedExisting") or 0
                            else:
                                written += 1
                        else:
                            err_txt = str(res3.get("error") or "parse_failed")
                            if err_txt in ("budget_exhausted", "deadline_exceeded"):
                                # 预算/时限中断：后续条目同样发不了，非条目自身失败，
                                # 不计 itemErrors（语义分流，fail-visible 照常 failed）
                                if error is None:
                                    error = f"detail_stopped:{err_txt} at msg={it['msgId']}"
                                break
                            item_errors += 1
                            logger.warning("kpl_article detail 失败 msg=%s（%s）",
                                           it["msgId"], err_txt)
                    covered = covered_existing + fetched_n
                    coverage_complete = (in_window_n == 0 or covered >= in_window_n) \
                        and item_errors == 0
                    if not coverage_complete and error is None:
                        error = (f"coverage_incomplete: window={in_window_n} "
                                 f"covered={covered} itemErrors={item_errors}")
    except Exception as exc:  # noqa: BLE001 — 意外异常（畸形载荷/DB 写失败等）也走
        # failed 出口落 meta（ths_flash 评审 P2-1 同款），不让 meta 永缺；DB 本身
        # 不可用时 save_meta 同样失败，属固有边界。
        error = f"{type(exc).__name__}: {exc}"
        logger.exception("kpl_article 采集意外异常（date=%s）", fetch_date)
    state = "ok" if coverage_complete and error is None else "failed"
    if not dry_run:
        S.save_meta(db, fetch_date=fetch_date, state=state, listed=listed_n,
                    fetched=fetched_n, written=written, skipped=skipped_existing,
                    item_errors=item_errors, error=error)
    result.update({"state": state, "column": column, "listed": listed_n,
                   "inWindow": in_window_n, "fetched": fetched_n, "written": written,
                   "skippedExisting": skipped_existing, "itemErrors": item_errors,
                   "callsUsedToday": used if dry_run else S.calls_recorded(db, fetch_date)})
    if state != "ok":
        return {**result, "ok": False, "degraded": [f"{SOURCE}:failed"],
                "error": {"code": "kpl_article_failed", "message": (error or "")[:200]}}
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="KPL 文章栏目采集（盘前机会早知道，只供 09:26 竞价链晨间窗）")
    ap.add_argument("--date", default=None, help="采集日（默认今天，YYYY-MM-DD）")
    ap.add_argument("--dry-run", action="store_true",
                    help="完全只读：不写业务库/计数/meta，只打印统计")
    ap.add_argument("--budget", type=int, default=None,
                    help=f"当日调用预算（缺省 env/常量={DEFAULT_DAILY_CALL_BUDGET}）")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    result = collect_once(fetch_date=args.date, dry_run=args.dry_run, budget=args.budget)
    print(THEME_COLLECT_RESULT_MARKER + json.dumps(result, ensure_ascii=False, default=str))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
