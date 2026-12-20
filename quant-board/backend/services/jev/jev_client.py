# -*- coding: utf-8 -*-
"""jev 统一端点客户端：POST /accounts/{acc}/ai/run，input 包裹，envelope 解析。

通道事实与 fail-visible 约定见
quant-board/docs/hotlist-jev/hotlist-jev-sentiment-design.md §10/§12/§8：
非 Completed/缺 answers/答案缺题 一律 degraded，不伪造默认档位。

2026-10-05 批次A（解析层加固，审查 .tmp/jev-limitup-audit.md C2/I1/I2）：
- call_jev 捕获面补齐 json.JSONDecodeError / http.client.HTTPException
  （此前 HTML 错误页/截断流会带异常炸穿 run，与 fail-visible 注释相反）；
- parse_jev_response 增加可选 expected_keys：Completed 但缺题 → degraded/partial_answers，
  已答部分随 answers 保留（调用方幂等集合不得视为已完成，下轮重跑补齐）；
- score 题缺 legend/缺 score 不再产出负数或 KeyError，分数如实缺席（fail-visible）。
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import ssl
import time
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)


# CF 账户 ID 单一来源（2026-10-05 M2：此前字面量散落 4 处；仍可用 JEV_CF_ACCOUNT 覆盖）
DEFAULT_ACCOUNT_ID = "921cf15176f84c90ea49865334af32c6"

# 瞬时失败重试退避（秒）：2026-10-09 实测上游间歇性执行故障（500/2002）存在亚分钟级
# 抖动（同载荷 9 秒内 ✅→❌→✅），秒级重试可接住翻转窗口；重试仅消耗失败请求（0 token，零计费）。
# 2026-10-19 加长尾（2s/5s/15s/30s，共 5 次尝试）：连板情绪 10-19 日判定因网络层
# TLS 重置（`[SSL: UNEXPECTED_EOF_WHILE_READING]`，usage={} 即 0 token）在旧的 3 次尝试
# （2s/5s 间距过近，落在同一抖动窗内）未恢复而 degraded；实测对 api.typesafe.ai 连续
# 连接约 2-5 成失败、间隔 15s 后失败率明显回落，故退避尾部拉长到 30s。
# 全部失败仍返回最后一次 failure envelope（fail-visible，绝不伪造成功）。
# 尝试次数 = len(JEV_RETRY_DELAYS) + 1（首试 + 4 段退避，共 5 次）。
JEV_RETRY_DELAYS: tuple[float, ...] = (2.0, 5.0, 15.0, 30.0)

# 建连期 TLS EOF（对端在握手阶段关闭连接）的档内重连：此时请求尚未写出——不消耗 token、亚秒即败，
# 重连不占上列退避档的尝试次数。链路整体不可用时仍由退避档与调用方的通道中止兜底。
JEV_CONNECT_TRIES = 4
JEV_CONNECT_RETRY_DELAY = 0.5


def _envelope_completed(envelope: dict) -> bool:
    """envelope 是否已拿到 Completed 结果（决定是否继续重试）。"""
    return bool(envelope.get("success")) and (
        (envelope.get("result") or {}).get("state") == "Completed"
    )


# CF 通道显式系统代理链 opener（getproxies：环境变量 + Windows 注册表）：进程内
# 其余模块可能 install_opener 挂全局无代理 opener（行情国内源直连纪律），CF 域
# 不随该安装直连，保持系统代理出口。测试禁真调 CF 由 conftest 护栏对本 opener
# 单独拦截（与模块级 urlopen 护栏并行）。
_CF_OPENER = urllib.request.build_opener()


def _is_connect_eof(exc: BaseException) -> bool:
    """握手阶段 EOF。urllib 只把 request() 内（建连/隧道/握手/写请求）的 OSError 包成 URLError；
    实践中 SSLEOFError 来自握手阶段对端关闭连接，此时请求尚未写出；请求完整写出后的失败
    发生在读响应阶段、异常原样抛出（不包成 URLError）——故 URLError(SSLEOFError) 时重连
    不会重复提交。"""
    return isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, ssl.SSLEOFError)


def _open_with_connect_retry(opener, req, timeout):
    """opener.open；握手阶段 EOF 档内重连（至多 JEV_CONNECT_TRIES 次建连），其余异常原样抛出。"""
    for attempt in range(1, JEV_CONNECT_TRIES + 1):
        try:
            return opener.open(req, timeout=timeout)
        except urllib.error.URLError as exc:
            if attempt == JEV_CONNECT_TRIES or not _is_connect_eof(exc):
                raise
            logger.warning("jev 通道 TLS 握手中断，档内重连（第 %d/%d 次）",
                           attempt, JEV_CONNECT_TRIES - 1)
            time.sleep(JEV_CONNECT_RETRY_DELAY)


def _call_primary(account_id: str, api_token: str, state: dict, questions: dict,
                  model: str = "typesafe/jev", timeout: int = 60) -> tuple[dict, int]:
    """单次 CF ai/run 调用；网络层/非法响应体不拋异常，返回 failure envelope（fail-visible）。"""
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run"
    body = json.dumps({"model": model, "input": {"state": state, "questions": questions}}).encode()
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Authorization", f"Bearer {api_token}")
    req.add_header("Content-Type", "application/json")
    t0 = time.time()
    try:
        with _open_with_connect_retry(_CF_OPENER, req, timeout) as r:
            return json.loads(r.read()), int((time.time() - t0) * 1000)
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode()[:300]
        except Exception:
            detail = f"HTTP {e.code}"
        return {"success": False, "errors": [{"message": detail}]}, int((time.time() - t0) * 1000)
    except (urllib.error.URLError, TimeoutError, OSError,
            http.client.HTTPException, json.JSONDecodeError) as e:
        # 网络层（读超时/连接重置等）与非法响应体（HTML 错误页/截断流）：degraded 返回，不炸 run（fail-visible）
        return {"success": False,
                "errors": [{"message": f"network: {type(e).__name__}: {str(e)[:200]}"}]}, int((time.time() - t0) * 1000)


def _with_retry(attempt) -> tuple[dict, int]:
    """共享重试：未拿到 Completed 时按 JEV_RETRY_DELAYS 退避重试（默认首试+2 次）。"""
    envelope, latency_ms = attempt()
    for delay in JEV_RETRY_DELAYS:
        if _envelope_completed(envelope):
            return envelope, latency_ms
        time.sleep(delay)
        envelope, latency_ms = attempt()
    return envelope, latency_ms


def call_jev(account_id: str, api_token: str, state: dict, questions: dict,
             model: str = "typesafe/jev", timeout: int = 60) -> tuple[dict, int]:
    """CF 网关通道 ai/run；未拿到 Completed 时按 JEV_RETRY_DELAYS 退避重试。"""
    return _with_retry(lambda: _call_primary(account_id, api_token, state, questions, model, timeout))


# ── 官方直连通道（api.typesafe.ai；2026-10-09 CF 上游故障期间接入）──
# 请求体扁平（state/model/questions 顶层），响应亦扁平；统一适配成 CF envelope，
# parse_jev_response 下游零改动。451 地区封锁需经代理（JEV_TYPESAFE_PROXY）。
TYPESAFE_API_URL = "https://api.typesafe.ai/v1/systemone"


def _typesafe_to_envelope(resp: dict) -> dict:
    """官方扁平响应 → CF envelope（result.state=Completed + result.result）。"""
    return {"success": True,
            "result": {"state": "Completed",
                       "result": {"model": resp.get("model"), "answers": resp.get("answers"),
                                  "usage": resp.get("usage")}}}


def _call_typesafe_primary(api_token: str, state, questions: dict,
                           model: str = "jev-latest", timeout: int = 60,
                           proxy: str | None = None) -> tuple[dict, int]:
    """单次官方直连；网络层/HTTP 错误不抛异常，返回 failure envelope（fail-visible）。"""
    body = json.dumps({"state": state, "model": model, "questions": questions}).encode()
    req = urllib.request.Request(TYPESAFE_API_URL, data=body, method="POST")
    req.add_header("Authorization", f"Bearer {api_token}")
    req.add_header("Content-Type", "application/json")
    opener = (urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
              if proxy else urllib.request.build_opener())
    t0 = time.time()
    try:
        with _open_with_connect_retry(opener, req, timeout) as r:
            return _typesafe_to_envelope(json.loads(r.read())), int((time.time() - t0) * 1000)
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode()[:300]
        except Exception:
            detail = f"HTTP {e.code}"
        return {"success": False,
                "errors": [{"message": detail, "code": e.code}]}, int((time.time() - t0) * 1000)
    except (urllib.error.URLError, TimeoutError, OSError,
            http.client.HTTPException, json.JSONDecodeError) as e:
        return {"success": False,
                "errors": [{"message": f"network: {type(e).__name__}: {str(e)[:200]}"}]}, int((time.time() - t0) * 1000)


def call_jev_typesafe(api_token: str, state, questions: dict,
                      model: str = "jev-latest", timeout: int = 60,
                      proxy: str | None = None) -> tuple[dict, int]:
    """官方直连通道；同套退避重试。"""
    return _with_retry(lambda: _call_typesafe_primary(api_token, state, questions, model, timeout, proxy))


def dispatch_jev_call(state: dict, questions: dict, *, cf_account: str | None = None,
                      cf_token: str | None = None, timeout: int = 60) -> tuple[dict, int]:
    """通道选择单一事实源（2026-10-31）：

    JEV_TYPESAFE_KEY 存在 → 官方直连（api.typesafe.ai；451 地区封锁需经
    JEV_TYPESAFE_PROXY 代理，默认 model=jev-latest）；
    否则 → CF 网关（api.cloudflare.com ai/run，model=typesafe/jev）。

    两条通道返回同形状 envelope，parse_jev_response 下游零改动。
    cf_account/cf_token 缺省时从环境读取（调用方需已确保 .env.local 入 environ；
    实测 2026-10-31：CF 网关上游对部分区域返回 "Model unavailable in this
    region"，生产必须优先走 typesafe 直连，勿再直写 call_jev）。
    sentiment_compute._dispatch_jev 为历史等价实现（含 enabled 门），暂保留。
    """
    ts_key = os.environ.get("JEV_TYPESAFE_KEY", "").strip()
    if ts_key:
        proxy = os.environ.get("JEV_TYPESAFE_PROXY", "").strip() or None
        return call_jev_typesafe(ts_key, state=state, questions=questions,
                                 model="jev-latest", timeout=timeout, proxy=proxy)
    account = (cf_account or os.environ.get("JEV_CF_ACCOUNT") or "").strip() or DEFAULT_ACCOUNT_ID
    token = (cf_token or os.environ.get("JEV_CF_TOKEN") or "").strip()
    return call_jev(account, token, state=state, questions=questions,
                    model="typesafe/jev", timeout=timeout)


def parse_jev_response(envelope: dict, latency_ms: int,
                       expected_keys: set[str] | None = None) -> dict:
    """envelope → 解析结果。expected_keys 给出时做缺题校验（partial_answers=degraded）。"""
    # 容器守卫：envelope/result/inner 非 dict 时 .get 会抛——畸形响应归 degraded，不崩。
    if not isinstance(envelope, dict):
        return {"ok": False, "errorCode": "malformed_envelope",
                "errorDetail": f"envelope type={type(envelope).__name__}", "latencyMs": latency_ms}
    result = envelope.get("result")
    result = result if isinstance(result, dict) else {}
    inner = result.get("result")
    inner = inner if isinstance(inner, dict) else {}
    state = result.get("state")
    # usage 未知 ≠ 零 usage：网关侧成功（模型已执行）但结果体无 usage 键（CF 通道
    # 原样透传的 envelope 缺该键；官方直连适配层恒写 usage 键）→ 计费与否不可考，
    # 打 usageUnknown 标记供调用方跳过重投，不把未知当 0
    usage_unknown = bool(envelope.get("success")) and "usage" not in inner
    if state != "Completed" or not inner.get("answers"):
        errs = envelope.get("errors") or []
        out = {"ok": False, "errorCode": "http_error" if errs else "not_completed",
               "errorDetail": str(errs)[:300] if errs else f"state={state}",
               "latencyMs": latency_ms}
        if usage_unknown:
            out["usageUnknown"] = True
        return out
    answers = inner["answers"]
    # 畸形响应：answers 非 dict（list）或 dict 值非 dict（str/None/list）→ degraded
    # malformed_answers（原始 answers 随档落库审计），不崩不静默；与 score 非数/
    # legend 缺失守卫同构。
    if not isinstance(answers, dict):
        out = {"ok": False, "errorCode": "malformed_answers",
               "errorDetail": f"answers type={type(answers).__name__}",
               "model": inner.get("model"), "answers": answers, "scores": {},
               "usage": inner.get("usage") or {}, "latencyMs": latency_ms}
        if usage_unknown:
            out["usageUnknown"] = True
        return out
    bad_keys = sorted(k for k, v in answers.items() if not isinstance(v, dict))
    scores: dict[str, float] = {}
    for k, a in answers.items():
        if not isinstance(a, dict) or a.get("type") != "score":
            continue
        score, legend = a.get("score"), a.get("legend") or {}
        if not isinstance(legend, (dict, list)):
            continue   # legend 非容器（int/str 等）→ len 崩/垃圾分，分数如实缺席
        denom = len(legend) - 1
        # legend 缺失/单档（分母<=0）或 score 非数：分数如实缺席，不产出负数/不崩（fail-visible）
        if not isinstance(score, (int, float)) or isinstance(score, bool) or denom <= 0:
            continue
        scores[k] = round(score / denom * 100, 1)
    base = {"model": inner.get("model"), "answers": answers, "scores": scores,
            "usage": inner.get("usage") or {}, "latencyMs": latency_ms}
    if usage_unknown:
        base["usageUnknown"] = True
    missing = sorted(set(expected_keys or ()) - {str(k) for k in answers})
    if missing or bad_keys:
        detail = (f"missing answers: {','.join(missing)}" if missing else "")
        if bad_keys:
            detail += ("; " if detail else "") + f"non-dict answer values: {','.join(bad_keys)}"
        return {"ok": False,
                "errorCode": "partial_answers" if missing else "malformed_answers",
                "errorDetail": detail, **base}
    return {"ok": True, **base, "errorCode": None, "errorDetail": None}
