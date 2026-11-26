# -*- coding: utf-8 -*-
"""jiuyan_industry_root（产业树一级→粗桶对照层）单元测试（全 fake，零真库零网络）。

覆盖：①同义归一投票合并（医药医疗→医疗医药）；②阈值 0.40 自动落库/manual 不动；
③低置信 unmapped 披露；④manual_set 词表校验与覆盖优先；⑤root_index 读异常结构化。
"""
from __future__ import annotations

import pytest

from backend.services.jev import jiuyan_industry_root as mir


class FakeCol:
    def __init__(self, docs=None):
        self.docs = list(docs or [])

    def find(self, q=None, proj=None):
        return [dict(d) for d in self.docs]

    def find_one(self, q):
        for d in self.docs:
            if all(d.get(k) == v for k, v in (q or {}).items()):
                return dict(d)
        return None

    def replace_one(self, q, doc, upsert=False):
        for i, d in enumerate(self.docs):
            if all(d.get(k) == v for k, v in q.items()):
                self.docs[i] = dict(doc)
                return
        self.docs.append(dict(doc))

    def delete_one(self, q):
        self.docs = [d for d in self.docs
                     if not all(d.get(k) == v for k, v in q.items())]


class FakeDB:
    def __init__(self, cols):
        self._cols = cols

    def __getitem__(self, name):
        return self._cols.setdefault(name, FakeCol())


@pytest.fixture(autouse=True)
def _clean_cache():
    mir.reset_jiuyan_industry_root_cache()
    yield
    mir.reset_jiuyan_industry_root_cache()


def _fake_db():
    action = [
        # 60 日窗口内：医疗医药 与 医药医疗 同义并存 → 票数按主名合并
        {"tradingDate": "2026-11-01", "fields": [
            {"name": "医疗医药", "stocks": [{"code": "sh600001"}, {"code": "sz000100"}]},
            {"name": "机器人", "stocks": [{"code": "sz000200"}]}]},
        {"tradingDate": "2026-11-02", "fields": [
            {"name": "医药医疗", "stocks": [{"code": "sh600001"}, {"code": "sz000100"},
                                            {"code": "sz000300"}]},
            {"name": "公告", "stocks": [{"code": "sz000900"}]}]},
    ]
    industry = [
        {"name": "医疗器械", "stocks": [{"code": "sh600001"}, {"code": "sz000100"},
                                       {"code": "sz000300"}, {"code": "sz000400"}]},
        {"name": "国产机器人", "stocks": [{"code": "sz000200"}, {"code": "sz000500"}]},
    ]
    return FakeDB({
        mir.COLLECTION_ACTION: FakeCol(action),
        mir.COLLECTION_INDUSTRY_STOCKS: FakeCol(industry),
        mir.COLLECTION: FakeCol(),
        mir.COLLECTION_ALIAS: FakeCol(),
    })


def test_votes_merged_by_alias():
    db = _fake_db()
    sug = mir.build_root_votes(db)
    # 医疗器械成员票：医疗医药(1)+医药医疗(1) 同义归一合并 ×2 股 + 医药医疗(1) = 5 票
    s = sug["医疗器械"]
    assert s["root"] == "医疗医药"
    assert s["topVotes"] == 5 and s["totalVotes"] == 5 and s["top1Ratio"] == 1.0
    # 事件桶（公告）不入票
    assert "公告" not in s["top3"]


def test_agriculture_alias_main_name_da_nongye():
    """农业主名＝大农业（与韭研产业树一级节点名一致）：打标链组名
    农林牧渔/农业/大农业 归一后与 unmapped 节点兜底名同行，不拆两行。"""
    alias = mir.ROOT_ALIAS_SEED
    assert alias["农业"] == "大农业"
    assert alias["农林牧渔"] == "大农业"
    assert "大农业" not in alias, "主名自身不得再映射到旧主名"
    assert mir.canonical_root("农林牧渔", alias) == "大农业"
    assert mir.canonical_root("农业", alias) == "大农业"
    assert mir.canonical_root("大农业", alias) == "大农业"


def test_suanli_alias_merge_guochan_suanli():
    """国产算力归并算力（2026-11-26 用户裁决：打标链组名「国产算力」是算力的
    分支表述）：与归属/桥接产出的「算力」同日同行，不拆两行。"""
    alias = mir.ROOT_ALIAS_SEED
    assert alias["国产算力"] == "算力"
    assert alias["算力租赁"] == "算力"
    assert "算力" not in alias, "主名自身不得再映射"
    assert mir.canonical_root("国产算力", alias) == "算力"


def test_jiashi_alias_main_name_wujiashi():
    """驾驶系主名＝无人驾驶（2026-11-26 用户裁决：智能驾驶/无人驾驶厂商/无人驾驶
    同归无人驾驶板块，不拆多行）。"""
    alias = mir.ROOT_ALIAS_SEED
    assert alias["智能驾驶"] == "无人驾驶"
    assert alias["自动驾驶"] == "无人驾驶"
    assert alias["无人驾驶厂商"] == "无人驾驶"
    assert "无人驾驶" not in alias, "主名自身不得再映射"
    assert mir.canonical_root("智能驾驶", alias) == "无人驾驶"
    assert mir.canonical_root("自动驾驶", alias) == "无人驾驶"
    assert mir.canonical_root("无人驾驶厂商", alias) == "无人驾驶"
    assert mir.canonical_root("无人驾驶", alias) == "无人驾驶"


