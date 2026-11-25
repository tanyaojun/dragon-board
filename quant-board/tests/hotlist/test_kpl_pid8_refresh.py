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


def _pb_varints(buf):
    """极简 pb varint 字段读（守卫 3001 start/count/sort 字段号 3/4/2）。"""
    out = {}
    i = 0
    while i < len(buf):
        key = buf[i]
        i += 1
        fn, wt = key >> 3, key & 7
        if wt == 0:
            v = shift = 0
            while True:
                b = buf[i]
                i += 1
                v |= (b & 0x7F) << shift
                shift += 7
                if not b & 0x80:
                    break
            out[fn] = v
        elif wt == 2:
            ln = shift = 0
            while True:
                b = buf[i]
                i += 1
                ln |= (b & 0x7F) << shift
                shift += 7
                if not b & 0x80:
                    break
            i += ln
        else:
            break
    return out


def _gq_fields(sock):
    out = []
    for fr in sock.frames:
        if struct.unpack(">H", fr[7:9])[0] == proto.CMD_GROUP_QUOTAS:
            out.append(_pb_varints(proto.parse_incoming(fr)["payload"]))
    return out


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
                              "send_drops", "window_active", "pages_by_pid"}
    assert st["enabled"] is True
    assert st["pages_by_pid"] == {"8": 7, "0": 1, "6": 1, "1": 1, "2": 1, "3": 1}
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
    assert _cmds(sock) == [proto.CMD_GROUP_QUOTAS], "裁决 (a)：每 tick 一帧"
    assert svc.status()["pending_group_frames"] == 1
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


def test_list_type_hints_are_cmd():
    """§3.13 三轮：列表型/页签型 hint=cmd（App w30 同款）。二轮唯一 hint 触发
    服务端 261 反作弊挑战且 pc codec 无 EXEC 作答能力→死循环，已回退；
    唯一 hint 仅 per-stock lane 保留（§12，KPL_SUB_UNIQUE_ID）。"""
    s = K(Codec(), pid8_refresh=True, daban_list_pages=7, sub_unique_id=True)
    sock = FakeSock()
    s._drain_daban_refresh(sock, _seq(), now=1000.0)
    assert all(_ext_hint(fr) == daban.CMD_DABAN_STOCK_LIST for fr in sock.frames)
    s.set_subscriptions(["801044", "801045"])
    sock2 = FakeSock()
    s._drain_group_frames(sock2, _seq())
    s._drain_group_frames(sock2, _seq())
    assert _ext_hint(sock2.frames[0]) == proto.CMD_GROUP_QUOTAS
    assert _ext_hint(sock2.frames[1]) == proto.CMD_HQ_ID_LIST


def test_group_chunks_one_per_tick_full_face():
    """裁决 (a) 2026-11-20：多 chunk 面每 tick 续发一帧（2s recv 网格自然间距
    =App 页开事件间距），无同瞬 burst（服务端批内丢 chunk 根因修复）。"""
    s = K(Codec())
    ids = [f"80{i:04d}" for i in range(250)] + [f"{600000 + i}" for i in range(200)]
    s.set_subscriptions(ids)
    sig = s._group_face_signature()
    n = len(sig[0]) + len(sig[1])
    assert n > 2, "多 chunk 面前提"
    assert s.status()["pending_group_frames"] == n
    sock = FakeSock()
    for k in range(1, n + 1):
        s._drain_group_frames(sock, _seq())
        assert len(sock.frames) == k, f"tick {k} 应恰发一帧"
        assert s.status()["pending_group_frames"] == n - k
    assert _cmds(sock)[:len(sig[0])] == [proto.CMD_GROUP_QUOTAS] * len(sig[0])
    assert _cmds(sock)[len(sig[0]):] == [proto.CMD_HQ_ID_LIST] * len(sig[1])


