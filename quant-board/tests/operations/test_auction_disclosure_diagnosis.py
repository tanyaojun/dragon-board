# -*- coding: utf-8 -*-
"""竞价披露字段校准诊断测试（2026-11-21 用户裁决批次 3，后续项 2+3，只读不改判据）。

真伪例分组（sealedT True=回封真例/False=伪例/None=absent 排除）+ 分位数对照 +
样本不足「待积累」不硬定阈值（红线 9）+ open_check×结局校准矩阵；
derive/outcome/open_check 全 fake（零真实 jev 零网络，红线 7）；
空态/正常态两分支断言。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

_spec = importlib.util.spec_from_file_location(
    "_auction_label_harness", Path(__file__).with_name("test_auction_leader_label.py"))
_T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_T)

from backend.operations import auction_disclosure_diagnosis as D

DATE = "2026-11-20"


def _seed_rows(db, spec):
    """spec = {code: {fields}}；pctTailDelta 在场行才进 derive mock 宇宙。"""
    monkey_rows = {c: {**f, "pctTailDelta": f.get("pctTailDelta", 1.0)}
                   for c, f in spec.items()}
    patcher = pytest.MonkeyPatch()
    patcher.setattr("backend.operations.auction_disclosure_diagnosis."
                    "derive_trial_rows_from_series", lambda db_, d: (monkey_rows, {}))
    return patcher


def _seed_outcome(db, spec):
    col = db["hotlist_jev_auction_outcome"]
    for code, sealed in spec.items():
        col.docs[f"{DATE}:{code}"] = {"_id": f"{DATE}:{code}", "date": DATE,
                                      "code": code, "sealedT": sealed}


def _seed_open_check(db, spec):
    col = db["hotlist_jev_auction_open_check"]
    for code, concl in spec.items():
        col.docs[f"{DATE}:{code}"] = {"_id": f"{DATE}:{code}", "date": DATE,
                                      "code": code, "docKind": "observation",
                                      "conclusion": concl}


def test_normal_branch_grouping_and_quantiles():
    """正常态：真/伪例分组分位数对照；absent 排除不入组但计数。"""
    db = _T.FakeDb()
    p = _seed_rows(db, {
        "002771": {"zlMaxDrawdown": 10.0, "amtTail": 3e7, "zlTailGain": 2e7,
                   "jj_turnover": 5.0, "circulated_value": 1e9, "last_amount": 2e8},
        "600156": {"zlMaxDrawdown": 90.0, "amtTail": None, "zlTailGain": None,
                   "jj_turnover": None, "circulated_value": 1e9, "last_amount": 1e7},
        "603324": {"zlMaxDrawdown": 40.0},
        "600001": {"zlMaxDrawdown": 50.0},
        "600002": {"zlMaxDrawdown": 60.0},
        "600003": {"zlMaxDrawdown": 70.0}})
    _seed_outcome(db, {"002771": True, "600156": False, "603324": True,
                       "600001": True, "600002": True, "600003": False})
    try:
        rep = D.diagnose(db, DATE)
    finally:
        p.undo()
    assert rep["sealedState"] == {"true": 4, "false": 2, "absent": 0,
                                  "no_outcome": 0}
    g = rep["groups"]["mdd"]
    assert len(g["true"]) == 4 and len(g["false"]) == 2
    # 伪例 n=2 <3 → 全字段待积累（红线 9 不硬定阈值）
    assert rep["insufficient"] == ["mdd", "pctTail", "wash", "jjTurnover", "thin"]
    md = D.render_markdown(rep)
    assert "待积累（红线 9）" in md
    # washRatio 与 strength roster 同式：amtTail/zlTailGain（002771=1.5）
    assert any(abs(v - 1.5) < 1e-9 for v in
               D._quantiles(rep["groups"]["wash"]["true"]).values() if v)


def test_wash_ratio_formula_matches_strength_roster():
    db = _T.FakeDb()
    p = _seed_rows(db, {"002771": {"amtTail": 3e7, "zlTailGain": 2e7}})
    _seed_outcome(db, {"002771": True})
    try:
        rep = D.diagnose(db, DATE)
    finally:
        p.undo()
    assert rep["groups"]["wash"]["true"] == [1.5]


def test_empty_branch_absent_outcome_no_fake():
    """空态：无 outcome 档 → no_outcome 计数、分组空、矩阵 no_outcome 列。"""
    db = _T.FakeDb()
    p = _seed_rows(db, {"002771": {"zlMaxDrawdown": 10.0}})
    try:
        rep = D.diagnose(db, DATE)
    finally:
        p.undo()
    assert rep["sealedState"]["no_outcome"] == 1
    assert rep["groups"]["mdd"] == {"true": [], "false": []}
    assert "n=0" in D.render_markdown(rep)


def test_open_check_outcome_calibration_matrix():
    """open_check confirmed/unconfirmed/absent × sealedT 校准矩阵计数。"""
    db = _T.FakeDb()
    p = _seed_rows(db, {
        "002771": {"zlMaxDrawdown": 1.0}, "600156": {"zlMaxDrawdown": 1.0},
        "603324": {"zlMaxDrawdown": 1.0}, "600520": {"zlMaxDrawdown": 1.0}})
    _seed_outcome(db, {"002771": True, "600156": False,
                       "603324": None, "600520": True})
    _seed_open_check(db, {"002771": "confirmed", "600156": "unconfirmed",
                          "603324": "confirmed", "600520": "absent"})
    try:
        rep = D.diagnose(db, DATE)
    finally:
        p.undo()
    m = rep["ocMatrix"]
    assert m["confirmed"]["sealed"] == 1          # 002771 confirmed→回封
    assert m["unconfirmed"]["unsealed"] == 1      # 600156 unconfirmed→未回封
    assert m["confirmed"]["absent"] == 1          # 603324 sealedT=None
    assert m["absent"]["sealed"] == 1
    md = D.render_markdown(rep)
    assert "| confirmed | 1 | 0 | 1 | 0 |" in md


def test_sufficient_sample_no_pending_note():
    """样本足（双侧 ≥3）→ 无待积累注记（阈值再议材料可直接引用）。"""
    db = _T.FakeDb()
    p = _seed_rows(db, {f"{600000 + i}": {"zlMaxDrawdown": float(i)}
                        for i in range(6)})
    _seed_outcome(db, {f"{600000 + i}": (i < 3) for i in range(6)})
    try:
        rep = D.diagnose(db, DATE)
    finally:
        p.undo()
    assert rep["insufficient"] == ["wash", "jjTurnover", "thin"], \
        "mdd/pctTail 足样；未种字段组仍待积累"
    md = D.render_markdown(rep)
    assert md.count("待积累（红线 9）") == 3
