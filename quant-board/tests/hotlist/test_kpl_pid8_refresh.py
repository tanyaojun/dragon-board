# -*- coding: utf-8 -*-
"""订阅页签 3s 重请求 lane 测试（2026-11-19 密度根因修复立 pid8；2026-11-20
早盘事故根因修复泛化全部订阅页签，README §3.13；全 mock）。

源码依据（红线 9）：盯盘竞价页 BiddingZTQuotaFragment 继承
MVPTimerTaskFragment→BaseTimerTaskFragment 默认周期 3000ms，定时回调
Xf(666)→Pg()→p.j0(firstVisible,count)→a0(i,i2,true)→y(2103,true)
（0x40 订阅通道重发请求）。服务端按「请求-快照」回整页 burst，会话内无
周期更新——App 靠 3s 定时重请求取密度。
2026-11-20 根因（§3.13）：裁决 A 零节流后 setup 一次性 2103 订阅帧同瞬 burst，
上游对部分一次性请求不回包（五页签全天无快照→no_pool_date 链式拒落库）；
pid8 因 3s 重请求天然重试幸存 → 泛化「订阅即可见」全页签 3s 重请求。
锁定：会话在位即 3s 重请求（裁决 C 窗门控拆除，window_active 纯观测）、3s 节拍、
帧形态与 setup 6d 同款（pkg 0x40 + ext 02 0837）、会话重置、send 失败
fail-visible+fail-fast、默认 on、零节流（裁决 A）、注册表同 topic 合并、
订阅面变更事件驱动 3001/3006 入队续发（面不变不重发）。
"""
import struct

import pytest

from backend.services import kpl_daban_protocol as daban
from backend.services import kpl_socket_protocol as proto
from backend.services.kpl_collector_service import KplCollectorService as K
from backend.services.kpl_sub_registry import SubEntry


class Codec:
    def enc(self, b):
        return b

    def dec(self, b):
        return b


class FakeSock:
    def __init__(self, fail_at=None):
        self.frames = []
        self.fail_at = fail_at

    def sendall(self, frame):
        if self.fail_at is not None and len(self.frames) >= self.fail_at:
            raise OSError(10054, "rst")
        self.frames.append(frame)


@pytest.fixture
def svc(monkeypatch):
    return K(Codec(), pid8_refresh=True, daban_list_pages=7)


@pytest.fixture
def in_window(monkeypatch):
    monkeypatch.setattr(K, "_auction_window_active", staticmethod(lambda now=None: True))


@pytest.fixture
def out_window(monkeypatch):
    monkeypatch.setattr(K, "_auction_window_active", staticmethod(lambda now=None: False))


def _seq():
    return iter(range(1, 10000)).__next__


def _cmds(sock):
    return [struct.unpack(">H", fr[7:9])[0] for fr in sock.frames]


def test_default_on(monkeypatch):
    # 2026-11-19 用户裁决：socket 无客户端频控，App 3s 即接受证据→默认 on
    s = K(Codec())
    assert s._daban_refresh_status()["enabled"] is True


def test_explicit_off_zero_frames(monkeypatch, in_window):
    s = K(Codec(), pid8_refresh=False)   # env KPL_PID8_REFRESH=0 可关（历史名兼容）
    sock = FakeSock()
    s._drain_daban_refresh(sock, _seq(), now=1000.0)
    assert sock.frames == []
    assert s._daban_refresh_status()["enabled"] is False


def test_window_observation_only(svc, out_window):
    """2026-11-19 裁决 C：窗门控拆除——窗外会话在位照常 3s 重请求；
    2026-11-20 泛化：默认 6 页签=pid8 7 页+其余 5 页签各 1 页=12 帧。"""
    sock = FakeSock()
    svc._drain_daban_refresh(sock, _seq(), now=1000.0)
    assert len(sock.frames) == 12, "窗外照常重请求全页签（窗门控已拆+§3.13 泛化）"
    assert svc._daban_refresh_status()["window_active"] is False


