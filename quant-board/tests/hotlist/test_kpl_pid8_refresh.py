# -*- coding: utf-8 -*-
"""订阅页签 3s 重请求 lane 测试（2026-11-19 密度根因修复立 pid8；2026-11-20
泛化全部页签；2026-12-03 用户裁决收敛到 App「单页可见」语义；全 mock）。

源码依据（红线 9）：盯盘竞价页 BiddingZTQuotaFragment 继承
MVPTimerTaskFragment→BaseTimerTaskFragment 默认周期 3000ms，定时回调
Xf(666)→Pg()→p.j0(firstVisible,count)→a0(i,i2,true)→y(2103,true)
（0x40 订阅通道重发请求）。服务端按「请求-快照」回整页 burst，会话内无
周期更新——App 靠 3s 定时重请求取密度，且一次只有一个可见页在重请求。
2026-12-03 语义：目标=前端可见页（POST /api/kpl/daban-visible 上报，TTL 内）
> 竞价窗（09:00-09:35）pid=8 无头消费者（竞价链 universe+密度依赖，§3.11）
> 单帧轮转（每 3s 一页）。旧「订阅即可见=全页签不限时刻重发」（12-40 帧/3s
随池深放大）随裁决作废。
锁定：3s 节拍、帧形态与 setup 6d 同款（pkg 0x40 + ext 02 0837）、会话重置、
send 失败 fail-visible+fail-fast、默认 on、零节流（裁决 A）、注册表同 topic
合并、订阅面变更事件驱动 3001/3006 入队续发（面不变不重发）、可见页上报
优先级与 TTL、非法 pid 400。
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
    monkeypatch.setattr(K, "_in_auction_refresh_window", lambda self, now=None: True)
    monkeypatch.setattr(K, "_auction_window_active", staticmethod(lambda now=None: True))


@pytest.fixture
def out_window(monkeypatch):
    monkeypatch.setattr(K, "_in_auction_refresh_window", lambda self, now=None: False)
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
    """2026-12-03 单页可见语义：无前端上报且非竞价窗 → 单帧轮转（1 帧/tick）；
    window_active 纯观测字段保持。"""
    sock = FakeSock()
    svc._drain_daban_refresh(sock, _seq(), now=1000.0)
    assert len(sock.frames) == 1, "无上报非竞价窗 → 轮转 1 帧/tick"
    st = svc._daban_refresh_status()
    assert st["window_active"] is False
    assert st["mode"] == "rotate" and st["visible_pid"] is None


def test_3s_cadence_and_frame_shape(svc, in_window):
    sock = FakeSock()
    svc._daban_last_refresh = 1000.0
    svc._drain_daban_refresh(sock, _seq(), now=1002.9)
    assert sock.frames == [], "<3s 不重发（App 3000ms 周期同款）"
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    assert len(sock.frames) == 7, "竞价窗 pid=8 无头消费者：7 页×1 帧/3s"
    for fr in sock.frames:
        assert fr[0] == proto.PKG_ROUTE, "pkg=0x40 订阅通道（setup 6d 同款）"
        assert struct.unpack(">H", fr[7:9])[0] == daban.CMD_DABAN_STOCK_LIST
        assert fr[12:15] == bytes([0x02]) + struct.pack(">H", daban.CMD_DABAN_STOCK_LIST), \
            "ext 02 0837 路由头（setup 6d 同款）"
    st = svc._daban_refresh_status()
    assert st["frames_sent"] == 7 and st["last_ts"] == 1003.0
    # req 体：pid8 逐页 index 偏移（与 setup 6d 同 builder）
    for fr, idx in zip(sock.frames, [i * 30 for i in range(7)]):
        req_i = daban.build_daban_stock_list_req_pb(8, index=idx, count=30)
        assert fr[15:] == req_i, f"pid8 index{idx} 帧体（setup 6d 同款）"
    svc._drain_daban_refresh(sock, _seq(), now=1005.0)
    assert len(sock.frames) == 7, "节拍内不重复发"
    svc._drain_daban_refresh(sock, _seq(), now=1006.0)
    assert len(sock.frames) == 14


def test_session_reset_initial_burst(svc, in_window):
    """会话重建随 setup 初始 burst 重置：_daban_last_refresh=会话起点，
    首次重请求 +3s（不与 setup burst 叠发）。"""
    sock = FakeSock()
    svc._daban_last_refresh = 2000.0   # _session streaming 起点同款赋值
    svc._drain_daban_refresh(sock, _seq(), now=2001.0)
    assert sock.frames == []
    svc._drain_daban_refresh(sock, _seq(), now=2003.0)
    assert len(sock.frames) == 7


def test_send_fail_fail_visible_fail_fast(svc, in_window):
    sock = FakeSock(fail_at=3)
    svc._daban_last_refresh = 1000.0
    with pytest.raises(OSError):
        svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    st = svc._daban_refresh_status()
    assert st["send_drops"] == 4, "未发帧计数披露（fail-fast 重连，不新增重试循环）"
    assert st["frames_sent"] == 3, "部分发送成功帧计入（review L1 观测面不少计）"
    assert any(e.get("type") == "subscribe_send_dropped"
               and e.get("lane") == "daban_refresh" for e in svc._history)


def test_no_pids_no_send(monkeypatch, in_window):
    s = K(Codec(), pid8_refresh=True, daban_list_pids=())
    sock = FakeSock()
    s._drain_daban_refresh(sock, _seq(), now=1000.0)
    assert sock.frames == []


def test_non_pid8_pids_still_rotate(monkeypatch, in_window):
    """页签集无 pid8 时竞价窗不硬选 pid8 → 轮转 1 帧（不 KeyError）。"""
    s = K(Codec(), pid8_refresh=True, daban_list_pids=(1, 2, 3))
    sock = FakeSock()
    s._drain_daban_refresh(sock, _seq(), now=1000.0)
    assert len(sock.frames) == 1, "无 pid8 页签集 → 轮转 1 帧/tick"
    assert s._daban_refresh_status()["mode"] == "rotate"


def test_visible_pid_report(svc, out_window):
    """2026-12-03：前端可见页上报优先（TTL 内该 pid 全页 3s 重请求）；
    上报过期回落轮转；非法 pid 400 fail-fast；pid=None 清除。"""
    sock = FakeSock()
    svc.set_daban_visible(1)
    svc._daban_visible_ts = 1000.0   # 对齐测试钟（生产为真实钟）
    svc._drain_daban_refresh(sock, _seq(), now=1000.0)
    assert len(sock.frames) == 1, "pid=1 可见（动态页深 maxSize 缓存为 0 → ceil(0/30)=1 页）"
    st = svc._daban_refresh_status()
    assert st["mode"] == "visible" and st["visible_pid"] == 1
    # TTL 过期（90s）→ 回落轮转
    sock2 = FakeSock()
    svc._drain_daban_refresh(sock2, _seq(), now=1000.0 + 3 + 91)
    assert svc._daban_refresh_status()["mode"] == "rotate"
    with pytest.raises(ValueError):
        svc.set_daban_visible(9)
    svc.set_daban_visible(None)
    assert svc._daban_refresh_status()["visible_pid"] is None


def test_chain_lane_only_in_window(svc, in_window):
    """窗内无显示旗 → mode=chain：pid=8 链通道全页固定重请求（数据链义务，
    不随显示旗缺席而缺席——12-18 断流根因的结构化消除）。"""
    sock = FakeSock()
    svc._daban_last_refresh = 1000.0
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    st = svc._daban_refresh_status()
    assert st["mode"] == "chain" and st["visible_pid"] is None
    assert len(sock.frames) == 7 and st["chain_frames_last"] == 7


def test_chain_lane_fixed_with_pool_display(svc, in_window):
    """窗内池页上报（TTL 内）→ 链通道 7 页不变 + 池页作显示附加叠加；
    显示旗存在与否不改变链通道帧数（结构化根因消除的钉子）。"""
    svc.set_pool_view(True)   # ts=真实钟，now=1003 → 差值为负，TTL 内新鲜
    sock = FakeSock()
    svc._daban_last_refresh = 1000.0
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    st = svc._daban_refresh_status()
    assert st["mode"] == "pool" and st["chain_frames_last"] == 7
    assert len(sock.frames) == 9, "pid8 7 页链通道 + pid1/pid2 各 1 页显示附加"
    for fr, idx in zip(sock.frames[:7], [i * 30 for i in range(7)]):
        assert fr[15:] == daban.build_daban_stock_list_req_pb(8, index=idx, count=30), \
            "链通道帧序与形态不随显示旗变化"
    assert sock.frames[7][15:] == daban.build_daban_stock_list_req_pb(1, index=0, count=30)
    assert sock.frames[8][15:] == daban.build_daban_stock_list_req_pb(2, index=0, count=30)


def test_chain_lane_fixed_with_visible_display(svc, in_window):
    """窗内可见页上报 pid≠8 → 链通道照发 + 可见页作显示附加。"""
    svc.set_daban_visible(1)
    svc._daban_visible_ts = 1000.0
    sock = FakeSock()
    svc._daban_last_refresh = 1000.0
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    st = svc._daban_refresh_status()
    assert st["mode"] == "visible" and st["visible_pid"] == 1
    assert len(sock.frames) == 8, "pid8 7 页链通道 + pid1 1 页显示附加"


def test_visible_pid8_dedup_with_chain(svc, in_window):
    """窗内可见页=pid8 → 与链通道同页集去重，不重复发（7 页不翻倍）。"""
    svc.set_daban_visible(8)
    svc._daban_visible_ts = 1000.0
    sock = FakeSock()
    svc._daban_last_refresh = 1000.0
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    st = svc._daban_refresh_status()
    assert st["mode"] == "visible" and st["visible_pid"] == 8
    assert len(sock.frames) == 7, "链通道已覆盖可见页，去重不重发"


def test_display_lane_capped_in_window(svc, in_window):
    """窗内显示附加帧帽 _DISPLAY_LANE_CAP=4：池页超帽截断，溢出
    display_cap_drop_n 计数留痕（红线 10 不静默）；链通道 7 页不受影响。"""
    svc._daban_lists[1] = {i: {"max_size": 200, "items": []} for i in range(7)}
    svc.set_pool_view(True)
    sock = FakeSock()
    svc._daban_last_refresh = 1000.0
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    st = svc._daban_refresh_status()
    assert st["chain_frames_last"] == 7, "链通道不受显示帧帽影响"
    assert len(sock.frames) == 11, "7 链页 + 显示附加恰 4 帧（候选 8 页截断）"
    assert st["display_cap_drop_n"] == 4


def test_pool_ttl_expiry_self_heals(svc, in_window):
    """池页上报 TTL 过期（页关/崩溃停跳）→ 显示通道消失，链通道照常；
    窗外同态回落轮转（滞留旗自愈，不永久占通道）。"""
    svc.set_pool_view(True)
    svc._pool_view_ts = 0.0   # now=1003 → 1003s > 90s TTL → 过期
    sock = FakeSock()
    svc._daban_last_refresh = 1000.0
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    st = svc._daban_refresh_status()
    assert st["mode"] == "chain" and st["pool_view"] is False
    assert len(sock.frames) == 7, "过期旗不再占显示通道，链通道不受任何影响"
    sock2 = FakeSock()
    svc._in_auction_refresh_window = lambda self, now=None: False   # 窗外同旗
    svc._daban_last_refresh = 2000.0
    svc._drain_daban_refresh(sock2, _seq(), now=2003.0)
    assert svc._daban_refresh_status()["mode"] == "rotate"


def test_pool_view_priority_out_of_window(svc, out_window):
    """窗外（新鲜上报）：板块行情页 → pid1/pid2 全页重请求（显示通道）。"""
    svc.set_pool_view(True)
    sock = FakeSock()
    svc._daban_last_refresh = 1000.0
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    st = svc._daban_refresh_status()
    assert st["mode"] == "pool"
    assert len(sock.frames) == 2, "pid1+pid2 各 1 页（maxSize 缓存 0 → 动态页深 1）"


def test_pool_view_off_back_to_rotate(svc, out_window):
    """池页显式上报关（页离开）→ 回落单帧轮转。"""
    svc.set_pool_view(True)
    svc.set_pool_view(False)
    sock = FakeSock()
    svc._drain_daban_refresh(sock, _seq(), now=1000.0)
    assert svc._daban_refresh_status()["mode"] == "rotate"
    assert len(sock.frames) == 1


def test_visible_report_wins_over_pool(svc, out_window):
    """显示通道内：可见页上报（TTL 内）> 池页可见。"""
    svc.set_pool_view(True)
    svc.set_daban_visible(8)
    svc._daban_visible_ts = 1000.0
    sock = FakeSock()
    svc._drain_daban_refresh(sock, _seq(), now=1000.0)
    st = svc._daban_refresh_status()
    assert st["mode"] == "visible" and st["visible_pid"] == 8


def test_chain_stale_transition_events(svc, in_window):
    """断流跃迁观测：窗内帧到达超阈 → chain_stale 事件（首评即滞留也发，
    窗中段启动断链不被静默）；帧恢复 → chain_recover。"""
    svc._chain_last_frame_at = 985.0
    sock = FakeSock()
    svc._daban_last_refresh = 1000.0
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)   # 18s > 15s 阈
    assert svc._chain_stale_state is True
    assert any(e.get("type") == "chain_stale" and e.get("lane") == "daban_refresh"
               and e.get("stale_s") == 18.0 for e in svc._history)
    svc._chain_last_frame_at = 1004.5   # 帧到达
    svc._drain_daban_refresh(sock, _seq(), now=1006.0)
    assert svc._chain_stale_state is False
    assert any(e.get("type") == "chain_recover" and e.get("lane") == "daban_refresh"
               for e in svc._history)


def test_chain_stale_silent_when_fresh(svc, in_window):
    """窗内帧新鲜（≤15s）→ 无事件，状态 False。"""
    svc._chain_last_frame_at = 1001.0
    svc._drain_daban_refresh(FakeSock(), _seq(), now=1003.0)
    assert svc._chain_stale_state is False
    assert not any(e.get("type") in ("chain_stale", "chain_recover")
                   for e in svc._history)


def test_chain_stale_state_cleared_out_of_window(svc, out_window):
    """窗外断流态清回未评估（不残留昨日窗内态）。"""
    svc._chain_stale_state = True
    svc._drain_daban_refresh(FakeSock(), _seq(), now=1000.0)
    assert svc._chain_stale_state is None


def test_pid8_frame_timestamp_recorded(svc, in_window, monkeypatch):
    """pid=8 应答到达 → _chain_last_frame_at 写入（断流观测原料）。"""
    assert svc._chain_last_frame_at is None
    _feed_daban_page(svc, monkeypatch, items=[{"stock_id": "300001", "name": "a"}])
    assert svc._chain_last_frame_at is not None


def test_visible_display_capped_in_window(svc, in_window):
    """窗内可见页显示附加同样帧帽：深池页深可达 7，无帽则链+可见可达
    14 帧/3s（P1-1：帽与计数适用于全部窗内显示附加，非池页专属）。"""
    svc._daban_lists[1] = {i: {"max_size": 200, "items": []} for i in range(7)}
    svc.set_daban_visible(1)
    svc._daban_visible_ts = 1000.0
    sock = FakeSock()
    svc._daban_last_refresh = 1000.0
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    st = svc._daban_refresh_status()
    assert st["mode"] == "visible" and st["chain_frames_last"] == 7
    assert len(sock.frames) == 11, "7 链页 + 可见页附加恰 4 帧（7 页候选截断）"
    assert st["display_cap_drop_n"] == 3


def test_pool_display_interleaved_cap_keeps_pid2(svc, in_window):
    """池页截断前按页级交错排序（同页码两池并列）：pid1 深池时 pid2 页仍
    入帽内，不整窗饥饿（P2-1）。"""
    svc._daban_lists[1] = {i: {"max_size": 200, "items": []} for i in range(7)}
    svc.set_pool_view(True)
    sock = FakeSock()
    svc._daban_last_refresh = 1000.0
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    assert len(sock.frames) == 11
    # 显示附加 4 帧：交错后 = (1,p0),(2,p0),(1,p1),(1,p2) —— pid2 不缺席
    reqs = [daban.build_daban_stock_list_req_pb(pid, index=pg * 30, count=30)
            for pid, pg in [(1, 0), (2, 0), (1, 1), (1, 2)]]
    assert [fr[15:] for fr in sock.frames[7:]] == reqs, "帽内帧序=页级交错排序"


def test_chain_stale_skipped_when_no_pid8_face(monkeypatch):
    """页签集无 pid8（非默认配置）：链通道不存在，断流观测不适用不发事件
    （P2-3：与 targets「窗内不硬选」同口径）。"""
    s = K(Codec(), pid8_refresh=True, daban_list_pids=(1, 2, 3))
    monkeypatch.setattr(K, "_in_auction_refresh_window", lambda self, now=None: True)
    sock = FakeSock()
    s._drain_daban_refresh(sock, _seq(), now=1000.0)
    assert s._chain_stale_state is None
    assert not any(e.get("type") in ("chain_stale", "chain_recover")
                   for e in s._history)


def test_status_exposes_lane(svc):
    st = svc.status()["daban_refresh"]
    assert set(st.keys()) == {"enabled", "frames_sent", "last_ts",
                              "send_drops", "window_active", "pages_by_pid",
                              "mode", "visible_pid", "pool_view",
                              "chain_frames_last", "display_cap_drop_n",
                              "chain_last_frame_at", "chain_stale",
                              "cycles", "cycle_open_pages", "resp_pages_hist",
                              "empty_frames"}
    assert st["enabled"] is True
    assert st["pages_by_pid"] == {"8": 7, "0": 1, "6": 1, "1": 1, "2": 1, "3": 1}
    assert svc.status()["pending_group_frames"] == 0


def test_refresh_registry_merge_no_flood(svc, in_window):
    """§3.13：同 topic 重登记合并更新既有条目——长寿会话重请求不洪泛淘汰。"""
    sock = FakeSock()
    svc._drain_daban_refresh(sock, _seq(), now=1000.0)
    n_first = len(svc._sub_registry._entries)
    assert n_first == 7
    svc._drain_daban_refresh(sock, _seq(), now=1003.0)
    svc._drain_daban_refresh(sock, _seq(), now=1006.0)
    assert len(svc._sub_registry._entries) == n_first, "合并更新不新增条目"
    assert svc._sub_registry._counters["refresh_merged_n"] == 14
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


# ── 应答观测：每周期应答页数分布 + 空帧计数 ──
# ── 页内容时刻分离：content_ts=最后一次非空回包时刻，空帧不推进 ──


def _feed_daban_page(svc, monkeypatch, *, pid=8, index=0, items, day="2026-12-07"):
    """驱动 _dispatch 的 2103 分支：假解析器注入页数据（全 mock，零网络）。"""
    data = {"pid_type": pid, "index": index, "items": items, "max_size": 30,
            "date": day, "raw_len": 10, "count": len(items)}
    monkeypatch.setitem(daban.DABAN_RESP_PARSERS, daban.CMD_DABAN_STOCK_LIST,
                        lambda dec: data)
    svc._dispatch({"cmd": daban.CMD_DABAN_STOCK_LIST, "payload": b"00", "fmt": "push"})


def test_resp_pages_hist_and_empty_frames(svc, in_window, monkeypatch):
    """页应答计入本周期；重请求 tick 闭合并入分布；空帧（无任何有效条目）单独计数。"""
    _feed_daban_page(svc, monkeypatch, items=[{"stock_id": "300001", "name": "a"}])
    _feed_daban_page(svc, monkeypatch, index=1, items=[])   # 空帧
    st = svc._daban_refresh_stats
    assert st["cycle_pages"] == 2 and st["empty_frames"] == 1 and st["cycles"] == 0
    svc._drain_daban_refresh(FakeSock(), _seq(), now=1000.0)   # tick 闭合上一周期
    assert st["cycles"] == 1 and st["cycle_pages"] == 0
    assert st["resp_pages_hist"] == {"2": 1}
    status = svc._daban_refresh_status()
    assert status["cycles"] == 1 and status["resp_pages_hist"] == {"2": 1}
    assert status["empty_frames"] == 1 and status["cycle_open_pages"] == 0
    # 分布按页数累计多周期
    _feed_daban_page(svc, monkeypatch, items=[{"stock_id": "300002", "name": "b"}])
    svc._drain_daban_refresh(FakeSock(), _seq(), now=1004.0)
    assert st["resp_pages_hist"] == {"2": 1, "1": 1}


def test_content_ts_advances_nonempty_kept_empty(svc, monkeypatch):
    """非空回包推进页 content_ts；空帧只刷 ts/last_empty_seen，content_ts 不动；
    读口条目带页级 content_ts，快照级 content_ts=各页最大值。"""
    import backend.services.kpl_collector_service as KS
    clock = {"v": 1000.0}
    monkeypatch.setattr(KS.time, "time", lambda: clock["v"])
    _feed_daban_page(svc, monkeypatch, items=[{"stock_id": "300001", "name": "a"}])
    page = svc._daban_lists[8][0]
    assert page["content_ts"] == 1000.0
    snap = svc.get_daban_list(8)
    assert snap["ok"] and snap["content_ts"] == 1000.0
    assert snap["items"][0]["content_ts"] == 1000.0
    clock["v"] = 1010.0
    _feed_daban_page(svc, monkeypatch, items=[])   # 空帧：仅刷 ts
    page = svc._daban_lists[8][0]   # 空帧路径整页替换（kept），重取引用
    assert page["ts"] == 1010.0
    assert page["last_empty_seen"] == 1010.0
    assert page["content_ts"] == 1000.0, "空帧不推进内容时刻"
    snap2 = svc.get_daban_list(8)
    assert snap2["content_ts"] == 1000.0
    assert snap2["items"][0]["content_ts"] == 1000.0
    clock["v"] = 1020.0
    _feed_daban_page(svc, monkeypatch, items=[{"stock_id": "300001", "name": "a2"}])
    assert svc._daban_lists[8][0]["content_ts"] == 1020.0, "非空回包推进内容时刻"


def test_stockless_items_frame_treated_as_empty(svc, in_window, monkeypatch):
    """items 非空但全部缺 stock_id 的回包按空帧同一判据：计入空帧、不覆盖非空缓存、
    不推进 content_ts（观测与缓存抑制同源）。"""
    import backend.services.kpl_collector_service as KS
    clock = {"v": 1000.0}
    monkeypatch.setattr(KS.time, "time", lambda: clock["v"])
    _feed_daban_page(svc, monkeypatch, items=[{"stock_id": "300001", "name": "a"}])
    clock["v"] = 1010.0
    _feed_daban_page(svc, monkeypatch, items=[{"name": "no_id"}])
    page = svc._daban_lists[8][0]
    assert page["items"][0]["stock_id"] == "300001"   # 缓存未被无 id 帧覆盖
    assert page["content_ts"] == 1000.0
    assert page["last_empty_seen"] == 1010.0
    st = svc._daban_refresh_stats
    assert st["cycle_pages"] == 2 and st["empty_frames"] == 1


def test_content_ts_absent_old_page_not_fabricated(svc, monkeypatch):
    """旧缓存页无 content_ts → 条目不带该字段、快照级 content_ts=None（不可判新鲜，
    不回退 ts 冒充）。"""
    svc._daban_lists[8] = {0: {"pid_type": 8, "index": 0, "items": [
        {"stock_id": "300003", "name": "c"}], "max_size": 30, "date": "2026-12-05",
        "raw_len": 10, "ts": 500.0}}
    snap = svc.get_daban_list(8)
    assert snap["ok"] and snap["content_ts"] is None
    assert all("content_ts" not in it for it in snap["items"])
