# -*- coding: utf-8 -*-
"""get_mood_lb_strength（连板强度日线序列，App 市场情绪页数据源复刻）——全 mock HTTP。

红线：测试零真实 KPL 请求（_post_form 全 monkeypatch，限速 sleep mock 掉，
凭据注入假值不依赖 .env.local）。合同：POST apphis
a=ChangeStatistics&c=HisHomeDingPan&Index=0&st=1000，响应
{errcode, errmsg, tip, ttag, info:[{Day, strong, df_num, lbgd, ztjs}]}，
info 倒序（最新在前）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.services import kpl_ranking_service as svc  # noqa: E402
from backend.services.kpl_ranking_service import (  # noqa: E402
    KplRankingError,
    get_mood_lb_strength,
    parse_lb_strength_row,
)


@pytest.fixture(autouse=True)
def _no_throttle(monkeypatch):
    monkeypatch.setattr(svc.time, "sleep", lambda s: None)
    monkeypatch.setattr(svc, "_last_request_at", 0.0)
    # 凭据注入假值：测试密闭，不依赖本机 .env.local（缺凭据环境同样全绿）
    monkeypatch.setattr(svc, "KPL_APP_BASE_PARAMS",
                        {"UserID": "u_test", "DeviceID": "d_test", "Token": "t_test"})
    svc._cache.clear()


# 2026-11-26 探针真实样本形态（倒序：最新在前；数值为字符串）
UPSTREAM_INFO = [
    {"strong": "50", "ztjs": "65", "lbgd": "5", "Day": "2026-11-26", "df_num": "9"},
    {"strong": "44", "ztjs": "71", "lbgd": "6", "Day": "2026-11-25", "df_num": "7"},
    {"strong": "30", "ztjs": "52", "lbgd": "4", "Day": "2026-11-24", "df_num": "12"},
]
UPSTREAM_RESP = {"errcode": "0", "errmsg": None, "ttag": 0.05,
                 "tip": "温馨提示：情绪指标过高（75），短期有释放亏钱效应的风险；"
                        "情绪指标过低（25），短线有反弹回暖需求；提示仅供参考",
                 "info": UPSTREAM_INFO}


class TestParseLbStrengthRow:
    def test_int_conversion_and_named_fields(self):
        r = parse_lb_strength_row(UPSTREAM_INFO[0])
        assert r["day"] == "2026-11-26"
        assert r["strong"] == 50
        assert r["df_num"] == 9
        assert r["lbgd"] == 5
        assert r["ztjs"] == 65
        assert r["raw"] == UPSTREAM_INFO[0]          # 原样保留，不丢不猜

    def test_missing_or_unparsable_become_none_not_zero(self):
        r = parse_lb_strength_row({"Day": "2026-11-26", "strong": "abc"})
        assert r["strong"] is None
        assert r["df_num"] is None
        assert r["ztjs"] is None
        assert r["lbgd"] is None


class TestGetMoodLbStrength:
    def test_request_contract(self, monkeypatch):
        seen = {}

        def fake_post(url, params, ua):
            seen.update({"url": url, "params": params, "ua": ua})
            return dict(UPSTREAM_RESP)

        monkeypatch.setattr(svc, "_post_form", fake_post)
        get_mood_lb_strength()
        assert seen["url"] == svc._HOST_HISTORY
        p = seen["params"]
        assert p["a"] == "ChangeStatistics"
        assert p["c"] == "HisHomeDingPan"
        assert p["Index"] == "0"
        assert p["st"] == "1000"                     # st=Config.STAT_SDK_TYPE 反编译实锤
        assert p["UserID"] == "u_test" and p["DeviceID"] == "d_test" and p["Token"] == "t_test"
        # 凭据公共出口只取三键，禁整包覆盖（覆盖会把 a/c 洗成 InfoGet/Theme → 1020）
        assert p["apiv"] == "w48" and p["VerSion"] == "6.3.20.2"

    def test_items_ascending_and_latest(self, monkeypatch):
        monkeypatch.setattr(svc, "_post_form", lambda u, p, ua: dict(UPSTREAM_RESP))
        payload = get_mood_lb_strength()
        assert payload["ok"] is True
        days = [it["day"] for it in payload["items"]]
        assert days == ["2026-11-24", "2026-11-25", "2026-11-26"]   # 上游倒序→正序
        assert payload["latest"]["day"] == "2026-11-26"
        assert payload["latest"]["strong"] == 50
        assert payload["count"] == 3
        assert payload["tip"].startswith("温馨提示")

    def test_limit_slices_most_recent(self, monkeypatch):
        monkeypatch.setattr(svc, "_post_form", lambda u, p, ua: dict(UPSTREAM_RESP))
        payload = get_mood_lb_strength(limit=2)
        assert [it["day"] for it in payload["items"]] == ["2026-11-25", "2026-11-26"]

    def test_ttl_cache_single_upstream_call(self, monkeypatch):
        calls = []

        def fake_post(url, params, ua):
            calls.append(1)
            return dict(UPSTREAM_RESP)

        monkeypatch.setattr(svc, "_post_form", fake_post)
        first = get_mood_lb_strength()
        second = get_mood_lb_strength()
        assert len(calls) == 1
        assert first["items"] == second["items"]

    def test_errcode_nonzero_raises_structured(self, monkeypatch):
        monkeypatch.setattr(svc, "_post_form",
                            lambda u, p, ua: {"errcode": "1020", "errmsg": "参数出错"})
        with pytest.raises(KplRankingError) as ei:
            get_mood_lb_strength()
        assert ei.value.detail["errorCode"] == "1020"

    def test_empty_info_not_cached(self, monkeypatch):
        calls = []

        def fake_post(url, params, ua):
            calls.append(1)
            return {"errcode": "0", "info": []}

        monkeypatch.setattr(svc, "_post_form", fake_post)
        with pytest.raises(KplRankingError) as ei:
            get_mood_lb_strength()
        assert ei.value.reason == "upstream_empty_list"
        assert len(calls) == 1
        # 空序列不进缓存：下轮重试再发上游
        with pytest.raises(KplRankingError):
            get_mood_lb_strength()
        assert len(calls) == 2

    def test_non_dict_rows_skipped(self, monkeypatch):
        resp = {"errcode": "0", "info": UPSTREAM_INFO + ["junk", None]}
        monkeypatch.setattr(svc, "_post_form", lambda u, p, ua: resp)
        payload = get_mood_lb_strength()
        assert payload["count"] == 3
