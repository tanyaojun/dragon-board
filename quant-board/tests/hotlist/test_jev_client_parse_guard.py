# -*- coding: utf-8 -*-
"""parse_jev_response 畸形响应 fail-visible 守卫（2026-11-25 真凶修复，零网络）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.services.jev.jev_client import parse_jev_response


def _env(answers):
    return {"success": True,
            "result": {"state": "Completed",
                       "result": {"answers": answers, "model": "jev-x",
                                  "usage": {"input_tokens": 100, "output_tokens": 10}}}}


KEYS = {"auction_leader_seal_today"}


def test_malformed_answers_list_degraded_not_raise():
    """answers 为 list（上游 transient 畸形）→ degraded malformed_answers，不抛异常。"""
    r = parse_jev_response(_env([{"type": "choice"}]), 5, expected_keys=KEYS)
    assert r["ok"] is False and r["errorCode"] == "malformed_answers"
    assert "list" in r["errorDetail"]


def test_malformed_answer_value_non_dict_degraded():
    """dict 值非 dict（str/None/list）→ degraded，不抛 AttributeError。"""
    for bad in ("high_ge65", None, [0.3, 0.7]):
        r = parse_jev_response(_env({"auction_leader_seal_today": bad}), 5, expected_keys=KEYS)
        assert r["ok"] is False, bad
        assert r["errorCode"] == "malformed_answers"
        assert "auction_leader_seal_today" in r["errorDetail"]


def test_well_formed_answers_still_ok():
    """正常 dict 答案不受守卫影响（回归）。"""
    r = parse_jev_response(_env({"auction_leader_seal_today":
                                 {"type": "choice", "choice": "high_ge65"}}), 5, expected_keys=KEYS)
    assert r["ok"] is True and r["errorCode"] is None


def test_missing_key_still_partial_answers():
    """缺题仍 partial_answers（既有语义不变）。"""
    r = parse_jev_response(_env({"other": {"type": "choice"}}), 5, expected_keys=KEYS)
    assert r["ok"] is False and r["errorCode"] == "partial_answers"


def test_malformed_envelope_non_dict_degraded():
    """envelope/result/inner 非 dict → degraded，不抛（容器守卫）。"""
    for env in ([], "x", None, {"result": []}, {"result": {"result": []}}):
        r = parse_jev_response(env, 5, expected_keys=KEYS)
        assert r["ok"] is False


def test_score_legend_non_container_skipped():
    """score 题 legend 非容器（int/str）→ 分数缺席不崩（len 守卫）。"""
    a = {"q": {"type": "score", "score": 2, "legend": 5}}
    r = parse_jev_response(_env(a), 5, expected_keys={"q"})
    assert r["ok"] is True and r["scores"] == {}