def test_3s_cadence_and_frame_shape(svc, in_window):
    sock = FakeSock()
    svc._daban_last_refresh = 1000.0
    svc._drain_daban_refresh(sock, _seq(), now=1002.9)
    assert sock.frames == [], "<3s 不重发（App 3000ms 周期同款）"
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    assert len(sock.frames) == 12, "12 帧/3s≈4 帧/s（帧数仅观测非门控）"
    for fr in sock.frames:
        assert fr[0] == proto.PKG_ROUTE, "pkg=0x40 订阅通道（setup 6d 同款）"
        assert struct.unpack(">H", fr[7:9])[0] == daban.CMD_DABAN_STOCK_LIST
        assert fr[12:15] == bytes([0x02]) + struct.pack(">H", daban.CMD_DABAN_STOCK_LIST), \
            "ext 02 0837 路由头（setup 6d 同款）"
    st = svc._daban_refresh_status()
    assert st["frames_sent"] == 12 and st["last_ts"] == 1003.0
    # req 体：pid8 逐页 index 偏移 + 其余页签各首页（与 setup 6d 同 builder）
    expect = [(8, i * 30) for i in range(7)] + [(pid, 0) for pid in (0, 6, 1, 2, 3)]
    for fr, (pid, idx) in zip(sock.frames, expect):
        req_i = daban.build_daban_stock_list_req_pb(pid, index=idx, count=30)
        assert fr[15:] == req_i, f"pid{pid} index{idx} 帧体（setup 6d 同款）"
    svc._drain_daban_refresh(sock, _seq(), now=1005.0)
    assert len(sock.frames) == 12, "节拍内不重复发"
    svc._drain_daban_refresh(sock, _seq(), now=1006.0)
    assert len(sock.frames) == 24


def test_session_reset_initial_burst(svc, in_window):
    """会话重建随 setup 初始 burst 重置：_daban_last_refresh=会话起点，
    首次重请求 +3s（不与 setup burst 叠发）。"""
    sock = FakeSock()
    svc._daban_last_refresh = 2000.0   # _session streaming 起点同款赋值
    svc._drain_daban_refresh(sock, _seq(), now=2001.0)
    assert sock.frames == []
    svc._drain_daban_refresh(sock, _seq(), now=2003.0)
    assert len(sock.frames) == 12


def test_send_fail_fail_visible_fail_fast(svc, in_window):
    sock = FakeSock(fail_at=3)
    svc._daban_last_refresh = 1000.0
    with pytest.raises(OSError):
        svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    st = svc._daban_refresh_status()
    assert st["send_drops"] == 9, "未发帧计数披露（fail-fast 重连，不新增重试循环）"
    assert st["frames_sent"] == 3, "部分发送成功帧计入（review L1 观测面不少计）"
    assert any(e.get("type") == "subscribe_send_dropped"
               and e.get("lane") == "daban_refresh" for e in svc._history)


def test_no_pids_no_send(monkeypatch, in_window):
    s = K(Codec(), pid8_refresh=True, daban_list_pids=())
    sock = FakeSock()
    s._drain_daban_refresh(sock, _seq(), now=1000.0)
    assert sock.frames == []


def test_non_pid8_pids_still_refresh(monkeypatch, in_window):
    """§3.13 泛化：无 pid8 的页签集照常重请求（旧 pid8-only 门已拆）。"""
    s = K(Codec(), pid8_refresh=True, daban_list_pids=(1, 2, 3))
    sock = FakeSock()
    s._drain_daban_refresh(sock, _seq(), now=1000.0)
    assert len(sock.frames) == 3, "3 页签×1 页"


def test_status_exposes_lane(svc):
    st = svc.status()["daban_refresh"]
    assert set(st.keys()) == {"enabled", "frames_sent", "last_ts",
                              "send_drops", "window_active"}
    assert st["enabled"] is True
    assert svc.status()["pending_group_frames"] == 0


def test_refresh_registry_merge_no_flood(svc, in_window):
    """§3.13：同 topic 重登记合并更新既有条目——长寿会话重请求不洪泛淘汰。"""
    sock = FakeSock()
    svc._drain_daban_refresh(sock, _seq(), now=1000.0)
    n_first = len(svc._sub_registry._entries)
    assert n_first == 12
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    svc._drain_daban_refresh(sock, _seq(), now=1006.0)
    assert len(svc._sub_registry._entries) == n_first, "合并更新不新增条目"
    assert svc._sub_registry._counters["refresh_merged_n"] == 24
    assert svc._sub_registry._counters["evicted_n"] == 0