def test_corning_alias_merge_guangtongxin():
    """康宁概念/光通信归入AI硬件（2026-11-26 用户裁决：康宁为光通信产业公司，
    光通信是AI硬件分支；别名单层生效，康宁概念直连主名不经中转）。"""
    alias = mir.ROOT_ALIAS_SEED
    assert alias["康宁概念"] == "AI硬件"
    assert alias["光通信"] == "AI硬件"
    assert mir.canonical_root("康宁概念", alias) == "AI硬件"
    assert mir.canonical_root("光通信", alias) == "AI硬件"


def test_jiadian_alias_merge_da_xiaofei():
    """家电归入大消费（2026-11-26 用户裁决：家电是大消费分支）。"""
    alias = mir.ROOT_ALIAS_SEED
    assert alias["家电"] == "大消费"
    assert alias["消费"] == "大消费"
    assert mir.canonical_root("家电", alias) == "大消费"


def test_gutai_dianchi_alias_merge_dianchi_chanyelian():
    """固态电池归入电池产业链（2026-11-26 用户裁决：固态电池是电池产业链分支；
    固态电池同时是产业树一级节点，unmapped 兑底经同义别名归一）。"""
    alias = mir.ROOT_ALIAS_SEED
    assert alias["固态电池"] == "电池产业链"
    assert mir.canonical_root("固态电池", alias) == "电池产业链"


def test_pcb_passive_alias_merge_ai_yingjian():
    """PCB/被动元件归入AI硬件（2026-11-26 用户裁决；树节点 AI PCB 与打标链 PCB
    同概念一并归一防拆两行）。"""
    alias = mir.ROOT_ALIAS_SEED
    assert alias["PCB"] == "AI硬件"
    assert alias["AI PCB"] == "AI硬件"
    assert alias["被动元件"] == "AI硬件"
    assert alias["被动元器件"] == "AI硬件"
    assert mir.canonical_root("被动元器件", alias) == "AI硬件"


def test_guangkeji_alias_merge_bandaoti():
    """光刻机归入半导体（2026-11-26 用户裁决；打标链全角变体「光刻机（胶）」
    一并归一防拆两行）。"""
    alias = mir.ROOT_ALIAS_SEED
    assert alias["光刻机"] == "半导体"
    assert alias["光刻机(胶)"] == "半导体"
    assert alias["光刻机（胶）"] == "半导体"
    assert mir.canonical_root("光刻机（胶）", alias) == "半导体"


def test_fensan_ranliao_alias_merge_huagong():
    """分散染料归化工、算力租赁归算力、消费电子单列（2026-11-26 用户裁决）。"""
    alias = mir.ROOT_ALIAS_SEED
    assert alias["分散染料"] == "化工"
    assert alias["算力租赁"] == "算力"
    assert "消费电子" not in alias   # 单列：不入种子不归并


def test_rebuild_threshold_and_manual_protection():
    db = _fake_db()
    out = mir.rebuild_roots(db)
    assert out["ok"] is True
    # 医疗器械 ratio=3/4=0.75 ≥0.40 → auto 落库
    row = db[mir.COLLECTION].find_one({"_id": "医疗器械"})
    assert row and row["rootName"] == "医疗医药" and row["matchType"] == "auto_vote"
    # manual 行不被 rebuild 覆盖
    mir.manual_set(db, "医疗器械", "机器人")
    out2 = mir.rebuild_roots(db)
    assert "医疗器械" not in (out2.get("changed") or [])
    assert db[mir.COLLECTION].find_one({"_id": "医疗器械"})["matchType"] == "manual"


def test_low_confidence_unmapped_disclosed():
    db = _fake_db()
    out = mir.rebuild_roots(db)
    assert "国产机器人" not in {u["node"] for u in out.get("unmapped") or []}
    assert db[mir.COLLECTION].find_one({"_id": "国产机器人"}) is not None
    # 加入分票档：机器人(1)/大消费(1)/PCB(1) → ratio 0.333 < 0.40 → unmapped +
    # stale auto 行回退删除（消费方保留 level-1 原值兑底，不猜）
    db[mir.COLLECTION_ACTION].docs.append(
        {"tradingDate": "2026-11-03", "fields": [
            {"name": "大消费", "stocks": [{"code": "sz000500"}]}]})
    db[mir.COLLECTION_ACTION].docs.append(
        {"tradingDate": "2026-11-04", "fields": [
            {"name": "PCB", "stocks": [{"code": "sz000500"}]}]})
    out3 = mir.rebuild_roots(db)
    unmapped3 = {u["node"]: u for u in out3.get("unmapped") or []}
    assert "国产机器人" in unmapped3
    assert unmapped3["国产机器人"]["reason"] == "low_confidence"
    assert db[mir.COLLECTION].find_one({"_id": "国产机器人"}) is None


def test_manual_set_vocab_validation():
    db = _fake_db()
    # root 不在打标链主名词表（大消费未在 fake 打标链出现 → 假名）→ 拒绝
    r = mir.manual_set(db, "医疗器械", "不存在的板块")
    assert r["ok"] is False and "无此粗桶" in r["error"]
    # 假库打标链含 大消费（补档）→ 通过
    db[mir.COLLECTION_ACTION].docs.append(
        {"tradingDate": "2026-11-05", "fields": [{"name": "大消费", "stocks": [{"code": "sz000600"}]}]})
    r2 = mir.manual_set(db, "医疗器械", "大消费")
    assert r2["ok"] is True and r2["rootName"] == "大消费"
    # 空值=删除回 auto
    mir.manual_set(db, "医疗器械", "")
    assert db[mir.COLLECTION].find_one({"_id": "医疗器械"}) is None


def test_root_index_read_error_structured(monkeypatch):
    class BoomCol:
        def find(self, q=None, proj=None):
            raise RuntimeError("db down")
    db = FakeDB({mir.COLLECTION: BoomCol()})
    idx = mir.root_index(db)
    assert idx == {}               # 空索引 + 不缓存失败态（下次重试）