def test_window_fields_and_resend_on_window_change():
    """§3.14 裁决 (d)：3001 携可见窗 start/count/sort（App mn0.b 同款）；
    同面移窗=重发（组内 upsert）；同面同窗零入队；count=min(窗,chunk) 防 2000；
    无窗=全量旧合同；count>200 结构化拒（面预算红线 10）。"""
    s = K(Codec())
    face = ["801044", "801045"]

    def drain_all(sock):
        while s.status()["pending_group_frames"]:
            s._drain_group_frames(sock, _seq())

    r = s.set_subscriptions(face, window={"start": 0, "count": 30, "sort": 2})
    assert r["ok"] and s.status()["group_window"] == [0, 30, 2]
    sock = FakeSock()
    drain_all(sock)
    gq = _gq_fields(sock)
    assert gq and all((f[3], f[4], f[2]) == (0, 2, 2) for f in gq), \
        "count=min(30, len(chunk)=2) 防 2000；sort 透传"
    s.set_subscriptions(face, window={"start": 30, "count": 30})
    assert s.status()["pending_group_frames"] == 2, "同面移窗重发（App 滚动语义）"
    sock2 = FakeSock()
    drain_all(sock2)
    assert all(f[3] == 30 for f in _gq_fields(sock2))
    s.set_subscriptions(face, window={"start": 30, "count": 30})
    assert s.status()["pending_group_frames"] == 0, "同面同窗零入队"
    s.set_subscriptions(face)
    assert s.status()["pending_group_frames"] == 2, "窗拆除=面变更重发"
    sock3 = FakeSock()
    drain_all(sock3)
    assert all((f[3], f[4]) == (0, 2) for f in _gq_fields(sock3)), "无窗=全量旧合同"
    bad = s.set_subscriptions(face, window={"start": 0, "count": 500})
    assert bad["ok"] is False and "200" in bad["reason"], "面预算帽结构化拒"


def test_window_count_per_chunk_capped():
    """多 chunk 面每 chunk count=min(窗, len(chunk))（末 chunk 不足窗时不超 len）。"""
    s = K(Codec())
    ids = [f"80{i:04d}" for i in range(450)]
    s.set_subscriptions(ids, window={"start": 10, "count": 30})
    sock = FakeSock()
    while s.status()["pending_group_frames"]:
        s._drain_group_frames(sock, _seq())
    gq = _gq_fields(sock)
    assert len(gq) == 3
    assert all(f[3] == 10 and f[4] == 30 for f in gq)


def _ack_list_entry(s, seq, sub_id, cmd, key):
    s._sub_registry.register(SubEntry(
        cmd=cmd, req=b"", ext=b"", seq=seq, lane="dynamic_group",
        key=key, sent_at=0.0))
    s._sub_registry.on_ack(seq, sub_id=sub_id, topic=b"", now=0.0)


def test_list_face_shrink_402_on_face_change():
    """§3.14 (d)：面变更 → 旧列表型整族 402（subId=cmd 回声共享→族退订+
    新面重订=App 翻页面替换）；merge 并集语义不缩；离屏 reset 缩回默认面。
    跨批累加语义防漏核心。"""
    s = K(Codec(), unsub_enabled=True)
    _ack_list_entry(s, 1, 101, proto.CMD_GROUP_QUOTAS, "801044,801045")
    _ack_list_entry(s, 2, 102, proto.CMD_GROUP_QUOTAS, "801046,801047")
    _ack_list_entry(s, 3, 103, proto.CMD_HQ_ID_LIST, "600156")
    s.set_subscriptions(["801045", "801046", "801047", "600156"])
    assert set(s._pending_unsub) == {101, 102, 103}, "整族退订（面替换语义）"
    assert s._stats.get("list_face_shrink_n") == 1
    # merge 并集：旧面 ⊆ 并集 → 不缩
    s._pending_unsub.clear()
    s.set_subscriptions(["801044"], merge=True)
    assert s._pending_unsub == []
    # 离屏 reset：缩回默认面 + 默认面事件驱动重发（先模拟 ack 回填 subId）
    s._pending_unsub.clear()
    _ack_list_entry(s, 10, 3001, proto.CMD_GROUP_QUOTAS, "801044,801045,801046,801047,600156")
    s.reset_subscriptions_to_default()
    assert 3001 in s._pending_unsub, "reset 缩旧面（App onPause 402 同款）"
    assert s.status()["pending_group_frames"] > 0, "默认面重发入队"


def test_list_face_shrink_off_when_unsub_disabled():
    """unsub_enabled=False（探针过渡开关）→ 不缩面（旧行为）；共享 subId
    列表型=族退订预期行为（M3 护栏仅护 per-stock 精准退订）。"""
    s = K(Codec(), unsub_enabled=False)
    _ack_list_entry(s, 1, 101, proto.CMD_GROUP_QUOTAS, "801044")
    s.set_subscriptions(["600156"])
    assert s._pending_unsub == []
    s2 = K(Codec(), unsub_enabled=True)
    _ack_list_entry(s2, 1, 101, proto.CMD_GROUP_QUOTAS, "801044")
    _ack_list_entry(s2, 2, 101, proto.CMD_GROUP_QUOTAS, "801045")   # 共享 subId=cmd 回声
    s2.set_subscriptions(["600156"])
    assert s2._pending_unsub == [101], "族退订去重单 id"