def test_dynamic_face_change_queues_and_sends(svc):
    """§3.13：面变更即入队 3001/3006 chunk 帧，会话线程续发；面不变不重发。"""
    r = svc.set_subscriptions(["801044", "801045"])
    assert r["ok"] is True
    assert svc.status()["pending_group_frames"] == 2, "3001 一 chunk + 3006 一 chunk"
    sock = FakeSock()
    svc._drain_group_frames(sock, _seq())
    assert _cmds(sock) == [proto.CMD_GROUP_QUOTAS, proto.CMD_HQ_ID_LIST]
    assert svc.status()["pending_group_frames"] == 0
    # 同面重复 POST（relay 周期刷新）→ 零入队（防跑步机）
    svc.set_subscriptions(["801044", "801045"])
    assert svc.status()["pending_group_frames"] == 0
    # 面变更（详情补订 merge）→ 再入队
    svc.set_subscriptions(["600156"], merge=True)
    assert svc.status()["pending_group_frames"] > 0
    sock2 = FakeSock()
    svc._drain_group_frames(sock2, _seq())
    assert len(sock2.frames) > 0
    assert any(e.lane == "dynamic_group" for e in svc._sub_registry._entries), \
        "动态面帧入注册表（lane=dynamic_group）"


def test_dynamic_group_send_fail_fail_fast(svc):
    svc.set_subscriptions(["801044"])
    sock = FakeSock(fail_at=0)
    with pytest.raises(OSError):
        svc._drain_group_frames(sock, _seq())
    assert any(e.get("type") == "subscribe_send_dropped"
               and e.get("lane") == "dynamic_group" for e in svc._history)


def _ext_hint(fr):
    assert fr[12] == 0x02
    return struct.unpack(">H", fr[13:15])[0]


def test_unique_hints_per_topic_and_stable_on_refresh():
    """§3.13 二轮：唯一 hint 模式下 2103 每 (pid,page) 独立槽（互不覆盖），
    3s 重请求复用同 hint=真重订该槽（不耗新 hint 不覆他槽）。"""
    s = K(Codec(), pid8_refresh=True, daban_list_pages=7, sub_unique_id=True)
    sock = FakeSock()
    s._drain_daban_refresh(sock, _seq(), now=1000.0)
    hints1 = [_ext_hint(fr) for fr in sock.frames]
    assert len(set(hints1)) == 12, "12 topic 各占独立 subId 槽"
    assert all(h >= 0x4000 for h in hints1), "hint 高于 cmd 域（§12 基址）"
    sock2 = FakeSock()
    s._drain_daban_refresh(sock2, _seq(), now=1003.0)
    assert [_ext_hint(fr) for fr in sock2.frames] == hints1, "重请求复用同 hint"


def test_unique_hints_group_chunks_coexist_and_reuse():
    """§3.13 二轮：3001/3006 每 chunk 独立槽（末 chunk 不再独存）；
    同面重发复用同 hint（覆盖该槽=正确语义），异面新 hint。"""
    s = K(Codec(), sub_unique_id=True)
    s.set_subscriptions(["801044", "801045", "600156"])
    sock = FakeSock()
    s._drain_group_frames(sock, _seq())
    hints_a = [_ext_hint(fr) for fr in sock.frames]
    assert len(set(hints_a)) == len(hints_a), "chunk 间 hint 互异（独立槽共存）"
    s.set_subscriptions(["801044", "801045", "600156", "600519"], merge=True)
    sock2 = FakeSock()
    s._drain_group_frames(sock2, _seq())
    hints_b = [_ext_hint(fr) for fr in sock2.frames]
    assert set(hints_b) - set(hints_a), "新面 chunk 新 hint"
    # 回到旧面：同 membership chunk 复用旧 hint（真重订该槽）
    s.set_subscriptions(["801044", "801045", "600156"])
    sock3 = FakeSock()
    s._drain_group_frames(sock3, _seq())
    assert set(_ext_hint(fr) for fr in sock3.frames) <= set(hints_a)


def test_unique_id_off_falls_back_to_cmd():
    """KPL_SUB_UNIQUE_ID=0 回退 cmd（App w30 同款，回退旋钮）。"""
    s = K(Codec(), pid8_refresh=True, daban_list_pages=7, sub_unique_id=False)
    sock = FakeSock()
    s._drain_daban_refresh(sock, _seq(), now=1000.0)
    assert all(_ext_hint(fr) == daban.CMD_DABAN_STOCK_LIST for fr in sock.frames)
