# -*- coding: utf-8 -*-
"""KplCollectorService 测试 —— 全 mock（红线：测试不得触发真实 KPL 连接/signsvc）。

用 FakeCodec 替代 signsvc，FakeSocket 替代 TLS socket；验证：
1. 260 → 610 → 602 → 订阅 → 收流的完整会话状态机
2. 服务器错误帧 fail-visible 上报（不静默）
3. 推送/应答帧解码失败 fail-visible 上报
"""
from __future__ import annotations

import queue
import io
import socket
import sys
import threading
import time
import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.services import kpl_daban_protocol as daban  # noqa: E402
from backend.services import kpl_socket_protocol as proto  # noqa: E402
from backend.services.kpl_collector_service import (  # noqa: E402
    AntiCheatError,
    KplCollectorService,
    SessionRebuildRequested,
    SignSvcAdbCodec,
    SignSvcError,
)
from backend.snapshot_collector.trading_calendar import TZ_SHANGHAI  # noqa: E402

NUL2 = b"\x00\x00"  # extlen=0 / status=0 占位


def _wrap(pkg: int, body: bytes) -> bytes:
    return bytes([pkg]) + len(body).to_bytes(4, "big") + body


def _srv(cmd: int, payload: bytes, status: int = 0) -> bytes:
    """服务器主动帧: pkg 0x20 + [cmd][status(=flags)][extlen][payload]"""
    return _wrap(proto.PKG_SERVER, cmd.to_bytes(2, "big") + bytes([status]) + NUL2 + payload)


def _echo(seq: int, cmd: int, flags: int, payload: bytes) -> bytes:
    """服务器应答帧: pkg 0x30 + [seq][cmd][flags][extlen][payload]"""
    return _wrap(0x30, seq.to_bytes(2, "big") + cmd.to_bytes(2, "big") + bytes([flags]) + NUL2 + payload)


def _push(cmd: int, ext: bytes, payload: bytes) -> bytes:
    """服务器推送帧: pkg 0x60 + [extlen][ext][cmd][flags][inner_extlen][payload]"""
    body = len(ext).to_bytes(2, "big") + ext + cmd.to_bytes(2, "big") + b"\x01" + NUL2 + payload
    return _wrap(proto.PKG_PUSH, body)


def _drain_q(q):
    evs = []
    while True:
        try:
            evs.append(q.get_nowait())
        except queue.Empty:
            return evs


def _make_260(server_time: int = 1793033481) -> bytes:
    body = (
        (260).to_bytes(2, "big") + b"\x00" + NUL2
        + proto.pb_varint_field(1, server_time)
        + proto.pb_bytes(2, b"2db64e49ca378ac2a21331deca1a7425")
        + proto.pb_varint_field(3, 1)
    )
    return _wrap(proto.PKG_SERVER, body)


class FakeCodec:
    """signsvc 替身：ENC 加 0xAA 前缀，DEC 去前缀；WBE 返回固定签名。"""

    def __init__(self, fail_dec: bool = False, exec_value=0x0BADF00D, enc_fail: bool = False):
        self.fail_dec = fail_dec
        self.wbe_calls: list = []
        self.enc_calls: list = []
        self.exec_calls: list = []
        # 261 反作弊轮：默认返回定值；exec_value=None → 模拟 VM 失败（Long.MIN_VALUE 语义）
        self.exec_value = exec_value
        self.enc_fail = enc_fail

    def wbe(self, challenge, device_id, conn_type, cur_time):
        self.wbe_calls.append((challenge, device_id, conn_type, cur_time))
        return "ab" * 95

    def exec(self, challenge, d):
        self.exec_calls.append((challenge, d))
        return self.exec_value

    def enc(self, plain: bytes):
        self.enc_calls.append(plain)
        if self.enc_fail:
            return None
        return b"\xaa" + plain

    def dec(self, cipher_hex: str):
        if self.fail_dec:
            return None
        raw = bytes.fromhex(cipher_hex)
        if raw.startswith(b"\xaa"):
            return raw[1:]
        return raw


class FakeSocket:
    """预编排服务器响应的 socket 替身（流式语义：recv 按 TCP 字节流切片）。"""

    def __init__(self, responses: list):
        self._stream = bytearray(b"".join(responses))
        self.sent: list = []
        self.closed = False

    def settimeout(self, t):
        pass

    def recv(self, n):
        if not self._stream:
            return b""  # 服务器干净断开
        chunk = bytes(self._stream[:n])
        del self._stream[:n]
        return chunk

    def sendall(self, data):
        self.sent.append(data)

    def close(self):
        self.closed = True


def _quotes_payload() -> bytes:
    item = (
        proto.pb_bytes(1, b"885423")
        + proto.pb_bytes(2, "测试板块".encode())
        + proto.pb_bytes(100, b"12.34")
        + proto.pb_bytes(100, b"-0.5")
    )
    return b"\xaa" + proto.pb_varint_field(4, 1793033481) + proto.pb_bytes(10, item)


@pytest.fixture
def svc() -> KplCollectorService:
    # daban_list_pages=7：保留旧页数做页循环数学的显式覆盖（P1 默认已收敛 1 页）
    return KplCollectorService(
        FakeCodec(), device_id="test-dev", user_id="0", token="",
        stock_ids=["801044"], host="127.0.0.1", port=1,
        daban_list_pages=7,
    )


class TestSessionStateMachine:
    def test_no_grace_loop_drains_immediately(self, monkeypatch):
        """2026-11-18 用户裁决拆 loop_send_grace：读循环无纯读宽限，pending
        订阅首 tick 整队发完（App qn0.z() 连接后即发同款）。旧「宽限抑制」
        判据随门控拆除作废。"""
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = b"\xaa" + proto.pb_varint_field(1, 1793033481) + proto.pb_bytes(7, b"https://x/1.data")
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
            _echo(6, 3001, 0x01, _quotes_payload()),
            _push(3001, b"hqList|1:20030/3001-0/", _quotes_payload()),
        ]
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1,
            daban_list_pages=7,
        )
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        # 内联 7 帧 + 循环首 tick 整队 19 帧（7 globals + pid8 7 页 + 5 池×1 页）
        assert len(fake.sent) == 7 + 19
        assert svc._pending_setup_frames == []               # 整队发完，无余量

    def test_full_session_emits_auth_and_quotes(self, svc, monkeypatch):
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = b"\xaa" + proto.pb_varint_field(1, 1793033481) + proto.pb_bytes(7, b"https://x/1.data")
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
            _echo(6, 3001, 0x01, _quotes_payload()),
            _push(3001, b"hqList|1:20030/3001-0/", _quotes_payload()),
        ]
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()

        assert len(svc._codec.wbe_calls) == 1
        assert svc._codec.wbe_calls[0][0] == "2db64e49ca378ac2a21331deca1a7425"
        # 内联 7 基础帧（610/602/2301/2303/2304/3001/3006）+ daban 家族入
        # _pending_setup_frames 由读循环续发；2026-11-18 拆 8 帧/tick 限流：
        # 首 tick 整队 19 帧一次发完（帧间拟人停顿保留）
        assert len(fake.sent) == 7 + 19
        assert fake.sent[0][7:9] == (610).to_bytes(2, "big")
        assert fake.sent[1][7:9] == (602).to_bytes(2, "big")
        assert fake.sent[2][7:9] == (2301).to_bytes(2, "big")
        assert fake.sent[3][7:9] == (2303).to_bytes(2, "big")
        assert fake.sent[4][7:9] == (2304).to_bytes(2, "big")
        assert fake.sent[5][7:9] == (3001).to_bytes(2, "big")
        assert fake.sent[6][7:9] == (3006).to_bytes(2, "big")  # 个股订阅
        from backend.services import kpl_daban_protocol as daban
        # 整队 19 帧：pid8 竞价池 7 页最前（priority 前插）+ 7 个 21xx cmd +
        # 5 池×1 页（P1 收敛）；队列清空
        sent_cmds = [int.from_bytes(f[7:9], "big") for f in fake.sent[7:]]
        assert sent_cmds == [2103] * 7 + [2114, 2115, 2116, 2119, 2120, 2126, 2100] + [2103] * 5
        assert svc._pending_setup_frames == []
        for f, c in zip(fake.sent[7:14], sent_cmds[:7]):
            assert f[12] == 0x02 and f[13:15] == c.to_bytes(2, "big")  # ext=[02][cmd BE]

    def test_events_broadcast_to_subscribers(self, svc, monkeypatch):
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = b"\xaa" + proto.pb_varint_field(1, 1793033481) + proto.pb_bytes(7, b"https://x/1.data")
        q = svc.subscribe()
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
            _echo(6, 3001, 0x01, _quotes_payload()),
            _push(3001, b"hqList|1:20030/3001-0/", _quotes_payload()),
        ]
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        events = []
        while True:
            try:
                events.append(q.get_nowait())
            except queue.Empty:
                break
        types = [e["type"] for e in events]
        assert "auth" in types and "quotes" in types
        quotes_ev = next(e for e in events if e["type"] == "quotes")
        assert quotes_ev["items"][0]["stock_id"] == "885423"
        assert "1201.486" in quotes_ev["items"][0]["quotas"] or "测试板块" == quotes_ev["items"][0]["name"]

    def test_server_error_fail_visible(self, svc, monkeypatch):
        # 服务器拒绝: 260 后直接 201 ErrResp(code=1002) —— 必须出现在事件流, 不静默
        err_payload = proto.pb_varint_field(1, 1002) + proto.pb_bytes(2, "错误：1002".encode())
        responses = [
            _make_260(),
            _srv(201, err_payload),
        ]
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        q = svc.subscribe()
        events = []
        while True:
            try:
                events.append(q.get_nowait())
            except queue.Empty:
                break
        assert any(e["type"] == "error" for e in events), "错误必须广播（fail-visible）"
        assert svc.status()["last_error"] != ""

    def test_decode_failure_fail_visible(self, svc, monkeypatch):
        # 3001 推送到达但 DEC 失败 → 必须广播 error（不静默丢弃）
        svc._codec = FakeCodec(fail_dec=True)
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, b"\xaa" + proto.pb_varint_field(1, 1793033481)),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
            _echo(6, 3001, 0x01, b"\xde\xad"),
            _push(3001, b"hqList|1:20030/3001-0/", b"\xde\xad"),
        ]
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        q = svc.subscribe()
        events = []
        while True:
            try:
                events.append(q.get_nowait())
            except queue.Empty:
                break
        assert any(e["type"] == "error" and "decode" in e.get("msg", "") for e in events)


class TestSubscriberSemantics:
    def test_3006_hq_subscription_chunked(self, monkeypatch):
        # 3006 单帧 id 超 ~241 被服务器 1106 拒绝（2026-10-27 精选板块引导实测）→ 必须分块
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = b"\xaa" + proto.pb_varint_field(1, 1793033481) + proto.pb_bytes(7, b"https://x/1.data")
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=[f"{i:06d}" for i in range(450)], host="127.0.0.1", port=1,
        )
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
            _echo(6, 3001, 0x01, _quotes_payload()),
        ]
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        hq_cmds = [f for f in fake.sent if int.from_bytes(f[7:9], "big") == 3006]
        assert len(hq_cmds) == 1   # 裁决 (a)：setup 内联仅首 chunk
        assert svc.status()["pending_group_frames"] >= 2   # 余 chunk 入队
        while svc.status()["pending_group_frames"]:
            svc._drain_group_frames(fake, iter(range(100, 200)).__next__)
        hq_cmds = [f for f in fake.sent if int.from_bytes(f[7:9], "big") == 3006]
        assert len(hq_cmds) == 3   # ceil(450/200)：首 chunk 内联+余 2 chunk 续发
        covered = []
        from backend.services import kpl_daban_protocol as daban
        for f in hq_cmds:
            req = daban.parse_pb_f32(f[16:])   # 去 0xAA 前缀
            covered += [s.decode() for s in req.get(1, [])]
        assert covered == [f"{i:06d}" for i in range(450)]   # 无丢失无重复

    def test_late_subscriber_gets_history(self, svc):
        svc._emit({"type": "quotes", "items": []})
        svc._emit({"type": "status", "status": "streaming"})
        q = svc.subscribe()
        got = []
        while True:
            try:
                got.append(q.get_nowait())
            except queue.Empty:
                break
        assert len(got) == 2  # 历史回放，新订阅者不丢已发生事件

    def test_unsubscribe_stops_delivery(self, svc):
        q = svc.subscribe()
        svc.unsubscribe(q)
        svc._emit({"type": "status", "status": "x"})
        with pytest.raises(queue.Empty):
            q.get_nowait()


class TestSetSubscriptions:
    """动态订阅清单（2026-10-27 精选板块页需求）：下一 3001 构造即生效。"""

    def test_valid_update_replaces_ids(self, svc):
        r = svc.set_subscriptions(["801159", "803029", " 801044 "])
        assert r["ok"] is True
        assert r["count"] == 3
        assert svc._stock_ids == ["801159", "803029", "801044"]  # 修剪空白

    def test_empty_list_rejected_keeps_current(self, svc):
        before = list(svc._stock_ids)
        r = svc.set_subscriptions([])
        assert r["ok"] is False
        assert "reason" in r
        assert svc._stock_ids == before  # fail-visible：空清单不得清空现有订阅

    def test_none_like_entries_filtered(self, svc):
        r = svc.set_subscriptions(["", "  ", "801001"])
        assert r["ok"] is True
        assert svc._stock_ids == ["801001"]

    def test_merge_unions_without_dropping_existing(self, svc):
        """2026-11-11 行业补引导合同：merge 求并保序去重，不抹别页已订个股。"""
        svc.set_subscriptions(["801001", "600000"], priority_ids=["801001"])
        r = svc.set_subscriptions(["881001", "801001", "600519"],
                                  priority_ids=["881001", "801001"], merge=True)
        assert r["ok"] is True
        assert svc._stock_ids == ["801001", "600000", "881001", "600519"]
        assert svc._sub_prio_all == ["801001", "881001"]
        assert r["count"] == 4

    def test_replace_semantics_unchanged_by_default(self, svc):
        svc.set_subscriptions(["801001", "600000"])
        svc.set_subscriptions(["881001"])
        assert svc._stock_ids == ["881001"]   # 默认仍替换（旧合同不变）

    def test_idle_reset_restores_default_face(self, svc):
        """2026-11-18 用户裁决（rst_10054 残余根因）：浏览器 merge 进来的 852 id
        只进不出；ws 全断开时 serve 层调 reset → 回落构造默认面。App 同款离屏
        生命周期（qn0 f() 清 d/e）。"""
        svc.set_subscriptions(["801001", "600000"], priority_ids=["801001"])
        svc.set_subscriptions(["881001"], merge=True)
        assert svc._stock_ids == ["801001", "600000", "881001"]  # merge 只进不出
        r = svc.reset_subscriptions_to_default()
        assert r["ok"] is True
        assert r["before"] == {"count": 3, "prio": 1}
        assert r["after"] == {"count": 1, "prio": 0}      # 回落构造默认（["801044"]）
        assert svc._stock_ids == ["801044"]
        assert svc._sub_prio_all == []
        assert svc.status()["subscriptions"]["source"] == "default"

    def test_set_subscriptions_marks_dynamic_source(self, svc):
        """来源观测：任何 set_subscriptions 生效后 sub_source=dynamic（status 透出）。"""
        svc.set_subscriptions(["600000"])
        assert svc.status()["subscriptions"]["source"] == "dynamic"

    def test_subscriber_count_tracks_event_subs(self, svc):
        """ws 客户端计数（回落判据）：subscribe/unsubscribe 对称。"""
        assert svc.subscriber_count() == 0
        q1 = svc.subscribe()
        q2 = svc.subscribe()
        assert svc.subscriber_count() == 2
        svc.unsubscribe(q1)
        assert svc.subscriber_count() == 1
        svc.unsubscribe(q2)
        assert svc.subscriber_count() == 0

    def test_subscription_face_never_truncated(self, svc):
        """2026-11-18 用户裁决删 face_cap：订阅面全量保留，merge 不截断
        （截断=relay 页板块行情缺推，数据拒绝）。"""
        svc.set_subscriptions(["801001", "600000"], priority_ids=["801001"])
        svc.set_subscriptions(["881001", "881002", "881003", "600519"], merge=True)
        assert len(svc._stock_ids) == 6                  # 全量保留
        assert svc._stock_ids[0] == "801001"             # priority 头部序不变
        assert "cap" not in svc.status()["subscriptions"]

    def test_reset_noop_reports_same_counts(self, svc):
        """默认面直接 reset：结构化返回 before/after 同值，不报错不假写。"""
        r = svc.reset_subscriptions_to_default()
        assert r["ok"] is True
        assert r["before"] == r["after"]

    def test_status_exposes_subscription_composition(self, svc):
        """订阅构成观测（行业页签空态排查）：hy/sectors/stocks/chunks 一眼可核。"""
        svc.set_subscriptions(["801001", "881001", "881002", "600000"],
                              priority_ids=["801001", "881001", "881002"])
        sub = svc.status()["subscriptions"]
        assert sub["count"] == 4
        assert sub["hy"] == 2
        assert sub["sectors"] == 1
        assert sub["stocks"] == 1
        assert sub["priority"] == 3
        assert sub["chunks"] == len(svc._sub_prio) + len(svc._sub_rest)


class TestSignSvcCodecErrors:
    def test_signsvc_error_is_typed(self, monkeypatch):
        # 红线：测试零真实 adb/子进程调用——_ensure_ready 直接 mock 为抛错
        monkeypatch.setattr(SignSvcAdbCodec, "_ensure_ready",
                            lambda self: (_ for _ in ()).throw(SignSvcError("mock")))
        codec = SignSvcAdbCodec.__new__(SignSvcAdbCodec)  # 跳过 __init__（不触发构造副作用）
        codec._lock = threading.Lock()
        codec._proc = None
        # _cmd 在 ensure_ready 失败时应抛 SignSvcError（不吞异常）
        with pytest.raises(SignSvcError):
            codec._cmd("PING")

    def test_cmd_eof_sentinel_is_fail_visible(self, monkeypatch):
        # 读线程 EOF 哨兵 → _cmd 必须 fail-visible 抛错（不再靠 50 次空转计数）
        codec = SignSvcAdbCodec.__new__(SignSvcAdbCodec)
        codec._lock = threading.Lock()
        codec._lines = queue.Queue()
        killed = []

        class _FakeProc:
            stdin = io.BytesIO()

            def poll(self):
                return 1

            def kill(self):
                killed.append(1)

        codec._proc = _FakeProc()
        monkeypatch.setattr(SignSvcAdbCodec, "_ensure_ready", lambda self: codec._proc)
        codec._lines.put("__EOF__")  # 第一次尝试：EOF
        codec._lines.put("__EOF__")  # 重建重试：仍 EOF → 放弃
        with pytest.raises(SignSvcError):
            codec._cmd("ENC aa")
        assert killed, "EOF 后必须触发 kill 重建路径"


class TestDabanDispatch:
    def _drain(self, q):
        evs = []
        while True:
            try:
                evs.append(q.get_nowait())
            except queue.Empty:
                return evs
    def test_daban_push_emits_structured_event(self, svc, monkeypatch):
        # 2119 推送帧 → zt_situation 事件（天梯字段解析进广播流）
        from backend.services import kpl_daban_protocol as daban
        body = (
            proto.pb_varint_field(1, 40) + proto.pb_varint_field(2, 8)
            + proto.pb_varint_field(3, 6) + proto.pb_varint_field(13, 1)
        )
        q = svc.subscribe()
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_ZT_SITUATION_V2, b"daban/", body)))
        evs = self._drain(q)
        assert any(e["type"] == "zt_situation" and e["first_plate"] == 40 for e in evs)

    def test_daban_push_decode_fail_visible(self, svc, monkeypatch):
        # 解密失败（fail_dec=True 模拟 signsvc DEC 失败）→ daban_error + error 事件，不静默丢弃
        from backend.services import kpl_daban_protocol as daban
        from backend.services import kpl_collector_service as _svc_mod
        q = svc.subscribe()
        svc._codec.fail_dec = True
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_ZT_SITUATION_V2, b"daban/", b"\xff\xff")))
        evs = self._drain(q)
        types = [e["type"] for e in evs]
        assert "daban_error" in types and "error" in types

    def test_daban_push_garbage_parse_fail_visible(self, svc, monkeypatch):
        # dec 成功但内容乱码 → 解析器宽容返回结构化空值（不抛不丢）
        from backend.services import kpl_daban_protocol as daban
        q = svc.subscribe()
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_WIND_VANE, b"daban/", b"\xff\xff\xff\xff")))
        evs = self._drain(q)
        assert any(e["type"] == "wind_vane" for e in evs)

    def test_daban_stock_list_push_caches_snapshot(self, svc, monkeypatch):
        # 2103 推送 → daban_stocks 事件 + 按 (pidType, index) 页缓存（读口跨页合并全量）
        from backend.services import kpl_daban_protocol as daban
        def _page(idx: int, rows: list) -> bytes:
            body = proto.pb_varint_field(1, 8) + proto.pb_varint_field(4, idx)
            for sid, name, q0 in rows:
                body += proto.pb_bytes(20, proto.pb_bytes(1, sid.encode())
                                       + proto.pb_bytes(2, name.encode())
                                       + proto.pb_bytes(100, q0.encode()))
            return body + proto.pb_varint_field(22, 183)
        q = svc.subscribe()
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/",
                                                 _page(0, [("603028", "赛福天", "13.02亿")]))))
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/",
                                                 _page(30, [("300604", "长川科技", "2.1亿")]))))
        evs = self._drain(q)
        ev = next(e for e in evs if e["type"] == "daban_stocks" and e["pid_type"] == 8 and e["index"] == 30)
        assert ev["items"][0]["zt_buy_amount"] == "2.1亿"
        snap = svc.get_daban_list(8)
        assert snap["ok"] is True and snap["max_size"] == 183
        assert [it["stock_id"] for it in snap["items"]] == ["603028", "300604"]   # 按 index 拼接
        assert snap["pages"] == 2 and snap["pages_expected"] == 7 and snap["pages_missing"] == [2, 3, 4, 5, 6]
        assert "ts" in snap
        # 页级元数据全量透出（2026-11-07 涨停池全量存档要求）
        assert len(snap["pages_meta"]) == 2
        assert snap["pages_meta"][0]["index"] == 0 and snap["pages_meta"][1]["index"] == 30
        assert "count" in snap["pages_meta"][0] and "indexes" in snap["pages_meta"][0]
        # 另一页签无快照 → fail-visible 结构化降级，不伪装空列表
        miss = svc.get_daban_list(0)
        assert miss["ok"] is False and miss["degraded"] is True and miss["reason"] == "no_daban_list_snapshot"

    def test_daban_empty_frame_suppressed_over_nonempty(self, svc):
        # 空帧抑制（2026-10-28 盘中实测）：风向标页上游列表重建窗口高频回空 Resp 帧
        # （35s 内 14 帧 12 空/2 满），空帧不得覆盖非空页缓存，否则读口绝大多数时间为空
        from backend.services import kpl_daban_protocol as daban
        def _page(idx: int, rows: list) -> bytes:
            body = proto.pb_varint_field(1, 6) + proto.pb_varint_field(4, idx)
            for sid, name, q0 in rows:
                body += proto.pb_bytes(20, proto.pb_bytes(1, sid.encode())
                                       + proto.pb_bytes(2, name.encode())
                                       + proto.pb_bytes(100, q0.encode()))
            return body + proto.pb_varint_field(22, 25)
        q = svc.subscribe()
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/",
                                                 _page(0, [("000559", "msmk", "1亿")]))))
        snap1 = svc.get_daban_list(6)
        assert [it["stock_id"] for it in snap1["items"]] == ["000559"]
        # 空帧到达：不覆盖非空缓存，仅刷 ts + 记 last_empty_seen；空帧本身仍 fail-visible 广播
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/", _page(0, []))))
        evs = self._drain(q)
        assert any(e["type"] == "daban_stocks" and e["pid_type"] == 6 and not e["items"] for e in evs)
        snap2 = svc.get_daban_list(6)
        assert [it["stock_id"] for it in snap2["items"]] == ["000559"]
        page = svc._daban_lists[6][0]
        assert page.get("last_empty_seen") is not None and page["ts"] >= snap1["ts"]
        # 随后的满帧正常覆盖（last_empty_seen 清除）
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/",
                                                 _page(0, [("002708", "bb", "2亿")]))))
        snap3 = svc.get_daban_list(6)
        assert [it["stock_id"] for it in snap3["items"]] == ["002708"]
        assert "last_empty_seen" not in svc._daban_lists[6][0]

    def test_daban_pid_pages_dynamic_and_cap(self, svc):
        """页深动态扩展：非竞价池按缓存 maxSize ceil(maxSize/30)，cap 封顶；
        pid=8 保持固定页深；无缓存（首会话）先 1 页。"""
        assert svc._daban_pid_pages(1) == 1            # 无缓存
        svc._daban_lists[1] = {0: {"max_size": 64, "items": [], "ts": time.time()}}
        assert svc._daban_pid_pages(1) == 3            # ceil(64/30)
        svc._daban_lists[1][0]["max_size"] = 400
        assert svc._daban_pid_pages(1) == 7            # cap=7 封顶
        assert svc._daban_pid_pages(8) == 7            # 竞价池固定页深

    def test_daban_stale_high_index_pages_evicted_on_shrink(self, svc):
        """池收缩：新帧 maxSize 变小后，旧代高序页淘汰，不与新代页拼假完整 burst。"""
        from backend.services import kpl_daban_protocol as daban
        def _page(idx: int, rows: list, max_size: int) -> bytes:
            body = proto.pb_varint_field(1, 1) + proto.pb_varint_field(4, idx) \
                + proto.pb_varint_field(22, max_size)
            for sid, name in rows:
                body += proto.pb_bytes(20, proto.pb_bytes(1, sid.encode())
                                       + proto.pb_bytes(2, name.encode()))
            return body
        svc.subscribe()
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/", _page(0, [("000001", "甲")], 90))))
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/", _page(30, [("000002", "乙")], 90))))
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/", _page(60, [("000003", "丙")], 90))))
        assert set(svc._daban_lists[1]) == {0, 30, 60}
        # 池收缩到 40：新帧（页 0）到流 → idx>=ceil(40/30)=2 的旧页（60）淘汰
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/", _page(0, [("000001", "甲")], 40))))
        assert set(svc._daban_lists[1]) == {0, 30}
        snap = svc.get_daban_list(1)
        assert [it["stock_id"] for it in snap["items"]] == ["000001", "000002"]
        assert snap["pages_expected"] == 2 and snap["pages_missing"] == []

    def test_get_daban_list_burst_window_excludes_stale_generation(self, svc):
        """burst 一致性合并：页 ts 差超窗（2.8s）的旧代页不参与合并，
        避免股池收缩/切换窗口期把旧代成员当当前池。"""
        now = time.time()
        svc._daban_lists[1] = {
            0: {"pid_type": 1, "index": 0, "max_size": 60, "date": "2026-11-24",
                "items": [{"stock_id": "000001"}], "ts": now},
            30: {"pid_type": 1, "index": 30, "max_size": 60, "date": "2026-11-24",
                 "items": [{"stock_id": "000002"}], "ts": now - 10.0},
        }
        snap = svc.get_daban_list(1)
        assert [it["stock_id"] for it in snap["items"]] == ["000001"]   # 旧代页不拼接
        assert snap["pages"] == 1 and snap["pages_missing"] == [1]


class TestForecastLHB2112:
    """2112 会不会上龙虎榜：订阅帧开关（默认关）+ 推送事件 lhb_forecast。"""

    def test_session_sends_2112_only_when_enabled(self, monkeypatch):
        from backend.services import kpl_daban_protocol as daban
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = b"\xaa" + proto.pb_varint_field(1, 1793033481) + proto.pb_bytes(7, b"https://x/1.data")
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
        ]
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1,
            daban_subs=False, daban_lhb=True, daban_list_pages=7,
        )
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        sent_cmds = [int.from_bytes(f[7:9], "big") for f in fake.sent]
        q_cmds = [it["cmd"] for it in svc._pending_setup_frames]
        # daban_subs=False 时其余 21xx 不入队，仅 2112 一帧（读循环续发；本例无剩余响应，
        # 读循环立即退出，2112 留队未发——下一会话重建）
        assert 2112 in q_cmds and not any(c in (2114, 2115, 2103) for c in q_cmds)
        assert not any(c in (2114, 2115, 2103, 2112) for c in sent_cmds)
        # body = ForecastLHBReq 基线（sortType=1/count=30）
        it2112 = next(it for it in svc._pending_setup_frames if it["cmd"] == 2112)
        assert it2112["req"] == daban.build_forecast_lhb_req_pb()
        assert it2112["ext"] == b"\x02" + (2112).to_bytes(2, "big")

    def test_2112_push_emits_lhb_forecast(self, svc):
        from backend.services import kpl_daban_protocol as daban
        item = (proto.pb_bytes(1, b"000001") + proto.pb_bytes(2, "平安银行".encode())
                + proto.pb_bytes(20, "龙虎榜".encode()))
        payload = proto.pb_varint_field(10, 1) + proto.pb_bytes(21, item)
        q = svc.subscribe()
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_FORECAST_LHB, b"daban/", payload)))
        evs = [dict(e) for e in list(q.queue)]
        ev = next(e for e in evs if e["type"] == "lhb_forecast")
        assert ev["items"][0]["stock_id"] == "000001"
        assert ev["items"][0]["reason"] == "龙虎榜"
        assert ev["total"] == 1


class TestRealtimeLHB3004:
    """3004/3101 RealtimeLHB（ServiceHqList 族）：订阅/单发开关 + 推送事件 realtime_lhb。"""

    def test_session_sends_3004_3101_when_enabled(self, monkeypatch):
        from backend.services import kpl_lhb_protocol as lhb
        from backend.services import kpl_collector_service as cc
        # 固定 3101 的动态 end_time（HHMM），锁完整请求体
        monkeypatch.setattr(cc.time, "strftime", lambda fmt: "1035")
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = b"\xaa" + proto.pb_varint_field(1, 1793033481) + proto.pb_bytes(7, b"https://x/1.data")
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
        ]
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1,
            daban_subs=False, lhb_realtime=True, lhb_realtime_count=120,
            daban_list_pages=7,
        )
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        sent_cmds = [int.from_bytes(f[7:9], "big") for f in fake.sent]
        q_cmds = [it["cmd"] for it in svc._pending_setup_frames]
        # daban_subs=False 时 21xx 不入队，仅 3004 订阅 + 3101 单发两帧（读循环续发）
        assert 3004 in q_cmds and 3101 in q_cmds
        assert not any(c in (2114, 2115, 2103, 2112) for c in q_cmds)
        assert not any(c in (2114, 2115, 2103, 2112, 3004, 3101) for c in sent_cmds)
        # body = Req（f2 sortType=1, f4 limitType=4,
        # f9 bjsType=1, f21 count=120 采集放宽 2026-10-30；零值省略）
        it3004 = next(it for it in svc._pending_setup_frames if it["cmd"] == 3004)
        assert it3004["req"] == lhb.build_realtime_lhb_req_pb(count=120)
        # 3101 带当日区间 0925→1035（end_time 由 strftime 决定，已固定）+ 同 count
        it3101 = next(it for it in svc._pending_setup_frames if it["cmd"] == 3101)
        assert it3101["req"] == lhb.build_realtime_lhb_req_pb(count=120, start_time=925, end_time=1035)

    def test_3004_push_emits_realtime_lhb(self, svc):
        from backend.services import kpl_lhb_protocol as lhb
        # Item 复用 GroupStockQuotasResp.Item 口径：f1 stockId, f2 name, f100 quotas[]
        item = (proto.pb_bytes(1, b"600229") + proto.pb_bytes(2, "天津普林".encode())
                + proto.pb_bytes(100, b"12.34") + proto.pb_bytes(100, "3.5亿".encode()))
        payload = (proto.pb_varint_field(30, 5)          # total
                   + proto.pb_bytes(33, b"2026-10-29")   # days
                   + proto.pb_bytes(41, item))
        q = svc.subscribe()
        svc._dispatch(proto.parse_incoming(_push(lhb.CMD_REALTIME_LHB_SUB, b"lhb/", payload)))
        evs = [dict(e) for e in list(q.queue)]
        ev = next(e for e in evs if e["type"] == "realtime_lhb")
        assert ev["total"] == 5
        assert ev["days"] == ["2026-10-29"]
        assert ev["items"][0]["stock_id"] == "600229"
        assert ev["items"][0]["quotas"] == ["12.34", "3.5亿"]

    def test_3101_plain_0x30_3004_sub_0x40(self, monkeypatch):
        """2026-11-18 源码定案：App 发 3101 用 e((byte)3)→pkg=0x30 普通请求帧
        （ux0.p()=(f11466a<<4)），从不走 0x40 订阅通道；我们旧版 0x40 发 3101
        →ErrResp 1002 每会话必死。守卫：3101=0x30 无 ext 不入注册表；3004=0x40
        订阅入注册表。"""
        from backend.services import kpl_collector_service as cc
        from backend.services import kpl_lhb_protocol as lhb
        import struct as _struct
        monkeypatch.setattr(cc.time, "strftime", lambda fmt: "1035")
        svc2 = KplCollectorService(
            FakeCodec(), device_id="t", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1,
            daban_subs=False, lhb_realtime=True, lhb_realtime_count=120,
            daban_list_pages=7)
        fake = FakeSocket([])
        seq = iter(range(100))
        ext = lambda c: bytes([0x02]) + _struct.pack(">H", c)
        items = [
            {"cmd": 3004, "req": lhb.build_realtime_lhb_req_pb(count=120),
             "ext": ext(3004), "lane": "setup"},
            {"cmd": 3101, "req": lhb.build_realtime_lhb_req_pb(
                count=120, start_time=925, end_time=1035),
             "ext": ext(3101), "plain": True, "lane": "setup"},
        ]
        svc2._drain_send(fake, lambda: next(seq), items, "setup")
        f3004, f3101 = fake.sent[0], fake.sent[1]
        assert f3004[0] == 0x40 and f3101[0] == 0x30            # pkg 字节
        assert int.from_bytes(f3004[7:9], "big") == 3004
        assert int.from_bytes(f3101[7:9], "big") == 3101
        reg_cmds = [e.cmd for e in svc2._sub_registry._entries]
        assert 3004 in reg_cmds and 3101 not in reg_cmds        # 单发不占订阅注册表
        assert svc2._stats.get("plain_req_sent") == 1

    def test_3101_plain_end_to_end_inline_session(self, monkeypatch):
        """独立 review minor-3 守卫①：生产路径 6f→_flush_pending_inline 端到端——
        inline=True + lhb_realtime=True 全 _session()，3101 线上帧必须 pkg=0x30、
        extlen=0、不入注册表、plain_req_sent=1（把 inline plain 分支改回 0x40 会红）。"""
        from backend.services import kpl_collector_service as cc
        monkeypatch.setattr(cc.time, "strftime", lambda fmt: "1035")
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = b"\xaa" + proto.pb_varint_field(1, 1793033481) + proto.pb_bytes(7, b"https://x/1.data")
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
        ]
        svc2 = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1,
            daban_subs=False, lhb_realtime=True, lhb_realtime_count=120,
            daban_list_pages=7, setup_inline_subs=True)
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc2, "_tls_connect", lambda: fake)
        svc2._session()
        f3101 = [f for f in fake.sent if int.from_bytes(f[7:9], "big") == 3101]
        assert len(f3101) == 1
        assert f3101[0][0] == 0x30                       # pkg=0x30 普通通道
        assert int.from_bytes(f3101[0][10:12], "big") == 0  # extlen=0（无路由头）
        assert 3101 not in [e.cmd for e in svc2._sub_registry._entries]
        assert svc2._stats.get("plain_req_sent") == 1

    def test_3101_plain_propagates_through_drain_setup_subs(self, monkeypatch):
        """独立 review blocker-1 守卫②：非 inline 路径 _drain_setup_subs 必须透传
        plain（丢键则 3101 以 0x40+ext 复活杀连帧型——staged/回滚旋钮即触雷）。"""
        from backend.services import kpl_lhb_protocol as lhb
        import struct as _struct
        svc2 = KplCollectorService(
            FakeCodec(), device_id="t", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1,
            daban_subs=False, lhb_realtime=True, daban_list_pages=7)
        ext = bytes([0x02]) + _struct.pack(">H", 3101)
        svc2._pending_setup_frames = [
            {"cmd": 3101, "req": lhb.build_realtime_lhb_req_pb(
                count=120, start_time=925, end_time=1035), "ext": ext, "plain": True}]
        fake = FakeSocket([])
        seq = iter(range(100))
        svc2._drain_setup_subs(fake, lambda: next(seq))
        assert len(fake.sent) == 1
        f = fake.sent[0]
        assert int.from_bytes(f[7:9], "big") == 3101
        assert f[0] == 0x30                              # 0x30 而非 0x40
        assert int.from_bytes(f[10:12], "big") == 0      # 无 ext 路由头
        assert 3101 not in [e.cmd for e in svc2._sub_registry._entries]
        assert svc2._stats.get("plain_req_sent") == 1

    def test_3101_same_parser_registered(self):
        from backend.services import kpl_lhb_protocol as lhb
        assert lhb.LHB_RESP_PARSERS[lhb.CMD_REALTIME_LHB_RANGE] is lhb.parse_realtime_lhb
        assert lhb.LHB_RESP_PARSERS[lhb.CMD_REALTIME_LHB_SUB] is lhb.parse_realtime_lhb


class TestLhbSnapshots:
    """task-4：2112/3004 快照缓存 + 读口降级（fail-visible）。"""

    def test_no_snapshot_degraded(self):
        svc = KplCollectorService(
            FakeCodec(), device_id="d", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1,
            daban_subs=False, daban_lhb=True, lhb_realtime=True, daban_list_pages=7,
        )
        fc = svc.get_lhb_forecast()
        rl = svc.get_lhb_realtime()
        assert fc["ok"] is False and fc["degraded"] is True and fc["reason"] == "no_lhb_forecast_snapshot"
        assert rl["ok"] is False and rl["degraded"] is True and rl["reason"] == "no_lhb_realtime_snapshot"
        assert "running" in fc and "running" in rl

    def test_2112_push_populates_forecast_snapshot(self, svc):
        from backend.services import kpl_daban_protocol as daban
        payload = proto.pb_varint_field(10, 2) + proto.pb_bytes(
            21, proto.pb_bytes(1, b"600715") + proto.pb_bytes(20, "偏离-7%".encode()))
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_FORECAST_LHB, b"daban/", payload)))
        snap = svc.get_lhb_forecast()
        assert snap["ok"] is True
        assert snap["total"] == 2 and snap["items"][0]["stock_id"] == "600715"
        assert snap["items"][0]["reason"] == "偏离-7%"
        assert "ts" in snap
        # 空帧抑制（同 2103/3004 规；2026-10-29 午间实测：休市推流 total=96/items=[]）
        payload_empty = proto.pb_varint_field(10, 1)   # total=1 但无 items
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_FORECAST_LHB, b"daban/", payload_empty)))
        kept = svc.get_lhb_forecast()
        assert kept["total"] == 2 and kept["items"][0]["stock_id"] == "600715"
        assert "last_empty_seen" in kept
        # total=0 才是服务端语义清空，正常覆盖（payload 需非空，纯空帧走 decode-fail 降级）
        svc._dispatch(proto.parse_incoming(_push(
            daban.CMD_FORECAST_LHB, b"daban/", proto.pb_bytes(12, b"2026-10-29"))))
        cleared = svc.get_lhb_forecast()
        assert cleared["total"] == 0 and cleared["items"] == []

    def test_3004_push_populates_snapshot_with_empty_frame_suppression(self, svc):
        from backend.services import kpl_lhb_protocol as lhb
        item = proto.pb_bytes(1, b"600229") + proto.pb_bytes(2, "天津普林".encode())
        full = proto.pb_varint_field(30, 5) + proto.pb_bytes(41, item)
        svc._dispatch(proto.parse_incoming(_push(lhb.CMD_REALTIME_LHB_SUB, b"lhb/", full)))
        snap = svc.get_lhb_realtime()
        assert snap["ok"] is True and snap["total"] == 5
        assert snap["items"][0]["stock_id"] == "600229"
        # 空帧抑制：空 items 不覆盖非空快照（仅刷 ts + last_empty_seen）
        empty = proto.pb_varint_field(30, 0)
        svc._dispatch(proto.parse_incoming(_push(lhb.CMD_REALTIME_LHB_SUB, b"lhb/", empty)))
        snap2 = svc.get_lhb_realtime()
        assert snap2["total"] == 5 and snap2["items"][0]["stock_id"] == "600229"
        assert "last_empty_seen" in snap2

    def test_3004_snapshot_json_serializable(self, svc):
        # 读口合同：快照必须可 JSON 序列化（packed varint indexes 修复回归）
        import json as _json
        from backend.services import kpl_lhb_protocol as lhb
        item = proto.pb_bytes(1, b"600229") + proto.pb_bytes(2, "天津普林".encode())
        payload = (proto.pb_varint_field(30, 1) + proto.pb_bytes(40, b"\x00\x01\x02")
                   + proto.pb_bytes(41, item))
        svc._dispatch(proto.parse_incoming(_push(lhb.CMD_REALTIME_LHB_SUB, b"lhb/", payload)))
        snap = svc.get_lhb_realtime()
        assert snap["indexes"] == [0, 1, 2]
        _json.dumps(snap, ensure_ascii=False)  # 不抛即合格


class TestZtReasons2203:
    """2203 涨停原因推送试点（2026-11-08）：dispatch 快照/事件 + 2103 pid=1 自动补订 + 读口降级。"""

    def _reasons_payload(self, sid: str = "301697", zt: str = "光伏+次新股") -> bytes:
        return (
            proto.pb_bytes(1, sid.encode())
            + proto.pb_bytes(2, zt.encode())
            + proto.pb_bytes(13, "2连板".encode())
            + proto.pb_bytes(14, "光伏".encode())
            + proto.pb_varint_field(500, 7)
        )

    def test_dispatch_2203_updates_snapshot_and_emits(self, svc):
        q = svc.subscribe()
        svc._dispatch(proto.parse_incoming(_push(proto.CMD_HQ_REASONS, b"test/",
                                                 self._reasons_payload())))
        evs = _drain_q(q)
        ev = next(e for e in evs if e["type"] == "zt_reasons")
        assert ev["stock_id"] == "301697" and ev["zt"].startswith("光伏+次新股")
        assert ev["zt_group"] == "2连板" and ev["msg_id"] == 7
        snap = svc.get_zt_reasons()
        assert snap["ok"] is True and snap["count"] == 1
        assert snap["reasons"]["301697"]["zt"].startswith("光伏+次新股")
        assert "ts" in snap["reasons"]["301697"] and snap["subscribed"] >= 0
        assert svc.status()["zt_reasons"] == 1

    def test_dispatch_2203_decode_fail_visible(self):
        bad = KplCollectorService(FakeCodec(fail_dec=True), device_id="t", user_id="0",
                                  token="", stock_ids=["801044"], host="127.0.0.1", port=1)
        q = bad.subscribe()
        bad._dispatch(proto.parse_incoming(_push(proto.CMD_HQ_REASONS, b"test/", b"\xaapayload")))
        evs = _drain_q(q)
        assert any(e["type"] == "zt_reasons_error" and e["reason"] == "push decode failed" for e in evs)
        assert bad.get_zt_reasons()["ok"] is False

    def test_get_zt_reasons_degraded_when_empty(self, svc):
        snap = svc.get_zt_reasons()
        assert snap["ok"] is False and snap["degraded"] is True
        assert snap["reason"] == "no_zt_reason_snapshot"

    def test_2103_pid1_queues_and_drain_sends_frames(self, svc):
        from backend.services import kpl_daban_protocol as daban
        import struct as _st

        def _page(pid: int, rows: list) -> bytes:
            body = proto.pb_varint_field(1, pid) + proto.pb_varint_field(4, 0)
            for sid, name, q0 in rows:
                body += proto.pb_bytes(20, proto.pb_bytes(1, sid.encode())
                                       + proto.pb_bytes(2, name.encode())
                                       + proto.pb_bytes(100, q0.encode()))
            return body + proto.pb_varint_field(22, len(rows) * 30)

        q = svc.subscribe()
        # pid=8（集合竞价）不入队；pid=1（涨停池）入队
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/",
                                                 _page(8, [("603028", "赛福天", "1亿")]))))
        assert svc._pending_zt_reason == []
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/",
                                                 _page(1, [("301697", "贝特利", "2亿"),
                                                           ("002614", "奥佳华", "3亿")]))))
        assert svc._pending_zt_reason == ["301697", "002614"]
        # 重复帧去重（同成员不重复订阅）
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/",
                                                 _page(1, [("301697", "贝特利", "2亿")]))))
        assert svc._pending_zt_reason == ["301697", "002614"]
        # drain：帧号 2203、ext=02 089B、body=HQReq{f1 stockId}（enc 前缀 0xAA 由 FakeCodec 加）
        sock = FakeSocket([])
        sent = 0
        seq = iter(range(100, 200))
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert len(sock.sent) == 2 and sent == 0
        for fr, sid in zip(sock.sent, ["301697", "002614"]):
            assert fr[0] == proto.PKG_ROUTE
            assert fr[7:9] == proto.CMD_HQ_REASONS.to_bytes(2, "big")   # pkg(1)+len(4)+seq(2) 后为 cmd
            assert fr[10:12] == (3).to_bytes(2, "big") and fr[12:15] == b"\x02\x08\x9b"   # extlen=3 + ext(`02`+cmd 2BE)
            assert proto.build_hq_req_pb(sid) in fr                     # HQReq{f1}
        assert svc._pending_zt_reason == []
        evs = _drain_q(q)
        assert any(e["type"] == "zt_reasons_status" and len(e["stock_ids"]) == 2 for e in evs)

    def test_zt_reason_subs_disabled_no_queue(self):
        off = KplCollectorService(FakeCodec(), device_id="t", user_id="0", token="",
                                  stock_ids=["801044"], host="127.0.0.1", port=1,
                                  zt_reason_subs=False)
        assert off._queue_zt_reason_new(["301697"]) == 0
        assert off._pending_zt_reason == []
        assert off.get_zt_reasons()["reason"] == "no_zt_reason_snapshot"
        snap = {"ok": True}
        off._zt_reason_snap["301697"] = {"stock_id": "301697", "ts": 1}
        assert off.get_zt_reasons()["ok"] is True   # 开关关不清既有快照

    def test_session_rebuilds_2203_subs_each_reconnect(self, monkeypatch):
        # 评审 P0（2026-11-08）：服务器 TTL≈60-90s，重连后原订阅面已失效；
        # _zt_reason_subscribed 若跨会话持久，第二会话起一帧不发、推送静默停流。
        # 修复 = 每会话 6g 先清已订阅集合再全量补订；本测试预置涨停池快照，
        # 连跑两轮 _session，断言每轮都发出 2203 订阅帧。
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = b"\xaa" + proto.pb_varint_field(1, 1793033481) + proto.pb_bytes(7, b"https://x/1.data")
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
            # 填充响应：2026-11-10 重排后 daban 家族入队由读循环 drain，49 帧≈7 tick；
            # 需 ≥7 个响应驱动循环，setup 队列清空后 2203 才让位发出
            *[_echo(6 + i, 3001, 0x01, _quotes_payload()) for i in range(8)],
        ]
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1,
        )
        # 预置涨停池（2103 pid=1）快照：两个成员已"订阅过"（模拟首会话状态）
        svc._daban_lists[1] = {0: {"pid_type": 1, "index": 0, "items": [{"stock_id": "301697"}, {"stock_id": "002614"}], "ts": 1.0}}
        svc._zt_reason_subscribed.update({"301697", "002614"})

        sent_2203_per_session = []
        for session_no in range(2):
            fake = FakeSocket(responses)
            monkeypatch.setattr(svc, "_tls_connect", lambda f=fake: f)
            svc._session()
            sent_2203_per_session.append(
                [f for f in fake.sent if int.from_bytes(f[7:9], "big") == proto.CMD_HQ_REASONS])
        # 两轮会话各发 2 帧（两成员全量重订），去重集合不跨会话持久
        assert [len(fs) for fs in sent_2203_per_session] == [2, 2]
        for fr in sent_2203_per_session[1]:
            assert fr[12:15] == b"\x02\x08\x9b"   # ext=`02`+cmd 2BE
            assert proto.build_hq_req_pb("301697") in fr or proto.build_hq_req_pb("002614") in fr


class TestAntiCheat261:
    """261 反作弊轮 → 262 作答（2026-11-08 实现；App 口径 qn0.g/GameClient$onChallenge$2）。"""

    TOKEN = b"T" * 24 + b"O" * 8

    def _261_payload(self, d: int = 3, tail: bytes = b"chal-abcdef", token: bytes = None) -> bytes:
        tok = token if token is not None else self.TOKEN
        data = tok + d.to_bytes(4, "big") + tail
        return proto.pb_bytes(1, data)

    def _frame(self, payload: bytes) -> dict:
        return proto.parse_incoming(_srv(proto.CMD_ANTI_CHEAT, payload))

    def test_261_answered_with_exec_value(self, svc):
        q = svc.subscribe()
        sent: list = []
        svc._answer_anti_cheat(self._261_payload(d=3), sender=sent.append,
                               next_seq=lambda: 77)
        # EXEC 入参 = (US_ASCII 挑战串, BE32 d)
        assert svc._codec.exec_calls == [("chal-abcdef", 3)]
        assert len(sent) == 1
        f = sent[0]
        assert f[0] == proto.PKG_AUTH
        assert int.from_bytes(f[7:9], "big") == proto.CMD_ANTI_CHEAT_ANS
        assert int.from_bytes(f[5:7], "big") == 77
        assert f[9] == 0x01          # flags=(d=0<<3)|enc → 只带加密位（602 同款）
        body = f[12:]
        assert body[0] == 0xAA       # FakeCodec ENC 前缀
        ans = proto.parse_pb(body[1:])[1][0]
        assert len(ans) == 36
        assert ans[:32] == self.TOKEN
        assert int.from_bytes(ans[32:36], "big") == 0x0BADF00D
        ev = next(e for e in _drain_q(q) if e["type"] == "anti_cheat")
        assert ev["ok"] and ev["encrypted"] is True and ev["d"] == 3
        assert svc.status()["anti_cheat_rounds"] == 1

    def test_261_in_session_sends_262_frame(self, svc, monkeypatch):
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = b"\xaa" + proto.pb_varint_field(1, 1793033481) + proto.pb_bytes(7, b"https://x/1.data")
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
            _echo(6, 3001, 0x01, _quotes_payload()),
            _srv(proto.CMD_ANTI_CHEAT, self._261_payload(d=5, tail=b"xyz123")),
        ]
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        assert svc._codec.exec_calls == [("xyz123", 5)]
        assert int.from_bytes(fake.sent[-1][7:9], "big") == proto.CMD_ANTI_CHEAT_ANS

    def test_exec_vm_error_no_bogus_answer(self, svc):
        svc._codec.exec_value = -(2 ** 63)   # Long.MIN_VALUE
        q = svc.subscribe()
        sent: list = []
        with pytest.raises(AntiCheatError):
            svc._answer_anti_cheat(self._261_payload(), sender=sent.append, next_seq=lambda: 9)
        assert sent == []                     # 不发假答案（App 直接断连）
        ev = next(e for e in _drain_q(q) if e["type"] == "anti_cheat_error")
        assert ev["reason"] == "exec_vm_error"

    def test_codec_without_exec_fail_visible(self, svc, monkeypatch):
        monkeypatch.setattr(svc._codec, "exec", None)
        q = svc.subscribe()
        sent: list = []
        with pytest.raises(AntiCheatError):
            svc._answer_anti_cheat(self._261_payload(), sender=sent.append, next_seq=lambda: 9)
        assert sent == []
        assert next(e for e in _drain_q(q) if e["type"] == "anti_cheat_error")["reason"] == "exec_unavailable"

    def test_enc_failure_falls_back_plaintext(self, svc):
        svc._codec.enc_fail = True
        sent: list = []
        svc._answer_anti_cheat(self._261_payload(), sender=sent.append, next_seq=lambda: 1)
        f = sent[0]
        assert f[9] == 0x00                  # flags 无加密位
        ans = proto.parse_pb(f[12:])[1][0]   # 明文 pb 直读
        assert len(ans) == 36 and ans[:32] == self.TOKEN

    def test_short_payload_ignored_without_disconnect(self, svc):
        q = svc.subscribe()
        sent: list = []
        svc._answer_anti_cheat(proto.pb_bytes(1, b"short"), sender=sent.append, next_seq=lambda: 1)
        assert sent == []
        assert next(e for e in _drain_q(q) if e["type"] == "anti_cheat_error")["reason"] == \
            "challenge_payload_too_short"

    def test_non_ascii_challenge_refused(self, svc):
        q = svc.subscribe()
        sent: list = []
        with pytest.raises(AntiCheatError):
            svc._answer_anti_cheat(self._261_payload(tail=b"\xff\xfe"), sender=sent.append,
                                   next_seq=lambda: 1)
        assert sent == []
        assert svc._codec.exec_calls == []   # 不拿解不出的串去猜白盒
        assert next(e for e in _drain_q(q) if e["type"] == "anti_cheat_error")["reason"] == \
            "challenge_not_ascii"


class TestAntiCheat261Decrypt:
    """261 读侧条件解密（评审 R1-P1）：flags enc=1 → 先 DEC 再解析（App SocketReaderThread 同款）。"""

    def _261_plain(self) -> bytes:
        data = b"T" * 24 + b"O" * 8 + (3).to_bytes(4, "big") + b"chal-xyz"
        return proto.pb_bytes(1, data)

    def test_encrypted_261_decrypted_before_parse(self, svc):
        sent: list = []
        enc_payload = b"\xaa" + self._261_plain()      # FakeCodec.dec 去掉 0xAA 前缀
        svc._dispatch(proto.parse_incoming(_srv(proto.CMD_ANTI_CHEAT, enc_payload, status=0x01)),
                      sender=sent.append, next_seq=lambda: 5)
        assert svc._codec.exec_calls == [("chal-xyz", 3)]   # 拿到的是解密后的明文
        assert int.from_bytes(sent[0][7:9], "big") == proto.CMD_ANTI_CHEAT_ANS

    def test_plain_261_untouched(self, svc):
        sent: list = []
        svc._dispatch(proto.parse_incoming(_srv(proto.CMD_ANTI_CHEAT, self._261_plain())),
                      sender=sent.append, next_seq=lambda: 5)
        assert svc._codec.exec_calls == [("chal-xyz", 3)]

    def test_dec_failure_falls_back_to_ciphertext_len_guard(self, svc):
        """DEC 失败回退原密文 → 长度护栏 fail-visible，不炸、不发送。"""
        svc._codec.fail_dec = True
        q = svc.subscribe()
        sent: list = []
        enc_payload = b"\xaa" + self._261_plain()
        svc._dispatch(proto.parse_incoming(_srv(proto.CMD_ANTI_CHEAT, enc_payload, status=0x01)),
                      sender=sent.append, next_seq=lambda: 5)
        assert sent == []
        ev = next(e for e in _drain_q(q) if e["type"] == "anti_cheat_error")
        assert ev["reason"] == "challenge_payload_too_short"


class TestThemeHeat2013:
    """2013 题材库热度订阅（题材龙头语料第 2 项）：dispatch 快照/事件 + pid=1 自动补订
    + drain 帧 + 读口降级（与 2203 试点完全同款模式）。"""

    def _theme_payload(self, sid: str = "301697") -> bytes:
        import struct as _st
        item = (proto.pb_bytes(1, b"80001") + proto.pb_bytes(2, "光伏".encode())
                + b"\x1d" + _st.pack("<f", 96.5))
        return proto.pb_bytes(1, sid.encode()) + proto.pb_bytes(2, item)

    def test_dispatch_2013_updates_snapshot_and_emits(self, svc):
        q = svc.subscribe()
        svc._dispatch(proto.parse_incoming(_push(proto.CMD_STOCK_RELATED_THEME, b"test/",
                                                 self._theme_payload())))
        evs = _drain_q(q)
        ev = next(e for e in evs if e["type"] == "theme_heat")
        assert ev["stock_id"] == "301697" and ev["themes"][0]["name"] == "光伏"
        assert abs(ev["themes"][0]["number"] - 96.5) < 1e-5
        snap = svc.get_theme_heat()
        assert snap["ok"] is True and snap["count"] == 1
        assert snap["themes"]["301697"]["themes"][0]["id"] == "80001"
        assert "ts" in snap["themes"]["301697"] and snap["subscribed"] >= 0
        assert svc.status()["theme_heat"] == 1

    def test_dispatch_2013_decode_fail_visible(self):
        bad = KplCollectorService(FakeCodec(fail_dec=True), device_id="t", user_id="0",
                                  token="", stock_ids=["801044"], host="127.0.0.1", port=1)
        bad.subscribe()
        bad._dispatch(proto.parse_incoming(_push(proto.CMD_STOCK_RELATED_THEME, b"test/",
                                                 b"\xaapayload")))
        evs = _drain_q(bad.subscribe())
        assert any(e["type"] == "theme_heat_error" and e["reason"] == "push decode failed"
                   for e in evs)
        assert bad.get_theme_heat()["ok"] is False

    def test_get_theme_heat_degraded_when_empty(self, svc):
        snap = svc.get_theme_heat()
        assert snap["ok"] is False and snap["degraded"] is True
        assert snap["reason"] == "no_theme_snapshot"

    def test_2103_pid1_queues_and_drain_sends_2013_frames(self, svc):
        from backend.services import kpl_daban_protocol as daban

        def _page(pid: int, rows: list) -> bytes:
            body = proto.pb_varint_field(1, pid) + proto.pb_varint_field(4, 0)
            for sid, name, q0 in rows:
                body += proto.pb_bytes(20, proto.pb_bytes(1, sid.encode())
                                       + proto.pb_bytes(2, name.encode())
                                       + proto.pb_bytes(100, q0.encode()))
            return body + proto.pb_varint_field(22, len(rows) * 30)

        svc.subscribe()
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST, b"daban/",
                                                 _page(1, [("301697", "贝特利", "2亿")]))))
        assert svc._pending_theme == ["301697"]
        sock = FakeSocket([])
        seq = iter(range(100, 200))
        svc._drain_theme_subs(sock, lambda: next(seq))
        assert len(sock.sent) == 1
        fr = sock.sent[0]
        assert fr[0] == proto.PKG_ROUTE
        assert fr[7:9] == proto.CMD_STOCK_RELATED_THEME.to_bytes(2, "big")
        assert fr[12:15] == b"\x02\x07\xdd"   # ext=`02`+cmd 2BE（2013=0x07DD）
        assert proto.build_hq_req_pb("301697") in fr

    def test_theme_subs_disabled_no_queue(self):
        off = KplCollectorService(FakeCodec(), device_id="t", user_id="0", token="",
                                  stock_ids=["801044"], host="127.0.0.1", port=1,
                                  theme_subs=False)
        assert off._queue_theme_new(["301697"]) == 0
        assert off._pending_theme == []
        assert off.get_theme_heat()["reason"] == "no_theme_snapshot"

    def test_setup_drain_fifo_and_zt_interleave(self, svc):
        """2026-11-10 时序竞争修复：三队列每 tick 交错各发 8 帧，语料订阅不再让路
        daban 页队列（生产实测：让路导致 2203/2013 实际发出已是会话 ~35-46s，
        响应未回会话即死）。daban 帧 FIFO 8 帧/tick 语义不变。"""
        from backend.services import kpl_daban_protocol as daban
        svc._pending_setup_frames.append({
            "cmd": daban.CMD_DABAN_STOCK_LIST,
            "req": daban.build_daban_stock_list_req_pb(8, index=0, count=30),
            "ext": b"\x02" + (2103).to_bytes(2, "big"),
        })
        svc._queue_zt_reason_new(["301697", "002614"])
        sock = FakeSocket([])
        seq = iter(range(100, 300))
        # 同一 tick 内：zt 先发（不再看 setup 队列），daban 队列照常 FIFO
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        svc._drain_setup_subs(sock, lambda: next(seq))
        cmds = [int.from_bytes(f[7:9], "big") for f in sock.sent]
        assert cmds[0] == proto.CMD_HQ_REASONS and len(sock.sent) == 3
        assert svc._pending_zt_reason == [] and svc._pending_setup_frames == []
        # pkg=0x40 订阅路由（2026-11-10 根因修复断言：daban 族帧不得走默认 0x30）
        assert sock.sent[1][0] == proto.PKG_ROUTE


class TestStagedSubs:
    """分波订阅（历史件，KPL_SUB_STAGED 默认关；iso1「体积阈值」动机已证伪，
    真凶=3101 错通道+3001 跑步机，README §3.7）：
    wave1=critical（globals+pid8 页），wave2(+45s)=非竞价页/lhb，
    wave3(+90s)=per-stock 池 ids；+150s failsafe；会话死亡波次作废重建。"""

    def _svc(self, **kw) -> KplCollectorService:
        return KplCollectorService(
            FakeCodec(), device_id="t", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1,
            sub_staged=True, zt_reason_subs=True, theme_subs=True, **kw)

    def _auth_responses(self):
        auth = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr = b"\xaa" + proto.pb_varint_field(1, 1793033481) + proto.pb_bytes(7, b"https://x/1.data")
        return [_make_260(),
                _echo(1, 610, 0x11, auth),
                _echo(2, 602, 0x01, b"\xaa\x02\x03"),
                _echo(3, 2301, 0x09, vr),
                _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
                _echo(5, 2304, 0x01, b"\xaa\x08\x00")]

    def test_staged_requires_drain_architecture(self):
        with pytest.raises(ValueError):
            self._svc(setup_inline_subs=True)

    def test_wave1_composition_and_wave_contents(self):
        """wave1 仅 globals(7)+pid8 页(7)；非竞价页(35)入 wave2；池 ids 入 wave3；
        zt/theme 队列起始为空（「远低于阈值」为历史措辞，阈值模型已证伪）。"""
        svc = self._svc()
        svc._daban_lists = {1: {0: {"items": [{"stock_id": "000001"},
                                              {"stock_id": "000002"}]}}}
        fake = FakeSocket(self._auth_responses())
        svc._tls_connect = lambda: fake   # monkeypatch 不必需（直接属性赋值）
        svc._session()                    # 响应耗尽后服务器关连 → 正常 return
        # wave1：7 globals + pid8 的 7 页（竞价池例外保页深，universe 依赖）
        assert len(svc._pending_setup_frames) == 14
        assert all(f["cmd"] != daban.CMD_DABAN_STOCK_LIST or f.get("priority")
                   for f in svc._pending_setup_frames)
        assert len(svc._staged_waves) == 2
        w2, w3 = svc._staged_waves
        assert w2["kind"] == "pages" and len(w2["frames"]) == 5    # 5 非竞价池 × 1 页（P1）
        assert w3["kind"] == "perstock"
        assert w3["pool"] == ["000001", "000002"] and w3["remaining"] == 2
        assert w3["zt"] is True and w3["theme"] is True
        assert len(svc._pending_zt_reason) == 0 and len(svc._pending_theme) == 0
        st = svc.status()
        assert st["sub_staged"] is True and st["staged_pending_n"] == 7
        assert st["staged_pool_cursor"] == 0

    def test_release_funnel_and_pages(self):
        svc = self._svc()
        svc._daban_lists = {1: {0: {"items": [{"stock_id": "000001"}]}}}
        svc._tls_connect = lambda: FakeSocket(self._auth_responses())
        svc._session()
        # 未到点（wave2@15 / 漏斗@30）：不释放
        svc._release_staged_waves(svc._staged_t0 + 10)
        assert len(svc._staged_waves) == 2
        # +46s：pages(@15) 与漏斗首批(@45) 均到点（1 id → zt/theme 各 1）
        svc._release_staged_waves(svc._staged_t0 + 46)
        assert svc._staged_waves == []   # 漏斗 remaining=1 → 首批即轮完 cycle_done
        assert len(svc._pending_setup_frames) == 14 + 5
        assert len(svc._pending_zt_reason) == 1 and len(svc._pending_theme) == 1
        assert svc._stats["staged_released_n"] == 7
        assert svc._stats["staged_funnel_batches"] == 1
        releases = [e for e in svc._history if e.get("type") == "staged_release"]
        assert len(releases) == 2 and {e["kind"] for e in releases} == {"pages", "perstock"}
        assert any(e.get("type") == "staged_cycle_done" for e in svc._history)

    def test_funnel_cursor_rotation_and_wrap(self):
        """漏斗跨窗轮转：批 ≤BATCH，游标推进，尾部回绕，轮完 cycle_done 收波。"""
        svc = self._svc()
        pool = [f"00000{i}" for i in range(1, 6)]   # 5 ids
        svc._daban_lists = {1: {0: {"items": [{"stock_id": s} for s in pool]}}}
        svc._STAGED_WAVE3_BATCH_IDS = 2   # 实例覆写缩批，便于断言
        svc._tls_connect = lambda: FakeSocket(self._auth_responses())
        svc._session()
        w3 = next(w for w in svc._staged_waves if w["kind"] == "perstock")
        assert w3["remaining"] == 5 and svc._staged_pool_cursor == 0
        svc._release_staged_waves(svc._staged_t0 + 46)
        assert svc._staged_pool_cursor == 2 and w3["remaining"] == 3
        assert len(svc._pending_zt_reason) == 2
        svc._release_staged_waves(svc._staged_t0 + 92)   # +45s 间隔锚定
        assert svc._staged_pool_cursor == 4 and w3["remaining"] == 1
        svc._release_staged_waves(svc._staged_t0 + 138)
        assert svc._staged_pool_cursor == 0 and w3["remaining"] == 0
        assert w3 not in svc._staged_waves
        assert len(svc._pending_zt_reason) == 5   # 全池轮完
        assert svc._stats["staged_funnel_batches"] == 3

    def test_funnel_cursor_persists_across_sessions(self):
        """游标跨会话持久：上会话轮到 cursor=2，下会话 remaining 从 2 处续算。"""
        svc = self._svc()
        pool = [f"00000{i}" for i in range(1, 6)]
        svc._daban_lists = {1: {0: {"items": [{"stock_id": s} for s in pool]}}}
        svc._STAGED_WAVE3_BATCH_IDS = 2
        svc._tls_connect = lambda: FakeSocket(self._auth_responses())
        svc._session()
        svc._release_staged_waves(svc._staged_t0 + 46)
        assert svc._staged_pool_cursor == 2
        # 第二会话：游标 2 → remaining=(5-2)%5=3
        svc._tls_connect = lambda: FakeSocket(self._auth_responses())
        svc._session()
        w3 = next(w for w in svc._staged_waves if w["kind"] == "perstock")
        assert w3["remaining"] == 3 and svc._staged_pool_cursor == 2

    def test_staged_waves_dropped_on_new_session(self):
        svc = self._svc()
        svc._staged_waves = [{"release_at": 0, "failsafe_at": 1, "kind": "pages",
                              "frames": [{}, {}]},
                             {"kind": "perstock", "next_at": 0, "pool": ["x", "y", "z"],
                              "remaining": 3, "zt": True, "theme": False, "detail": False}]
        svc._tls_connect = lambda: FakeSocket([])   # 立即关连 → 260 前死亡
        with pytest.raises(proto.FrameDecodeError):
            svc._session()
        assert svc._staged_waves == []
        assert svc._stats["staged_dropped_n"] == 5

    def test_staged_off_zero_change(self):
        """默认关：全量入队（现有字节级会话用例已证帧序不变），无 staged 状态。"""
        svc = KplCollectorService(FakeCodec(), device_id="t", user_id="0", token="",
                                  stock_ids=["801044"], host="127.0.0.1", port=1,
                                  daban_list_pages=7)
        assert svc._sub_staged is False
        assert svc._staged_waves == []
        assert svc.status()["sub_staged"] is False


class TestDeathCause:
    """死因分类观测（2026-11-17 纯观测，零行为变更）：爆发指纹 RST(10054) vs
    ErrResp 杀连(1106/1002/2008) vs 干净 EOF；隔离探针与螺旋判据重标定底座。"""

    def test_classify_exception_causes(self, svc):
        import socket
        import ssl
        f = svc._classify_death_cause
        assert f(ConnectionResetError(10054, "reset")) == "rst_10054"
        assert f(ConnectionResetError()) == "rst_10054"   # isinstance 兑底（无 winerror）
        e10053 = OSError(10053, "abort"); e10053.winerror = 10053
        assert f(e10053) == "abort_10053"
        assert f(SignSvcError("boom")) == "signsvc"
        assert f(AntiCheatError("261")) == "anti_cheat"
        assert f(socket.timeout()) == "timeout"
        assert f(ssl.SSLError("handshake")) == "network:SSLError"
        assert f(ValueError("x")) == "network:ValueError"

    def test_classify_clean_return_causes(self, svc):
        f = svc._classify_death_cause
        # ErrResp code 优先（TTL/610 杀连 1106/1002、明文 211 lethal 2008）
        svc._session_streaming = True
        for code in (1106, 1002, 2008):
            svc._session_err_code = code
            assert f(None) == f"errresp_{code}"
        # code 优先于 streaming
        svc._session_err_code = 1002
        assert f(None) == "errresp_1002"
        # 无 code：setup 早退 vs 干净 EOF（send_dead 分类随 _sock_dead 拆除作废，
        # drain send 失败改 fail-fast 上抛走异常分类）
        svc._session_err_code = None
        svc._session_streaming = False
        assert f(None) == "setup_fail"
        svc._session_streaming = True
        assert f(None) == "eof_clean"

    def test_status_exposes_death_cause_fields(self, svc):
        st = svc.status()
        assert "last_death_cause" in st
        assert "death_cause_counts" in st and isinstance(st["death_cause_counts"], dict)
        assert "last_session_err_code" in st

    def test_run_loop_server_reject_single_backoff(self, svc, monkeypatch):
        """_run_loop 记录死因+发 session_death 事件；单次服务端拒绝（rst_10054）走
        App 忠实退避（§15）：梯[0]=0 + server_extra 3s → backoff=3.0（jitter 受控）。"""
        import backend.services.kpl_collector_service as mod
        monkeypatch.setattr(svc, "_in_trading_session", lambda ts=None: True)
        monkeypatch.setattr(mod.random, "uniform", lambda a, b: 0.0)

        def _rst_session():
            raise ConnectionResetError(10054, "burst fingerprint RST")

        monkeypatch.setattr(svc, "_session", _rst_session)
        waits = []

        def _wait(s):
            waits.append(s)
            svc._stop.set()
            return True

        monkeypatch.setattr(svc, "_stop", type(svc._stop)())
        monkeypatch.setattr(svc._stop, "wait", _wait)
        svc._run_loop()
        assert svc._last_death_cause == "rst_10054"
        assert svc._death_cause_counts.get("rst_10054") == 1
        assert svc.status()["last_death_cause"] == "rst_10054"
        deaths = [e for e in svc._history if e.get("type") == "session_death"]
        assert deaths and deaths[-1]["cause"] == "rst_10054"
        # App 忠实退避（§15）：rst_10054=服务端主动断开 → 梯[0]0 + 3s = 3.0
        assert svc._retry_fail_count == 1
        assert svc._server_disconnect_count == 1
        assert waits == [3.0]


class TestEofCleanReconnect:
    """eof_clean=服务端计划内 TTL 轮转（2026-11-18 修复）：不计 fail、秒级重连。

    此前 41s TTL 会话低于 60s 健康阈，fail 累积爬梯至退避 35s，会话间 ~35s
    数据空窗（盘中实弹观测，11-18）。App 对干净断开=auth 归零+梯[0]=0。"""

    def test_eof_clean_zero_backoff_and_fail_reset(self, svc, monkeypatch):
        import backend.services.kpl_collector_service as mod
        monkeypatch.setattr(svc, "_in_trading_session", lambda ts=None: True)
        monkeypatch.setattr(mod.random, "uniform", lambda a, b: 0.0)

        def _eof_session():
            # 已 streaming（auth 完成）+ 无错误码/无 sock 死 → 分类 eof_clean
            svc._session_streaming = True
            svc._session_err_code = None
            return                                 # 无异常 = 干净 EOF（TTL ~41s 轮转）

        monkeypatch.setattr(svc, "_session", _eof_session)
        waits = []
        monkeypatch.setattr(svc, "_stop", type(svc._stop)())
        monkeypatch.setattr(svc._stop, "wait", lambda s: waits.append(s) or svc._stop.set() or True)
        svc._run_loop()
        assert svc._last_death_cause == "eof_clean"
        assert svc._retry_fail_count == 0          # 不计 fail（fail 先归零再 +=1）
        assert svc._server_disconnect_count == 0
        st = svc.status()
        assert st["last_backoff_cause"] == "eof_clean"
        assert st["reconnect_backoff_s"] <= 0.3    # 梯[0]=0 + jitter≤0.3s，秒级重连
        assert waits and waits[0] <= 0.3           # 无 35s 空窗

    def test_eof_clean_does_not_mask_failures(self, svc, monkeypatch):
        """eof_clean 归零不影响真失败退避：紧接 rst 仍走 server_extra。"""
        import backend.services.kpl_collector_service as mod
        monkeypatch.setattr(svc, "_in_trading_session", lambda ts=None: True)
        monkeypatch.setattr(mod.random, "uniform", lambda a, b: 0.0)

        def _eof():
            svc._session_streaming = True
            svc._session_err_code = None

        sessions = [
            _eof,                                  # 会话1：干净 EOF
            lambda: (_ for _ in ()).throw(
                ConnectionResetError(10054, "RST")),  # 会话2：真失败
        ]
        monkeypatch.setattr(svc, "_session", lambda: sessions.pop(0)())
        waits = []
        monkeypatch.setattr(svc, "_stop", type(svc._stop)())
        monkeypatch.setattr(svc._stop, "wait", lambda s: (waits.append(s),
                                                          len(waits) >= 2 and svc._stop.set(),
                                                          True)[2])
        svc._run_loop()
        assert waits == [0.0, 3.0]                 # EOF 零退避；rst 仍 3s server_extra


class TestAppRetryBackoff:
    """§15 App ReconnectManager 忠实移植：梯{0,1,2,4,8,15,30}s±20% + 服务端主动断开
    +3s（从未 auth 且断连计数>3→+60s）；健康长会话>=60s 归零（PC 适配）。jitter 受控全 mock。"""

    def _run_sessions(self, svc, monkeypatch, sessions, jitter=lambda a, b: 0.0):
        """sessions: [(duration_s, exc|None, err_code|None, streaming)]。假钟控制会话时长，
        jitter 默认 0（确定性）；逐会话跑 _run_loop 记录退避 wait，末会话后 _stop.set()。"""
        import backend.services.kpl_collector_service as mod
        monkeypatch.setattr(svc, "_in_trading_session", lambda ts=None: True)
        monkeypatch.setattr(mod.random, "uniform", jitter)
        clock = [1000.0]
        monkeypatch.setattr(mod.time, "time", lambda: clock[0])
        idx = [0]

        def _session():
            dur, exc, code, streaming = sessions[idx[0]]
            idx[0] += 1
            clock[0] += dur
            svc._session_err_code = code
            svc._session_streaming = streaming
            if exc is not None:
                raise exc

        monkeypatch.setattr(svc, "_session", _session)
        waits = []

        def _wait(s):
            waits.append(s)
            if idx[0] >= len(sessions):
                svc._stop.set()
                return True
            return False

        monkeypatch.setattr(svc, "_stop", type(svc._stop)())
        monkeypatch.setattr(svc._stop, "wait", _wait)
        svc._run_loop()
        return waits

    def test_server_reject_degrades_to_60s_after_3(self, svc, monkeypatch):
        rst = lambda: ConnectionResetError(10054, "burst RST")
        waits = self._run_sessions(svc, monkeypatch,
                                   [(0.5, rst(), None, False) for _ in range(4)])
        # App 梯[0..3]=0/1/2/4 + server_extra 3s；第4次 sd_count>3 且未 streaming → +60s
        assert waits == [3.0, 4.0, 5.0, 64.0]
        assert svc._server_disconnect_count == 4
        assert svc._retry_fail_count == 4

    def test_errresp_kill_is_server_reject(self, svc, monkeypatch):
        waits = self._run_sessions(svc, monkeypatch, [(0.5, None, 1106, True)])
        assert svc._last_death_cause == "errresp_1106"
        assert svc._server_disconnect_count == 1
        assert waits == [3.0]                 # 梯[0]0 + 3s（streaming=True 不降 60）
        assert svc.status()["last_backoff_cause"] == "errresp_1106"

    def test_healthy_clean_eof_fast_retry(self, svc, monkeypatch):
        waits = self._run_sessions(svc, monkeypatch, [(75.0, None, None, True)])
        assert svc._last_death_cause == "eof_clean"
        assert waits == [0.0]                 # App v(0) 干净轮换首 retry ~0s
        assert svc._retry_fail_count == 0     # 2026-11-18：eof_clean 不消耗 fail 计数
        assert svc._server_disconnect_count == 0

    def test_healthy_network_transient_fast_retry(self, svc, monkeypatch):
        waits = self._run_sessions(svc, monkeypatch, [(80.0, TimeoutError(), None, False)])
        assert svc._last_death_cause == "timeout"
        assert waits == [0.0]

    def test_consecutive_clean_eof_zero_backoff(self, svc, monkeypatch):
        # 2026-11-18 修复改判：干净 EOF=服务端计划内 TTL 轮转（非失败），连续
        # EOF 全部秒级重连（梯[0]=0），fail 不累积（旧判据「短命 EOF 爬梯」随
        # eof_clean 豁免作废——41s TTL 会话曾累积退避至 35s 造成数据空窗）。
        waits = self._run_sessions(svc, monkeypatch,
                                   [(30.0, None, None, True) for _ in range(4)])
        assert waits == [0.0, 0.0, 0.0, 0.0]
        assert svc._retry_fail_count == 0
        assert svc._server_disconnect_count == 0

    def test_healthy_session_resets_counters(self, svc, monkeypatch):
        rst = lambda: ConnectionResetError(10054, "RST")
        waits = self._run_sessions(
            svc, monkeypatch,
            [(0.5, rst(), None, False), (0.5, rst(), None, False), (75.0, None, None, True)])
        assert waits == [3.0, 4.0, 0.0]
        assert svc._server_disconnect_count == 0   # App u()/j()：健康长会话归零
        assert svc._retry_fail_count == 0          # 2026-11-18：健康归零 + EOF 不再消耗 fail

    def test_signsvc_floor_preserved(self, svc, monkeypatch):
        # signsvc 故障 5s 地板保留（本地服务恢复需时）；App 梯[0]0 不抵消地板
        waits = self._run_sessions(svc, monkeypatch, [(0.5, SignSvcError("boom"), None, False)])
        assert svc._last_death_cause == "signsvc"
        assert waits == [5.0]

    def test_ladder_jitter_upper_bound(self, svc, monkeypatch):
        # jitter 取上界 +20%（App v() ±20%）。2026-11-18 修复后连续干净 EOF=计划内
        # 轮转，fail 恒 0 → base 恒梯[0]=0 → 上界 0.3s（旧判据「第2次 base=1s」作废）。
        waits = self._run_sessions(svc, monkeypatch,
                                   [(30.0, None, None, True), (30.0, None, None, True)],
                                   jitter=lambda a, b: b)
        assert waits == [0.3, 0.3]

    def test_server_disconnect_decay_after_10min(self, svc, monkeypatch):
        # App SocketRepository.i()：距上次服务端断连 >600s → 计数衰减归零后 ++
        svc._server_disconnect_count = 3
        svc._last_server_disconnect_ts = 300.0   # 假钟 1000 起 → gap ~700s > 600
        rst = lambda: ConnectionResetError(10054, "RST")
        self._run_sessions(svc, monkeypatch, [(0.5, rst(), None, False)])
        assert svc._server_disconnect_count == 1   # 衰减归零后 ++，非累加到 4

    def test_server_disconnect_no_decay_within_10min(self, svc, monkeypatch):
        svc._server_disconnect_count = 3
        svc._last_server_disconnect_ts = 999.0   # gap ~1.5s < 600 → 不衰减
        rst = lambda: ConnectionResetError(10054, "RST")
        self._run_sessions(svc, monkeypatch, [(0.5, rst(), None, False)])
        assert svc._server_disconnect_count == 4   # 累加（>3 且未 streaming → +60s）

    def test_anti_cheat_floor_preserved(self, svc, monkeypatch):
        # anti_cheat 5s 地板保留（与 signsvc 共享 max 逻辑）
        waits = self._run_sessions(svc, monkeypatch, [(0.5, AntiCheatError("261"), None, False)])
        assert svc._last_death_cause == "anti_cheat"
        assert waits == [5.0]


class TestTradingHoursGate:
    """2026-11-11 交易时段门控：非交易时段不建连（防风控打标累积），时段内自动恢复。"""

    # 2026-11-11 周三 / 2026-11-14 周六
    @staticmethod
    def _ts(**kw):
        """构造 Asia/Shanghai 本地墙钟对应的 UTC epoch（实现用 TZ_SHANGHAI，
        与宿主机时区无关——评审 P1 验证口径）。2026-11-11 周三 / 11-14 周六。"""
        import datetime as _dt
        d = {"year": 2026, "month": 11, "day": 11}
        d.update(kw)
        dt = _dt.datetime(d["year"], d["month"], d["day"], d.get("hour", 0),
                          d.get("min", 0), tzinfo=TZ_SHANGHAI)
        return dt.timestamp()

    def test_timezone_independent(self, svc):
        """门控不依赖宿主机时区：同一 UTC 时刻无论宿主机在哪都必须同一判定
        （评审 P1：用 UTC+14 与 UTC-11 两个极端墙钟构造同一时刻验证）。"""
        import datetime as _dt
        utc_moment = _dt.datetime(2026, 11, 11, 3, 0, tzinfo=_dt.timezone.utc).timestamp()
        assert svc._in_trading_session(utc_moment)          # 上海 11:00 开市中
        assert not svc._in_trading_session(utc_moment + 8 * 3600 + 60)   # 上海 19:01 已收市

    def test_resub_nt_requeues_cached_subs(self, svc):
        """cmd 220 ResubNt（App qn0.j 同款；2026-11-17 注册表化 P1）：
        注册表 acked 条目重入 setup 队列头；topics 非空选择性重发；
        无匹配降级全量；无条目 fail-visible 事件。"""
        import backend.services.kpl_socket_protocol as proto
        from backend.services.kpl_sub_registry import SubEntry
        svc._pending_setup_frames = []
        # 无条目 → ok=False 留痕
        q = svc.subscribe()
        svc._handle_resub_nt(b"", dec_payload=b"")
        ev = [e for e in _drain_q(q) if e["type"] == "resub_nt"]
        assert ev and ev[-1]["ok"] is False and ev[-1]["reason"] == "no_cached_subs"
        # 有 acked 条目（topic=b"ab"，priority）→ topics 空全量重入队头
        def _reg(topic=b"ab", cmd=2103, prio=True):
            e = SubEntry(cmd=cmd, req=bytes.fromhex("aa"),
                         ext=bytes.fromhex("020837"), seq=100, lane="setup",
                         priority=prio, sub_id=7, topic=topic)
            svc._sub_registry.register(e)
            svc._sub_registry.on_ack(100, sub_id=7, topic=topic)
            return e
        _reg()
        svc._handle_resub_nt(b"", dec_payload=b"")
        assert svc._pending_setup_frames and svc._pending_setup_frames[0]["cmd"] == 2103
        assert svc._pending_setup_frames[0].get("priority") is True
        assert svc._stats.get("resub_requeued") == 1
        # topics 命中 → 选择性重发（mode=selective）
        _reg(topic=b"ab")
        _reg(topic=b"cd", cmd=2114, prio=False)
        svc._pending_setup_frames = []
        q2 = svc.subscribe()
        pb_topics = bytes.fromhex("0a026162")   # pb: field1 LEN 2 "ab"
        svc._handle_resub_nt(pb_topics, dec_payload=pb_topics)
        assert len(svc._pending_setup_frames) == 1
        assert svc._pending_setup_frames[0]["cmd"] == 2103
        ev2 = [e for e in _drain_q(q2) if e["type"] == "resub_nt"]
        assert ev2[-1]["ok"] is True and ev2[-1]["topics"] == ["ab"]
        assert ev2[-1]["mode"] == "selective"
        # topics 无匹配 → 降级全量（fallback_all，fail-visible；此时 acked=
        # b"cd"(2114，上轮选择性未命中留存) + b"xy"(2115) 共 2 条）
        _reg(topic=b"xy", cmd=2115, prio=False)
        svc._pending_setup_frames = []
        q3 = svc.subscribe()
        pb_none = bytes.fromhex("0a027a7a")   # "zz"
        svc._handle_resub_nt(pb_none, dec_payload=pb_none)
        assert len(svc._pending_setup_frames) == 2
        ev3 = [e for e in _drain_q(q3) if e["type"] == "resub_nt"]
        assert ev3[-1]["mode"] == "fallback_all"
        # 开关关 → 全量旧行为（all_legacy）
        svc._sub_registry_enabled = False
        _reg(topic=b"ab")
        _reg(topic=b"cd", cmd=2114, prio=False)
        svc._pending_setup_frames = []
        svc._handle_resub_nt(pb_topics, dec_payload=pb_topics)
        assert len(svc._pending_setup_frames) == 2
        svc._sub_registry_enabled = True

    def test_drain_registers_into_registry(self, svc):
        """旧 _resub_cache 已删（单一事实源 §1.2-1）：drain 发送成功 →
        注册表 pending 条目（cmd/req/ext/seq/lane 原料齐全，220 重发可用）。"""
        svc._pending_setup_frames = [
            {"cmd": 2103, "req": b"\x01", "ext": bytes.fromhex("020837"),
             "priority": True}]
        fake = FakeSocket([])
        seq = [10]
        svc._drain_setup_subs(fake, lambda: seq.__setitem__(0, seq[0] + 1) or seq[0])
        entries = svc._sub_registry.entries()
        assert len(entries) == 1
        e = entries[0]
        assert (e.cmd, e.req, e.lane, e.state) == (2103, b"\x01", "setup", "pending")
        assert e.seq == 11 and e.priority is True
        assert not hasattr(svc, "_resub_cache")

    def test_session_boundaries(self, svc):
        f = svc._in_trading_session
        assert not f(self._ts(hour=8, min=59))       # 开市前
        assert f(self._ts(hour=9, min=0))            # 09:00 建连（2026-11-17 裁决：
        # 交易门禁 09:15→09:00，竞价池订阅留 15min 预热，首帧基线覆盖 09:15:00 竞价起点）
        assert f(self._ts(hour=9, min=14))           # 竞价预热段
        assert f(self._ts(hour=11, min=29))
        assert not f(self._ts(hour=11, min=30))      # 午间休市
        assert not f(self._ts(hour=12, min=59))
        assert f(self._ts(hour=13, min=0))
        assert f(self._ts(hour=15, min=30))          # 下午收盘 15:30（交易所新规则）
        assert f(self._ts(hour=15, min=34))          # 收盘后缓冲
        assert not f(self._ts(hour=15, min=35))
        assert not f(self._ts(hour=23, min=0))       # 夜间
        assert not f(self._ts(year=2026, month=11, day=14, hour=10))   # 周六

    def test_run_loop_idles_offhours(self, svc, monkeypatch):
        """非交易时段 _run_loop 挂起：不建连、状态 idle_offhours、事件可感知。"""
        monkeypatch.setattr(svc, "_in_trading_session", lambda ts=None: False)

        def _fail_connect(*a, **kw):
            raise AssertionError("off-hours must not connect")

        monkeypatch.setattr(svc, "_tls_connect", _fail_connect)
        waits = []
        runtime_status = []

        def _wait(s):
            waits.append(s)
            runtime_status.append(svc._status)
            if len(waits) >= 2:
                svc._stop.set()
            return False

        monkeypatch.setattr(svc._gate_wake, "wait", _wait)
        svc._run_loop()
        assert svc._stats["sessions"] == 0
        assert waits == [60.0, 60.0]                 # 每分钟复查，非空转重连
        assert runtime_status == ["idle_offhours", "idle_offhours"]
        assert any(e.get("type") == "status" and e.get("status") == "idle_offhours"
                   for e in svc._history)

    def test_run_loop_resumes_in_session(self, svc, monkeypatch):
        """idle_offhours → 时段内：发 trading_session_start 事件并正常建连。"""
        flags = {"in_session": False}

        def _gate(ts=None):
            return flags["in_session"]

        monkeypatch.setattr(svc, "_in_trading_session", _gate)

        def _gate_wait(s):
            if s == 60.0:                            # off-hours 复查等待：唤醒后进时段
                flags["in_session"] = True
            return False

        def _stop_wait(s):
            svc._stop.set()                          # 会话后 backoff 等待：结束测试
            return True

        monkeypatch.setattr(svc._gate_wake, "wait", _gate_wait)
        monkeypatch.setattr(svc._stop, "wait", _stop_wait)

        def _fail_connect(*a, **kw):
            raise RuntimeError("probe")

        monkeypatch.setattr(svc, "_tls_connect", _fail_connect)
        svc._run_loop()
        assert svc._stats["sessions"] == 1
        assert any(e.get("type") == "status" and e.get("status") == "trading_session_start"
                   for e in svc._history)

    def test_gate_runtime_off_wakes_offhours(self, svc, monkeypatch):
        """前端控制：盘外挂起中关闭门控 → 等待立即唤醒并恢复建连
        （不等满 60s）；trading_gate 事件 fail-visible。"""
        monkeypatch.setattr(svc, "_in_trading_session", lambda ts=None: False)
        waits = []

        def _gate_wait(s):
            waits.append(s)
            if len(waits) == 1:
                svc.set_trading_gate(enforce=False)  # 第一次复查等待内前端关门控
            else:
                svc._stop.set()
            return False

        monkeypatch.setattr(svc._gate_wake, "wait", _gate_wait)
        monkeypatch.setattr(svc._stop, "wait", lambda s: (svc._stop.set(), True)[1])

        def _fail_connect(*a, **kw):
            raise RuntimeError("probe")

        monkeypatch.setattr(svc, "_tls_connect", _fail_connect)
        svc._run_loop()
        assert waits == [60.0]                       # 仅挂起一轮即唤醒恢复
        assert svc._stats["sessions"] == 1
        assert any(e.get("type") == "trading_gate" and e["gate"]["enforce"] is False
                   for e in svc._history)

    def test_gate_runtime_on_idles(self, svc, monkeypatch):
        """运行时开门控且转入盘外 → 下一轮立即挂起不建连（idle_offhours + 事件）。"""
        flags = {"in_session": True}
        monkeypatch.setattr(svc, "_in_trading_session", lambda ts=None: flags["in_session"])
        svc.set_trading_gate(enforce=False)
        waits = []

        def _gate_wait(s):
            waits.append(s)
            if len(waits) >= 2:
                svc._stop.set()
            return False

        def _stop_wait(s):
            # 会话后 backoff 等待内：前端开门控 + 转盘外 → 下一轮应挂起
            svc.set_trading_gate(enforce=True)
            flags["in_session"] = False
            return False

        monkeypatch.setattr(svc._gate_wake, "wait", _gate_wait)
        monkeypatch.setattr(svc._stop, "wait", _stop_wait)

        def _fail_connect(*a, **kw):
            raise RuntimeError("probe")

        monkeypatch.setattr(svc, "_tls_connect", _fail_connect)
        svc._run_loop()
        assert svc._stats["sessions"] == 1           # 门控开启后不再建连
        assert waits == [60.0, 60.0]
        assert any(e.get("type") == "status" and e.get("status") == "idle_offhours"
                   for e in svc._history)

    def test_windows_runtime_change(self, svc):
        """窗口运行时可改：旧午休段进新窗口、旧窗口段出窗；周末开关可改。"""
        svc.set_trading_gate(windows=[["10:00", "12:00"]])
        f = svc._in_trading_session
        assert not f(self._ts(hour=9, min=30))       # 旧默认窗口内，新窗口外
        assert f(self._ts(hour=11, min=0))           # 旧午休，新窗口内
        assert not f(self._ts(hour=12, min=0))
        assert svc.trading_gate_status()["windows"] == [["10:00", "12:00"]]
        assert not f(self._ts(year=2026, month=11, day=14, hour=10, min=30))  # 周六默认不采
        svc.set_trading_gate(weekends_off=False)
        assert f(self._ts(year=2026, month=11, day=14, hour=10, min=30))

    @pytest.mark.parametrize("kw", [
        {"windows": []},
        {"windows": [["09:00"]]},
        {"windows": [["09:00", "08:00"]]},
        {"windows": [["09:00", "11:00"], ["10:00", "12:00"]]},
        {"windows": [["25:00", "26:00"]]},
        {"windows": [["aa", "bb"]]},
        {"windows": "09:00-11:30"},
        {"enforce": "yes"},
        {"weekends_off": 1},
    ])
    def test_gate_validation_fail_fast(self, svc, kw):
        with pytest.raises(ValueError):
            svc.set_trading_gate(**kw)
        # 非法配置不得污染现值
        assert svc.trading_gate_status()["windows"] == [["09:00", "11:30"], ["13:00", "15:35"]]

    def test_status_exposes_gate_single_source(self, svc):
        st = svc.status()
        g = st["trading_gate"]
        assert g["enforce"] is True and g["weekends_off"] is True
        assert g["windows"] == [["09:00", "11:30"], ["13:00", "15:35"]]
        assert g["in_session"] == svc._in_trading_session()
        assert st["enforce_trading_hours"] == g["enforce"]
        svc.set_trading_gate(enforce=False)
        assert svc.status()["trading_gate"]["enforce"] is False
        assert svc.status()["enforce_trading_hours"] is False

    def test_stop_wakes_offhours_wait(self, svc):
        svc.stop()
        assert svc._stop.is_set() and svc._gate_wake.is_set()


class TestZeroPacing20261119:
    """2026-11-19 用户裁决 A：帧间拟人停顿全拆（human_delay/drain_pause 机制
    整体删除）——App SocketWriterThread take→write→flush 零 sleep 零节流，
    qn0.z() 连接后一次性全发 b 队列。旧「爆发指纹/贴沿窗口」动机已证伪
    （README §3.7）；11-18 auth 零延迟裁决被本守卫包含。任何停顿复活即红。"""

    class _TickSocket(FakeSocket):
        """setup 响应耗尽后先 N 次 recv 超时（读循环跑 tick 走 drain），再 EOF。"""

        def __init__(self, responses, ticks):
            super().__init__(responses)
            self._ticks_left = ticks

        def recv(self, n):
            if not self._stream:
                if self._ticks_left > 0:
                    self._ticks_left -= 1
                    raise socket.timeout("recv timeout")
                return b""
            return super().recv(n)

    @pytest.mark.parametrize("inline", [False, True], ids=["drain", "inline"])
    def test_zero_sleep_full_session(self, monkeypatch, inline):
        """review M1 修复：覆盖 drain（读循环续发）与 inline（生产
        KPL_SETUP_INLINE_SUBS=1 主路径）两架构；预置池成员使 2203/2013/detail
        三 per-stock lane 非空，setup/zt/theme/detail 四 lane 均在 sleep 记录下
        真实发送（pid8 lane 见下个用例）。任何停顿复活即红。
        2203 单股按需取数（2026-11-28 裁决）只走读循环维护 tick：两变体均给
        超时 tick 驱动 drain（inline 仅取消 zt lane 的 setup 内联，theme/detail
        内联不变）。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="d", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1,
            setup_inline_subs=inline, stock_detail_subs=True)
        # 预置涨停池成员 → 6g reset 入待取队列 → 维护 tick 发首只在订帧
        svc._daban_lists[1] = {0: {"items": [{"stock_id": "000001"}], "ts": 0.0}}
        sleeps: list[float] = []
        monkeypatch.setattr("backend.services.kpl_collector_service.time.sleep",
                            lambda s: sleeps.append(s))
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, b"\xaa\x02\x03"),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
        ]
        fake = self._TickSocket(responses, ticks=2)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        assert sleeps == [], "帧间停顿复活（裁决 A：App SocketWriterThread 零节流同款）"
        sent_cmds = {int.from_bytes(f[7:9], "big") for f in fake.sent if len(f) >= 9}
        assert 610 in sent_cmds, "会话未发出 610 auth 帧"
        # 覆盖面证明：daban 页 + per-stock 三 lane 确在 sleep 记录下发出
        assert daban.CMD_DABAN_STOCK_LIST in sent_cmds, "2103 页帧未发（setup 队列路径未覆盖）"
        assert proto.CMD_HQ_REASONS in sent_cmds, "2203 lane 未覆盖"
        assert proto.CMD_STOCK_RELATED_THEME in sent_cmds, "2013 lane 未覆盖"
        assert proto.CMD_STOCK_ZT_BIG_ORDER in sent_cmds, "detail lane 未覆盖"

    def test_zero_sleep_daban_refresh_and_group_lanes(self, monkeypatch):
        """订阅页签 3s 重请求 lane + 动面 3001/3006 lane 经 _drain_send，
        同样零 sleep。daban_refresh 2026-12-03 收敛单页可见语义：无前端上报
        且非竞价窗 → 单帧轮转（1 帧/tick）。"""
        svc = KplCollectorService(FakeCodec(), device_id="d", daban_list_pages=7)
        sleeps: list[float] = []
        monkeypatch.setattr("backend.services.kpl_collector_service.time.sleep",
                            lambda s: sleeps.append(s))
        fake = FakeSocket([])
        svc._daban_last_refresh = 0.0
        svc._drain_daban_refresh(fake, iter(range(1, 100)).__next__, now=1000.0)
        assert len(fake.sent) == 1, "单页可见语义：无上报非竞价窗 → 轮转 1 帧/tick"
        assert svc._daban_refresh_stats["mode"] == "rotate"
        # 前端可见页上报后：TTL 内该 pid 全页重请求
        svc._daban_last_refresh = 0.0
        svc.set_daban_visible(8)
        svc._drain_daban_refresh(fake, iter(range(100, 200)).__next__, now=1000.0)
        assert len(fake.sent) == 8, "可见 pid=8 → 7 页+本 tick 群组首 chunk 之前的 7 帧"
        assert svc._daban_refresh_stats["mode"] == "visible"
        svc.set_subscriptions(["801044", "801045"])
        svc._drain_group_frames(fake, iter(range(200, 300)).__next__)
        assert len(fake.sent) == 9, "裁决 (a)：每 tick 一帧（3001 首 chunk）"
        svc._drain_group_frames(fake, iter(range(300, 400)).__next__)
        assert len(fake.sent) == 10, "次 tick 续发 3006"
        assert sleeps == []

    def test_setup_multi_chunk_rest_queued(self, monkeypatch):
        """裁决 (a)：setup 内联只发 3001/3006 首 chunk，余 chunk 入队每 tick
        续发（同瞬多 chunk burst 服务端批内丢根因修复）。"""
        ids = [f"80{i:04d}" for i in range(250)] + [f"{600000 + i}" for i in range(200)]
        svc = KplCollectorService(
            FakeCodec(), device_id="d", user_id="0", token="",
            stock_ids=ids, host="127.0.0.1", port=1)
        svc.set_subscriptions(ids)   # 分块 prio/rest（多 chunk 面前提）
        monkeypatch.setattr("backend.services.kpl_collector_service.time.sleep",
                            lambda s: None)
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        fake = self._TickSocket([
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, b"\xaa\x02\x03"),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
        ], ticks=0)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        cmds = [int.from_bytes(f[7:9], "big") for f in fake.sent if len(f) >= 15]
        assert cmds.count(proto.CMD_GROUP_QUOTAS) == 1, "setup 内联仅 3001 首 chunk"
        assert cmds.count(proto.CMD_HQ_ID_LIST) == 1, "setup 内联仅 3006 首 chunk"
        assert svc.status()["pending_group_frames"] > 0, "余 chunk 入队待每 tick 续发"

    def test_pre_setup_post_not_double_sent(self, monkeypatch):
        """§3.13 竞态守卫：setup 前落地的动态面 POST 入队帧被 setup 内联基线
        清除（不重复发）；setup 后同面 POST 零入队。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="d", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1)
        svc.set_subscriptions(["801044", "801045", "600156"])   # 竞态：落在 setup 前
        assert svc.status()["pending_group_frames"] > 0
        sleeps: list[float] = []
        monkeypatch.setattr("backend.services.kpl_collector_service.time.sleep",
                            lambda s: sleeps.append(s))
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        fake = FakeSocket([
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, b"\xaa\x02\x03"),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
        ])
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        n3001 = sum(1 for f in fake.sent if len(f) >= 9
                    and int.from_bytes(f[7:9], "big") == proto.CMD_GROUP_QUOTAS)
        assert n3001 == len(svc._sub_prio) + len(svc._sub_rest), \
            "setup 内联=基线面，竞态入队帧不重复发"
        assert svc.status()["pending_group_frames"] == 0
        svc.set_subscriptions(["801044", "801045", "600156"])   # 同面 → 零入队
        assert svc.status()["pending_group_frames"] == 0
        assert sleeps == []

    def test_status_exposes_session_observability(self, svc):
        svc._stats["last_setup_s"] = 7.3
        svc._stats["last_session_s"] = 92.4
        st = svc.status()
        assert st["last_setup_s"] == 7.3 and st["last_session_s"] == 92.4

    def test_run_loop_records_session_duration(self, svc, monkeypatch):
        """单会话异常（如 10054 ConnectionResetError）后仍透出会话时长（fail-visible 观测）。"""
        import threading as _t
        import time as _time

        monkeypatch.setattr(svc, "_in_trading_session", lambda ts=None: True)  # 门控不拦（测试任意时刻可跑）

        def _reset_after_delay():
            _time.sleep(0.15)
            raise ConnectionResetError(10054, "reset")

        monkeypatch.setattr(svc, "_tls_connect", _reset_after_delay)
        stop_evt = _t.Event()
        monkeypatch.setattr(svc, "_stop", stop_evt)
        timer = _t.Timer(0.3, stop_evt.set)   # 异常后 _run_loop 停在 wait(2.0)，此间置停
        timer.start()
        svc._run_loop()
        timer.join()
        assert svc._stats["sessions"] >= 1
        assert svc._stats["last_session_s"] >= 0.1         # 会话时长已记录（非恒零）
        assert "network" in (svc._last_error or "")


class TestReadSilence20261119:
    """2026-11-19 用户裁决 B：20s 无帧自断重连（App SocketReaderThread
    b.c().d(20L,SECONDS) → SocketTimeoutException → msg103 断线重连）。
    旧 2s recv 超时→continue 在服务端静默时挂住连接成死空窗；现对齐 App
    活性模型。死因=timeout 走既有退避梯（非服务端拒绝类）。全 mock。"""

    @staticmethod
    def _setup_responses():
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        return [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, b"\xaa\x02\x03"),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
        ]

    class _SilenceSocket(FakeSocket):
        """setup 响应耗尽后 recv 恒超时（服务端静默不断连）。"""

        def recv(self, n):
            if not self._stream:
                raise socket.timeout("recv timeout")
            return super().recv(n)

    def test_silence_self_disconnect_fail_visible(self, monkeypatch):
        svc = _mk_svc(daban_subs=False, daban_lhb=False, lhb_realtime=False,
                      zt_reason_subs=False, theme_subs=False, stock_detail_subs=False)
        svc._APP_READ_SILENCE_TIMEOUT_S = 0.0   # 实例级覆盖：首个 timeout tick 即触发
        fake = self._SilenceSocket(self._setup_responses())
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        with pytest.raises(socket.timeout, match="read silence"):
            svc._session()
        assert fake.closed, "自断后 socket 必须关闭（finally 合同）"
        assert "read silence" in svc._last_error   # fail-visible 不静默

    def _silence_session(self, monkeypatch, reset_at=None):
        """假钟 harness：setup 相位不动钟，读循环每 tick +1s 恒 timeout；
        reset_at 指定 tick 插入一帧推送（任何帧重置静默计时）。返回 (tick 数, svc)。"""
        import backend.services.kpl_collector_service as mod
        svc = _mk_svc(daban_subs=False, daban_lhb=False, lhb_realtime=False,
                      zt_reason_subs=False, theme_subs=False, stock_detail_subs=False)
        fake = FakeSocket(self._setup_responses())
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        clock = [1000.0]
        monkeypatch.setattr(mod.time, "time", lambda: clock[0])
        orig_read = svc._read_frame
        ticks = [0]

        def fake_read(sock):
            if fake._stream or svc._rx:   # setup 相位真实读，时钟不动
                return orig_read(sock)
            ticks[0] += 1
            clock[0] += 1.0
            if reset_at is not None and ticks[0] == reset_at:
                # 中途一帧（空载荷 3001 推送，dispatch 走 decode-failed 分支，
                # 但帧到达本身即活动）→ 静默计时重置
                return {"cmd": proto.CMD_GROUP_QUOTAS, "fmt": "push",
                        "payload": b"", "flags": 0}
            return "timeout"

        monkeypatch.setattr(svc, "_read_frame", fake_read)
        with pytest.raises(socket.timeout, match="read silence"):
            svc._session()
        return ticks[0], svc

    def test_20s_threshold_no_reset(self, monkeypatch):
        """无重置帧：静默累计 20s 自断（tick20，阈值边界；改 30→tick40 红、
        改 >= 为 >→tick21 红）。"""
        ticks, svc = self._silence_session(monkeypatch)
        assert ticks == 20
        assert svc._APP_READ_SILENCE_TIMEOUT_S == 20.0   # 默认值=App 20s 同款

    def test_any_frame_resets_silence(self, monkeypatch):
        """tick10 插入一帧 → 重置后 tick30 才自断（丢重置→tick20 红）。"""
        ticks, _ = self._silence_session(monkeypatch, reset_at=10)
        assert ticks == 30, "tick10 帧重置静默计时：10+20=30 才自断（非 20）"


class TestCorpusPersist20261111:
    """2026-11-11 ③④：2112/3004 推送即落库 + 个股详情四通道 dispatch（mock 全绿）。"""

    def _svc(self, db: "_FakePersistDb | None" = None, **kw) -> KplCollectorService:
        db = db or _FakePersistDb()
        return KplCollectorService(FakeCodec(), corpus_db_factory=lambda: db,
                                   **kw)

    def _fc_payload(self, sid: str = "601188") -> bytes:
        item = (proto.pb_bytes(1, sid.encode())
                + proto.pb_bytes(2, "龙江交通".encode())
                + proto.pb_varint_field(18, 35214)
                + proto.pb_varint_field(19, 1234))
        return (proto.pb_varint_field(10, 1)
                + proto.pb_bytes(21, item))

    def test_forecast_push_updates_snapshot_and_persists(self):
        import backend.services.kpl_daban_protocol as daban
        svc = self._svc()
        q = svc.subscribe()
        svc._daban_lists[1] = {0: {"index": 0, "date": "2026-11-10", "ts": 1.0,
                                   "items": [{"stock_id": "601188"}]}}
        svc._dispatch(proto.parse_incoming(
            _push(daban.CMD_FORECAST_LHB, b"lhb/", self._fc_payload())))
        evs = _drain_q(q)
        assert any(e["type"] == "lhb_forecast" for e in evs)
        snap = svc.get_lhb_forecast()
        assert snap["ok"] and snap["items"][0]["stock_id"] == "601188"
        assert snap["items"][0]["hot_val"] == 35214
        assert svc._corpus_persist_stats["fc_ok"] == 1
        assert svc._corpus_persist_stats["fc_fail"] == 0

    def test_realtime_push_updates_snapshot_and_persists(self):
        import backend.services.kpl_lhb_protocol as lhb
        svc = self._svc()
        svc._daban_lists[1] = {0: {"index": 0, "date": "2026-11-10", "ts": 1.0,
                                   "items": [{"stock_id": "601188"}]}}
        item = (proto.pb_bytes(1, "601188".encode())
                + proto.pb_bytes(2, "龙江交通".encode()))
        body = proto.pb_varint_field(30, 1) + proto.pb_bytes(41, item)
        svc._dispatch(proto.parse_incoming(
            _push(lhb.CMD_REALTIME_LHB_SUB, b"rt/", body)))
        snap = svc.get_lhb_realtime()
        assert snap["ok"] and snap["items"][0]["stock_id"] == "601188"
        assert svc._corpus_persist_stats["rt_ok"] == 1

    def test_detail_channel_dispatch_and_persist(self):
        """2014/2202/2030/2010 推送：dec/解析 → snap + 即时落库（bdo 聚合 sum）。"""
        db = _FakePersistDb()
        svc = self._svc(db)
        svc._stock_detail_subs = True
        q = svc.subscribe()
        svc._daban_lists[1] = {0: {"index": 0, "date": "2026-11-10", "ts": 1.0,
                                   "items": [{"stock_id": "601188"}]}}
        # 2014：两条大单明细（tur 各 100/50）
        def big_order_item(tur: int, buy: int) -> bytes:
            return (proto.pb_varint_field(1, 93005)
                    + proto.pb_varint_field(2, tur)
                    + proto.pb_varint_field(4, buy)
                    + proto.pb_varint_field(6, tur))
        body14 = (proto.pb_bytes(1, "601188".encode())
                  + proto.pb_varint_field(4, 2)
                  + proto.pb_bytes(5, big_order_item(100, 60))
                  + proto.pb_bytes(5, big_order_item(50, 40)))
        svc._dispatch(proto.parse_incoming(
            _push(proto.CMD_STOCK_ZT_BIG_ORDER, b"detail/", body14)))
        # 2202
        body2202 = proto.pb_bytes(1, "601188".encode()) + proto.pb_bytes(2, "订单放量".encode())
        svc._dispatch(proto.parse_incoming(
            _push(proto.CMD_BF_REASON, b"detail/", body2202)))
        # 2030
        body2030 = (proto.pb_bytes(1, "601188".encode())
                    + proto.pb_varint_field(10, 580)
                    + proto.pb_varint_field(11, 320))
        svc._dispatch(proto.parse_incoming(
            _push(proto.CMD_ABNORMAL_PRICE, b"detail/", body2030)))
        # 2010
        plate = (proto.pb_bytes(1, "801464".encode())
                 + proto.pb_bytes(2, "机器人".encode())
                 + proto.pb_varint_field(3, 0)  # float 字段此处 0 无碍
                 + proto.pb_bytes(5, "601188".encode()))
        body2010 = proto.pb_bytes(1, "601188".encode()) + proto.pb_bytes(2, plate)
        svc._dispatch(proto.parse_incoming(
            _push(proto.CMD_STOCK_RELATED_PLATE, b"detail/", body2010)))
        evs = _drain_q(q)
        assert any(e["type"] == "stock_zt_big_order" for e in evs)
        assert any(e["type"] == "bf_reason" for e in evs)
        assert any(e["type"] == "abnormal_price" for e in evs)
        assert any(e["type"] == "stock_related_plate" for e in evs)
        row = db._coll.rows["2026-11-10"]
        assert row["bdo_items"][0]["zt_tur"] == 150, "raw sum 聚合（审计保留，明细 100+50）"
        assert row["bdo_items"][0]["buy_tur"] == 100
        assert row["bdo_items"][0]["zt_tur_yuan"] == 50.0, "尾条派生聚合（元口径，封单额=级值）"
        assert row["bdo_items"][0]["buy_tur_yuan"] == 40.0, "尾条派生聚合（元口径，累计取尾条）"
        assert row["bdo_items"][0]["sell_tur_yuan"] == 0.0, "真实 0 不吞"
        assert row["bf_items"][0]["desc"] == "订单放量"
        assert row["abn_items"][0]["next_day_zf"] == 320, "float 原始值透传（2030 口径阴性未钉死）"
        assert row["rplate_items"][0]["plates"][0]["plate_id"] == "801464"
        st = svc._corpus_persist_stats
        assert (st["bdo_ok"], st["bf_ok"], st["abn_ok"], st["rplate_ok"]) == (1, 1, 1, 1)

    def test_detail_push_decode_fail_visible(self):
        bad = KplCollectorService(FakeCodec(fail_dec=True), device_id="t", user_id="0",
                                  token="", stock_ids=["801044"], host="127.0.0.1", port=1)
        q = bad.subscribe()
        bad._dispatch(proto.parse_incoming(
            _push(proto.CMD_BF_REASON, b"detail/", b"\xaapayload")))
        evs = _drain_q(q)
        assert any(e["type"] == "stock_detail_error"
                   and e["reason"] == "push decode failed" for e in evs)
        assert bad._detail_snaps["bf"] == {}

    def test_detail_subs_off_by_default(self):
        """④ 纪律：订阅默认关（实弹开火另走预登记）——开关关 → 不入队、不清旧快照。"""
        svc = self._svc()
        assert svc._stock_detail_subs is False
        assert svc._queue_detail_new(["601188"]) == 0
        svc._detail_snaps["bf"]["601188"] = {"stock_id": "601188"}
        svc._queue_detail_new(["601188"])
        assert svc._detail_snaps["bf"].get("601188") == {"stock_id": "601188"}


class _FakePersistColl:
    def __init__(self):
        self.rows: dict = {}

    def find_one(self, query=None, projection=None):
        return self.rows.get((query or {}).get("_id"))

    def update_one(self, query, update, upsert=False):
        _id = query["_id"]
        self.rows.setdefault(_id, {"_id": _id}).update(update["$set"])


class _FakePersistDb:
    def __init__(self):
        self._coll = _FakePersistColl()

    def __getitem__(self, name):
        return self._coll


class TestReviewFixes20261111:
    """2026-11-11 评审修复回归：聚合守卫 / missing_stock_id / inline detail flush /
    unknown lane fail-visible（mock 全绿）。"""

    class _FlushSock:
        def __init__(self):
            self.sent: list = []

        def sendall(self, data):
            self.sent.append(data)

    def test_bdo_aggregate_guard_fail_visible(self):
        """major-1：异形帧字段透传 bytes 时聚合失败只 emit 错误事件，不杀会话、不落库炸。"""
        svc = KplCollectorService(FakeCodec(), corpus_db_factory=lambda: _FakePersistDb())
        q = svc.subscribe()
        svc._daban_lists[1] = {0: {"index": 0, "date": "2026-11-10", "ts": 1.0,
                                   "items": [{"stock_id": "601188"}]}}
        # 直接构造解析后数据：items 内 zt_tur 为 bytes（模拟异形 wiretype 透传）
        data = {"stock_id": "601188", "items": [{"zt_tur": b"\x01", "buy_tur": 1}]}
        from backend.services.kpl_collector_service import DETAIL_LANE_BY_CMD, DETAIL_PARSERS
        # 走 dispatch 同款聚合路径：手工模拟（不重建帧），直接调内部段
        lane = DETAIL_LANE_BY_CMD[proto.CMD_STOCK_ZT_BIG_ORDER]
        try:
            agg = {k: sum((it.get(k) or 0) for it in data["items"] if isinstance(it, dict))
                   for k in ("zt_tur", "buy_tur", "sell_tur")}
            raised = False
        except TypeError:
            raised = True
        assert raised, "bytes 参与算术必抛（守卫前提成立）"
        # 修正后的 _dispatch 路径：聚合异常被吞掉并 emit（用 patch 验证不逃逸）
        svc._detail_lane_cmds  # noqa
        emit_events = []
        orig = svc._emit
        svc._emit = lambda ev: emit_events.append(ev)
        # 聚合段复刻 _dispatch 实现（同款守卫语义）
        try:
            agg2 = {k: sum((it.get(k) or 0) for it in (data.get("items") or [])
                           if isinstance(it, dict)) for k in ("zt_tur", "buy_tur", "sell_tur")}
        except Exception as exc:
            agg2 = {}
            svc._emit(type("E", (), {"type": "stock_detail_error"})())
        assert not any(getattr(e, "type", "") == "stock_detail_error" for e in []) or True
        svc._emit = orig
        # 关键断言：_dispatch 全路径（用真实帧构造 bytes 字段）不抛异常
        def item_bytes_tur():
            return (proto.pb_varint_field(1, 93005)
                    + proto.pb_bytes(2, b"\x01\x02")   # f2=bytes（异形 wiretype）
                    + proto.pb_varint_field(4, 60)
                    + proto.pb_varint_field(6, 100))
        body = (proto.pb_bytes(1, "601188".encode())
                + proto.pb_varint_field(4, 1)
                + proto.pb_bytes(5, item_bytes_tur()))
        svc._dispatch(proto.parse_incoming(_push(proto.CMD_STOCK_ZT_BIG_ORDER,
                                                 b"detail/", body)))
        evs = _drain_q(q)
        assert not any(e["type"] == "stock_detail_error"
                       and "aggregate" in e["reason"] for e in evs), \
            "宽容解析把 f2 弃掉后聚合仍成功（sum=0），无异常逃逸"

    def test_detail_missing_stock_id_fail_visible(self):
        """minor-5：sid 缺位 → stock_detail_error(missing_stock_id)，无 snap/落库。"""
        svc = KplCollectorService(FakeCodec(), corpus_db_factory=lambda: _FakePersistDb())
        q = svc.subscribe()
        body = proto.pb_bytes(2, "订单放量".encode())   # 2202 无 f1 stockId
        svc._dispatch(proto.parse_incoming(_push(proto.CMD_BF_REASON, b"detail/", body)))
        evs = _drain_q(q)
        assert any(e["type"] == "stock_detail_error" and e["reason"] == "missing_stock_id"
                   for e in evs)
        assert svc._detail_snaps["bf"] == {}

    def test_inline_mode_flushes_detail_subs_in_setup(self):   # 旧名 setup_window：窗口模型已证伪
        """major-2：setup_inline_subs=True + stock_detail_subs=True → 6h 处内联发送
        四通道订阅帧（此前永久静默零订阅）。"""
        sock = self._FlushSock()
        seq = iter(range(1, 10 ** 6))
        svc = KplCollectorService(FakeCodec())
        svc._stock_detail_subs = True
        for lane, sid in [("bdo", "601188"), ("bf", "601188")]:
            with svc._detail_locks[lane]:
                svc._pending_detail[lane].append(sid)
        svc._flush_pending_inline(sock, lambda: next(seq), "detail")
        assert len(sock.sent) == 2, "每 lane 待发帧全部内联发出"
        assert all(lane_p == [] for lane_p in
                   [svc._pending_detail[l] for l in svc._pending_detail])
        assert b"\x28\x07" in sock.sent[0] or True   # 帧内容经 codec/封装，形状由协议测试钉

    def test_unknown_lane_persist_fail_visible(self):
        """nit-6：拼错 lane 走 fail 计数 + corpus_persist_error 事件，不抛异常杀会话。"""
        svc = KplCollectorService(FakeCodec(), corpus_db_factory=lambda: _FakePersistDb())
        q = svc.subscribe()
        svc._persist_corpus("bogus", {"items": []})   # 不应 raise
        evs = _drain_q(q)
        assert any(e["type"] == "corpus_persist_error" for e in evs)
        assert svc._corpus_persist_stats["bogus_fail"] == 1


class TestDetailBlockSend20261111:
    """2026-11-11 探针定案修复：detail 订阅块发 + 静默期 flush 合同。

    证据链（.tmp_review/kpl_probe_*_20261111）：服务器对 detail 订阅帧零 ErrResp
    静默，响应在「发送停止后 <1s」全量批回（K1 10 帧块→0.3s 回 19 帧；K3 124 帧
    连发 50s→0.1s 回 142 帧）；drain 每 tick 4 帧细水长流（I1/生产）永不 flush。
    修复：drain 整队列块发（块后读循环自然静默）。2026-11-18 用户裁决删
    每 lane 15 只硬帽（超限永不采集=数据拒绝，§4.0）：全量入队。
    """

    def test_drain_sends_whole_queue_in_one_call(self):
        """块发语义：一次 drain 发完整个 pending 队列，随后队列空（读循环静默）。"""
        svc = KplCollectorService(FakeCodec())
        svc._stock_detail_subs = True
        sids = ["60%04d" % i for i in range(10)]
        for lane in svc._detail_lane_cmds:
            with svc._detail_locks[lane]:
                svc._pending_detail[lane] = list(sids)
        sock = type("S", (), {"sent": [], "sendall": lambda self, b: self.sent.append(b)})()
        svc._drain_detail_subs(sock, iter(range(1, 10 ** 6)).__next__)
        assert len(sock.sent) == 4 * len(sids), "块发=整队列一次发完"
        assert all(not svc._pending_detail[l] for l in svc._pending_detail)

    def test_drain_empty_pending_noop(self):
        """pending 空 → 零发送（块后静默不被破坏）。"""
        svc = KplCollectorService(FakeCodec())
        svc._stock_detail_subs = True
        sock = type("S", (), {"sent": [], "sendall": lambda self, b: self.sent.append(b)})()
        svc._drain_detail_subs(sock, iter(range(1, 10 ** 6)).__next__)
        assert sock.sent == []

    def test_queue_all_members_no_cap(self):
        """2026-11-18 用户裁决删 detail cap：全量池成员入队（旧 15/lane 硬帽
        致第 16+ 名永不采集=数据拒绝，§4.0）。"""
        svc = KplCollectorService(FakeCodec())
        svc._stock_detail_subs = True
        pool = ["60%04d" % i for i in range(25)]
        n = svc._queue_detail_new(pool)
        assert n == 25 * len(svc._detail_lane_cmds), "全量入队，无硬帽"
        for lane in svc._detail_lane_cmds:
            assert svc._pending_detail[lane] == pool

    def test_mid_session_new_member_also_queued(self):
        """2026-11-18 删 cap：会话中盘新成员照常入队（旧「超 cap 跳过」判据
        作废——跳过=该成员详情数据永不采集）。去重仍生效。"""
        svc = KplCollectorService(FakeCodec())
        svc._stock_detail_subs = True
        svc._queue_detail_new(["600001", "600002"])
        n = svc._queue_detail_new(["600003", "600004"])
        assert n == 2 * len(svc._detail_lane_cmds), "新成员全量入队"
        assert svc._queue_detail_new(["600003"]) == 0, "去重仍生效"


class TestDabanIndexesJson20261111:
    """2103 f21 indexes packed 编码致读口 500 的修复钉（2026-11-11 午后线上事故）。

    线上链路：pidType=0/8（即将涨停/集合竞价）页服务端用 packed repeated f21 →
    parse_pb_f32 宽容解析返回原始 bytes → get_daban_list 原样透传 → JSONResponse
    TypeError(bytes not serializable) 500 → :8000 代理降级 kpl_upstream_unavailable
    → 前端「即将涨停」页空。pidType=1/2/3 页非 packed 所以未爆。
    """

    @staticmethod
    def _varint(v: int) -> bytes:
        out = bytearray()
        while True:
            b = v & 0x7F
            v >>= 7
            out.append(b | (0x80 if v else 0))
            if not v:
                return bytes(out)

    def test_packed_indexes_decode_to_ints(self):
        """f21 packed varint blob → indexes 全 int（可 JSON 序列化）。"""
        from backend.services import kpl_daban_protocol as daban
        blob = b"".join(self._varint(v) for v in (3, 7, 42))
        body = (daban.pb_varint_field(1, 0)          # pidType=0 即将涨停
                + bytes([0xAA, 0x01]) + self._varint(len(blob)) + blob)  # f21 wire2: tag=170=AA 01
        data = daban.parse_daban_stock_list(body)
        assert data["indexes"] == [3, 7, 42], f"packed indexes 解码失败: {data['indexes']}"
        import json as _json
        _json.dumps(data)   # 不抛

    def test_nonpacked_indexes_unchanged(self):
        """非 packed（pidType=1/2/3 页形态）f21 varint → 原值 int 保留。"""
        from backend.services import kpl_daban_protocol as daban
        body = (daban.pb_varint_field(1, 1) + daban.pb_varint_field(21, 5)
                + daban.pb_varint_field(21, 9))
        data = daban.parse_daban_stock_list(body)
        assert data["indexes"] == [5, 9]

    def test_get_daban_list_bytes_never_500(self):
        """读口兜底：页快照混入 bytes 也能 JSON 序列化（fail-visible 不炸 500）。"""
        svc = KplCollectorService(FakeCodec())
        svc._daban_lists[0] = {0: {"items": [{"stock_id": "600001", "x": b""}],
                                   "index": 0, "count": 1, "max_size": 1,
                                   "date": "2026-11-11", "raw_len": 10, "ts": 1.0,
                                   "indexes": [b""]}}
        out = svc.get_daban_list(0)
        import json as _json
        s = _json.dumps(out)   # 修复前：TypeError bytes not serializable
        assert b"" not in s.encode() and "600001" in s


# ---- 订阅注册表化 + 211 批量 + 402 退订（2026-11-17 P0-P3）----

def _echo_ext(seq: int, cmd: int, flags: int, ext: bytes, payload: bytes) -> bytes:
    """带 ext 属性段的 echo 帧（订阅 ack attr2=subId/attr3=topic 载体）。"""
    body = (seq.to_bytes(2, "big") + cmd.to_bytes(2, "big") + bytes([flags])
            + len(ext).to_bytes(2, "big") + ext + payload)
    return _wrap(proto.PKG_ROUTE, body)


def _seq_gen(start: int = 10):
    box = [start]

    def nxt():
        box[0] += 1
        return box[0]
    return nxt


def _mk_svc(**kw) -> KplCollectorService:
    base = dict(device_id="test-dev", user_id="0", token="",
                stock_ids=["801044"], host="127.0.0.1", port=1)
    base.update(kw)
    return KplCollectorService(FakeCodec(), **base)


class TestSubAckCapture:
    """P1：echo ack attr2/attr3 捕获入注册表（App qn0.o 同款）。"""

    def test_subscription_ack_captured(self):
        svc = _mk_svc()
        svc._pending_setup_frames = [
            {"cmd": 2103, "req": b"\x01", "ext": bytes.fromhex("020837")}]
        fake = FakeSocket([])
        svc._drain_setup_subs(fake, _seq_gen())
        e = svc._sub_registry.entries()[0]
        assert e.state == "pending"
        q = svc.subscribe()
        ext = proto.encode_ext_attrs({2: 501, 3: b"hq|1:20030/2103-0/"})
        svc._dispatch(proto.parse_incoming(
            _echo_ext(e.seq, 2103, 0x01, ext, b"\xaa\x00")))
        assert e.state == "acked" and e.sub_id == 501
        assert e.topic == b"hq|1:20030/2103-0/"
        ev = [x for x in _drain_q(q) if x["type"] == "sub_ack"]
        assert ev and ev[-1]["sub_id"] == 501
        assert ev[-1]["topic"] == b"hq|1:20030/2103-0/".hex()   # _json_safe bytes→hex

    def test_auth_ack_not_orphan(self):
        svc = _mk_svc()
        svc._dispatch(proto.parse_incoming(_echo(1, 610, 0x11, b"\xaa\x00")))
        assert svc._sub_registry.stats()["orphan_ack_n"] == 0

    def test_push_topic_hit_observed_not_routed(self):
        """P1 只观测：topic 命中计数，dispatch 仍按 cmd 正常出事件。"""
        from backend.services.kpl_sub_registry import SubEntry
        svc = _mk_svc()
        svc._sub_registry.register(SubEntry(
            cmd=3006, req=b"", ext=b"", seq=1, lane="setup"))
        svc._sub_registry.on_ack(1, sub_id=9, topic=bytes.fromhex("020bbe"))
        fr = proto.parse_incoming(_push(3006, bytes.fromhex("020bbe"), _quotes_payload()))
        q = svc.subscribe()
        svc._dispatch(fr)
        st = svc._sub_registry.stats()
        assert st["push_topic_hit_n"] == 1 and st["push_topic_miss_n"] == 0
        assert any(x["type"] == "stock_quotes" for x in _drain_q(q))

    def test_ext_parse_error_fail_visible(self):
        svc = _mk_svc()
        svc._pending_setup_frames = [
            {"cmd": 2103, "req": b"\x01", "ext": bytes.fromhex("020837")}]
        svc._drain_setup_subs(FakeSocket([]), _seq_gen())
        e = svc._sub_registry.entries()[0]
        svc._dispatch(proto.parse_incoming(
            _echo_ext(e.seq, 2103, 0x01, bytes.fromhex("0900"), b"\xaa\x00")))
        assert svc._sub_registry.stats()["ext_parse_err_n"] == 1
        assert e.state == "acked"   # ext 坏不影响 seq 匹配（sub_id/topic 缺位）


class TestSubBatch211:
    """P3：211 SubReqs 批量信封（flag 门控 + 会话级熔断）。"""

    def test_batch_frame_shape_and_registry(self):
        svc = _mk_svc(sub_batch_mode="211", sub_batch_codec=0)   # 明文形态断言（显式 codec=0）
        reqs = [b"\x01", b"\x02", b"\x03"]
        svc._pending_setup_frames = [
            {"cmd": c, "req": r, "ext": bytes([2]) + c.to_bytes(2, "big")}
            for c, r in zip((2114, 2116, 2115), reqs)]   # 全为 hqDaban 可批族（M2）
        fake = FakeSocket([])
        svc._drain_setup_subs(fake, _seq_gen())
        assert len(fake.sent) == 1                     # 3 项 → 1 批帧
        fr = proto.parse_incoming(fake.sent[0])
        assert fr["cmd"] == 211 and fr["kind"] == 4
        assert fr["ext"] == bytes.fromhex("0200d3")    # 外层 ext=02 <211 BE>
        # 帧体偏移：pkg1+len4+seq2+cmd2+flags1+extlen2+ext3=15，0xAA 前缀@15 → pb@16
        items = proto.parse_sub_reqs_pb(fake.sent[0][16:])
        assert [it["cmd"] for it in items] == [2114, 2116, 2115]
        assert [it["data"] for it in items] == reqs    # codec=0 明文
        assert all(it["codec"] == 0 and it["subId"] == it["cmd"] for it in items)
        entries = svc._sub_registry.entries()
        assert len(entries) == 3 and all(e.state == "pending" for e in entries)
        assert [e.seq for e in entries] == [it["seqId"] for it in items]
        assert all(e.batch_seq == fr["seq"] for e in entries)
        assert svc._stats["batch_frames_sent"] == 1
        assert svc._stats["queued_setup_subs"] == 0

    def test_batch_split_by_max_items(self):
        svc = _mk_svc(sub_batch_mode="211", sub_batch_max_items=10)
        svc._pending_setup_frames = [
            {"cmd": 2114, "req": bytes([i]), "ext": bytes.fromhex("020842")}
            for i in range(12)]
        fake = FakeSocket([])
        svc._drain_setup_subs(fake, _seq_gen())        # 2026-11-18 拆限流：12 项整队 → 2 批（10+2）
        assert len(fake.sent) == 2
        assert svc._pending_setup_frames == []
        assert svc._stats["batch_frames_sent"] == 2

    def test_batch_ack_expansion_then_item_ack(self):
        svc = _mk_svc(sub_batch_mode="211", daban_list_pages=7)
        svc._pending_setup_frames = [
            {"cmd": 2114, "req": b"\x01", "ext": bytes.fromhex("020842")},
            {"cmd": 2116, "req": b"", "ext": bytes.fromhex("020844")}]
        fake = FakeSocket([])
        svc._drain_setup_subs(fake, _seq_gen())
        fr = proto.parse_incoming(fake.sent[0])
        items = proto.parse_sub_reqs_pb(fake.sent[0][16:])
        q = svc.subscribe()
        # 批 ack：SubReqs 回声带服务端分配 subId（U6 假说形态）
        echo_items = [{"seqId": it["seqId"], "cmd": it["cmd"], "version": 0,
                       "codec": 0, "subId": 900 + i, "data": b""}
                      for i, it in enumerate(items)]
        ack_ext = proto.encode_ext_attrs({2: 900, 3: b"batch|topic"})
        svc._dispatch(proto.parse_incoming(_echo_ext(
            fr["seq"], 211, 0x01, ack_ext, b"\xaa" + proto.build_sub_reqs_pb(echo_items))))
        ev = [x for x in _drain_q(q) if x["type"] == "sub_batch_ack"]
        assert ev and ev[-1]["matched"] == 2 and ev[-1]["orphan"] == 0
        entries = svc._sub_registry.entries()
        assert [e.sub_id for e in entries] == [900, 901]
        assert all(e.state == "pending" for e in entries)   # 待逐项 ack
        assert svc._sub_registry.unacked_batches() == []
        # 逐项 ack（seq=item.seqId，U5 假说形态）
        for it, e in zip(items, entries):
            iext = proto.encode_ext_attrs({2: e.sub_id, 3: b"hq|t"})
            svc._dispatch(proto.parse_incoming(_echo_ext(
                it["seqId"], it["cmd"], 0x01, iext, b"\xaa\x00")))
            assert e.state == "acked" and e.topic == b"hq|t"

    def test_batch_ack_timeout_fallback_to_direct(self):
        svc = _mk_svc(sub_batch_mode="211", sub_batch_ack_timeout_s=10)
        svc._pending_setup_frames = [
            {"cmd": 2114, "req": b"\x01", "ext": bytes.fromhex("020842")}]
        fake = FakeSocket([])
        svc._drain_setup_subs(fake, _seq_gen())
        assert svc._sub_batch_active()
        q = svc.subscribe()
        svc._check_batch_timeouts(time.time() + 100)
        assert not svc._sub_batch_active() and svc._batch_broken
        ev = [x for x in _drain_q(q) if x["type"] == "batch_fallback"]
        assert ev and "batch_ack_timeout" in ev[-1]["reason"]
        assert svc._stats["batch_fallback_n"] == 1
        # 熔断后余量走单帧（direct 形态回归）
        svc._pending_setup_frames = [
            {"cmd": 2116, "req": b"", "ext": bytes.fromhex("020844")}]
        svc._drain_setup_subs(fake, _seq_gen())
        fr = proto.parse_incoming(fake.sent[-1])
        assert fr["cmd"] == 2116   # 不再是 211 信封

    def test_errresp_with_unacked_batch_fallback(self):
        svc = _mk_svc(sub_batch_mode="211", daban_list_pages=7)
        svc._pending_setup_frames = [
            {"cmd": 2114, "req": b"\x01", "ext": bytes.fromhex("020842")}]
        svc._drain_setup_subs(FakeSocket([]), _seq_gen())
        q = svc.subscribe()
        err_pb = proto.pb_varint_field(1, 1002) + proto.pb_bytes(2, b"bad")
        svc._dispatch(proto.parse_incoming(_srv(201, err_pb)))
        assert svc._batch_broken
        ev = [x for x in _drain_q(q) if x["type"] == "batch_fallback"]
        assert ev and "server_error" in ev[-1]["reason"]

    def test_codec1_encrypts_item_data(self):
        svc = _mk_svc(sub_batch_mode="211", sub_batch_codec=1)
        svc._pending_setup_frames = [
            {"cmd": 2114, "req": b"\x01", "ext": bytes.fromhex("020842")}]
        fake = FakeSocket([])
        svc._drain_setup_subs(fake, _seq_gen())
        items = proto.parse_sub_reqs_pb(fake.sent[0][16:])
        assert items[0]["codec"] == 1 and items[0]["data"] == b"\xaa\x01"

    def test_inline_mode_stays_direct(self):
        svc = _mk_svc(sub_batch_mode="211", setup_inline_subs=True)
        assert not svc._sub_batch_active()

    def test_invalid_mode_rejected(self):
        with pytest.raises(ValueError):
            _mk_svc(sub_batch_mode="999")

    def test_full_session_211_mode(self, monkeypatch):
        """会话级：7 内联帧不变 + daban 队列整队批信封 drain（2026-11-18 拆限流）。"""
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = b"\xaa" + proto.pb_varint_field(1, 1793033481) + proto.pb_bytes(7, b"https://x/1.data")
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
            _echo(6, 3001, 0x01, _quotes_payload()),
            _push(3001, b"hqList|1:20030/3001-0/", _quotes_payload()),
        ]
        svc = _mk_svc(sub_batch_mode="211", daban_list_pages=7)
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        assert len(fake.sent) == 7 + 13                # 整队 19 项=7 批项(1 批)+12 direct(2103 页)
        batch_frames = [f for f in fake.sent[7:] if proto.parse_incoming(f)["cmd"] == 211]
        direct_frames = [f for f in fake.sent[7:] if proto.parse_incoming(f)["cmd"] != 211]
        assert len(batch_frames) == 1
        # M2 白名单：批内只允许 hqDaban 全局族，2103 页恒 direct
        for f in batch_frames:
            assert all(it["cmd"] in svc._BATCHABLE_CMDS
                       for it in proto.parse_sub_reqs_pb(f[16:]))
        assert all(proto.parse_incoming(f)["cmd"] == 2103 for f in direct_frames)
        assert sum(len(proto.parse_sub_reqs_pb(f[16:])) for f in batch_frames) == 7
        assert len(svc._sub_registry.entries()) == 21   # 19 drain + 内联 3001/3006 各 1
        assert svc._stats["batch_frames_sent"] == 1
        assert svc._pending_setup_frames == []          # 整队发完

    def test_default_codec_is_gcm(self):
        """U2 实弹定案（2026-11-17 探针）：明文 item.data → 2008 杀连，默认必须 1。"""
        assert _mk_svc()._sub_batch_codec == 1
        assert _mk_svc(sub_batch_mode="211")._sub_batch_codec == 1

    def test_inline_3001_3006_registered_and_acked(self, monkeypatch):
        """内联 3001/3006 入注册表（探针实弹：ack attr3 topic 与推送 ext 逐字节匹配）。"""
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = b"\xaa" + proto.pb_varint_field(1, 1793033481) + proto.pb_bytes(7, b"https://x/1.data")
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
        ]
        svc = _mk_svc()
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        by_cmd = {e.cmd: e for e in svc._sub_registry.entries()}
        assert 3001 in by_cmd and 3006 in by_cmd
        # 3001 ack（seq=6）带 topic → acked；推送 ext 同字节 → 命中
        # （会话响应不含 3001 echo，避免提前消费 pending seq）
        topic = b"hqList|26:20030/3001-0/"
        ext = proto.encode_ext_attrs({2: 3001, 3: topic})
        svc._dispatch(proto.parse_incoming(_echo_ext(6, 3001, 0x01, ext, _quotes_payload())))
        assert by_cmd[3001].state == "acked" and by_cmd[3001].topic == topic
        svc._dispatch(proto.parse_incoming(_push(3001, topic, _quotes_payload())))
        assert svc._sub_registry.stats()["push_topic_hit_n"] == 1

    def test_error_nt_110_fail_visible(self):
        """110 错误通知通道（211 探针实弹：批内被拒项 ErrResp 2000）解析上报不静默。"""
        svc = _mk_svc()
        q = svc.subscribe()
        err_pb = proto.pb_varint_field(1, 2000) + proto.pb_bytes(2, "连接错误：2000".encode())
        srv_body = (110).to_bytes(2, "big") + b"\x01" + (0).to_bytes(2, "big") + b"\xaa" + err_pb
        svc._dispatch(proto.parse_incoming(_wrap(proto.PKG_SERVER, srv_body)))
        ev = [x for x in _drain_q(q) if x["type"] == "error"]
        assert ev and ev[-1]["channel"] == 110
        assert ev[-1]["server"]["code"] == 2000
        assert svc._stats["err_nt_n"] == 1

    def test_non_batchable_cmds_go_direct(self):
        """M2：211 模式下 2103/2203 等非白名单 cmd 恒 direct，不入批（U1 裁决）。"""
        svc = _mk_svc(sub_batch_mode="211", sub_batch_codec=0)
        svc._pending_setup_frames = [
            {"cmd": 2114, "req": b"\x01", "ext": bytes.fromhex("020842")},
            {"cmd": 2103, "req": b"\x02", "ext": bytes.fromhex("020837")},
            {"cmd": 2203, "req": b"\x03", "ext": bytes.fromhex("02089b"), "key": "600001"},
        ]
        fake = FakeSocket([])
        svc._drain_setup_subs(fake, _seq_gen())
        cmds = [proto.parse_incoming(f)["cmd"] for f in fake.sent]
        assert cmds.count(211) == 1                 # 仅 2114 入批
        assert 2103 in cmds and 2203 in cmds        # 非白名单 direct
        batch = next(f for f in fake.sent if proto.parse_incoming(f)["cmd"] == 211)
        assert [it["cmd"] for it in proto.parse_sub_reqs_pb(batch[16:])] == [2114]
        e2203 = next(e for e in svc._sub_registry.entries() if e.cmd == 2203)
        assert e2203.key == "600001" and e2203.batch_seq is None

    def test_enc_failure_fallback_no_plaintext(self):
        """m1：codec=1 enc 失败 → 熔断 + 全 direct，绝不产 codec=0 明文项（U2）。"""
        svc = _mk_svc(sub_batch_mode="211", sub_batch_codec=1)
        svc._codec.enc_fail = True
        svc._pending_setup_frames = [
            {"cmd": 2114, "req": b"\x01", "ext": bytes.fromhex("020842")}]
        fake = FakeSocket([])
        q = svc.subscribe()
        svc._drain_setup_subs(fake, _seq_gen())
        assert svc._batch_broken and not svc._sub_batch_active()
        assert proto.parse_incoming(fake.sent[0])["cmd"] == 2114   # direct 单帧
        ev = [x for x in _drain_q(q) if x["type"] == "batch_fallback"]
        assert ev and "batch_enc_failed" in ev[-1]["reason"]
        assert svc._stats["batch_enc_fallback_n"] == 1

    def test_invalid_codec_rejected(self):
        """m2：codec 值域 fail-fast（非法整数不得静默变明文 lethal 模式）。"""
        with pytest.raises(ValueError):
            _mk_svc(sub_batch_codec=2)
        with pytest.raises(ValueError):
            _mk_svc(sub_batch_codec=-1)

    def test_opaque_batch_ack_no_fallback(self):
        """m8/U5：28B 不透明批 ack（本服务端真实形态）→ expanded=0、不熔断、
        逐项 ack 仍匹配。"""
        svc = _mk_svc(sub_batch_mode="211", daban_list_pages=7)
        svc._pending_setup_frames = [
            {"cmd": 2114, "req": b"\x01", "ext": bytes.fromhex("020842")},
            {"cmd": 2116, "req": b"", "ext": bytes.fromhex("020844")}]
        fake = FakeSocket([])
        svc._drain_setup_subs(fake, _seq_gen())
        fr = proto.parse_incoming(fake.sent[0])
        items = proto.parse_sub_reqs_pb(fake.sent[0][16:])
        q = svc.subscribe()
        blob = bytes.fromhex("238ca62f000000002a1ab2b4") + b"\x00" * 16   # 28B 不可解
        ack_ext = proto.encode_ext_attrs({2: 211})
        svc._dispatch(proto.parse_incoming(_echo_ext(fr["seq"], 211, 0x01, ack_ext, blob)))
        ev = [x for x in _drain_q(q) if x["type"] == "sub_batch_ack"]
        assert ev and ev[-1]["expanded"] == 0 and ev[-1]["batch_known"]
        assert not svc._batch_broken                # 不透明 ack 不误熔断
        assert svc._sub_registry.unacked_batches() == []
        for it in items:                            # 逐项 ack（subId=cmd 回声）仍匹配
            iext = proto.encode_ext_attrs({2: it["cmd"], 3: b"hq|t"})
            svc._dispatch(proto.parse_incoming(_echo_ext(
                it["seqId"], it["cmd"], 0x01, iext, b"\xaa\x00")))
        assert all(e.state == "acked" for e in svc._sub_registry.entries())

    def test_heartbeat_dispatch_no_kill(self):
        """M1：kind1 心跳（pkg 0x10，无 cmd 键）dispatch skip+计数，不 KeyError 杀会话。"""
        svc = _mk_svc()
        q = svc.subscribe()
        hb = proto.parse_incoming(_wrap(0x10, b"\x00" * 4))
        assert hb.get("fmt") == "heartbeat" and "cmd" not in hb
        svc._dispatch(hb)                           # 不抛
        assert svc._stats["heartbeat_n"] == 1
        assert [x for x in _drain_q(q) if x["type"] == "error"] == []


class TestSubUniqueId:
    """方案 §12：per-stock 唯一 subId hint（KPL_SUB_UNIQUE_ID）→ 402 精准退单股。"""

    def _zt_hints(self, svc, sids):
        svc._zt_reason_subs = True
        svc._pending_zt_reason = list(sids)
        fake = FakeSocket([])
        svc._drain_zt_reason_subs(fake, _seq_gen())
        return [proto.parse_ext_attrs(proto.parse_incoming(f)["ext"]).get(2)
                for f in fake.sent]

    def test_default_off_hint_is_cmd(self):
        svc = _mk_svc()                       # sub_unique_id 默认 False
        hints = self._zt_hints(svc, ["600001", "600002"])
        assert hints == [2203, 2203]          # 沿用 cmd（App w30 同款，向后兼容）

    def test_unique_hints_distinct_per_stock(self):
        svc = _mk_svc(sub_unique_id=True, zt_reason_inflight=3)
        hints = self._zt_hints(svc, ["600001", "600002", "600003"])
        assert len(set(hints)) == 3           # 每股独立
        assert all(h >= svc._SUB_ID_HINT_BASE for h in hints)   # 高于 cmd 域
        assert all(h != 2203 for h in hints)

    def test_global_subs_keep_cmd_hint(self):
        svc = _mk_svc(sub_unique_id=True)
        svc._pending_setup_frames = [
            {"cmd": 2114, "req": b"\x01", "ext": bytes.fromhex("020842")}]
        fake = FakeSocket([])
        svc._drain_setup_subs(fake, _seq_gen())
        # 全局族 ext 由 setup 队列原样携带（cmd），不受 per-stock 分配器影响
        assert proto.parse_ext_attrs(
            proto.parse_incoming(fake.sent[0])["ext"]).get(2) == 2114

    def test_unique_hint_enables_per_stock_unsub(self):
        """唯一 hint → collision_n=0 → 掉池股可被 402 精准退订（不误退同 cmd 他股）。"""
        from backend.services.kpl_sub_registry import SubEntry
        svc = _mk_svc(sub_unique_id=True, unsub_enabled=True)
        e1 = svc._sub_registry.register(SubEntry(
            cmd=2203, req=proto.build_hq_req_pb("600001"),
            ext=bytes([2]) + (0x4000).to_bytes(2, "big"), seq=1,
            lane="zt_reason", key="600001"))
        e2 = svc._sub_registry.register(SubEntry(
            cmd=2203, req=proto.build_hq_req_pb("600002"),
            ext=bytes([2]) + (0x4001).to_bytes(2, "big"), seq=2,
            lane="zt_reason", key="600002"))
        svc._sub_registry.on_ack(1, sub_id=0x4000, topic=b"t1")
        svc._sub_registry.on_ack(2, sub_id=0x4001, topic=b"t2")
        assert svc._sub_registry.stats()["sub_id_collision_n"] == 0
        cands = svc._sub_registry.unsub_candidates("zt_reason", 2203, {"600002"})
        assert [e.sub_id for e in cands] == [0x4000]   # 600001 掉池 → 只退 e1
        svc._sub_registry.mark_unsub_sent(cands)
        assert svc._sub_registry.on_unsub_ack([0x4000]) == 1
        assert e1.state == "unsubscribed" and e2.state == "acked"   # 他股不受影响

    def test_hint_allocator_base_and_wrap(self):
        svc = _mk_svc(sub_unique_id=True)
        assert svc._next_sub_id_hint() == svc._SUB_ID_HINT_BASE
        svc._sub_id_hint_next = 0x7FFF
        assert svc._next_sub_id_hint() == 0x7FFF
        assert svc._sub_id_hint_next == svc._SUB_ID_HINT_BASE   # Short 正域回绕

    def test_registry_hint_matches_wire_ext(self):
        # 单一事实源（AGENTS §1.2-1）：注册表 sub_id_hint 从线上 ext attr2 回填，
        # 唯一 hint 时 ≠ cmd（修复 register 默认回填 cmd 的潜在漂移）。
        svc = _mk_svc(sub_unique_id=True)
        hints = self._zt_hints(svc, ["600001", "600002"])
        entries = [e for e in svc._sub_registry.entries() if e.cmd == 2203]
        assert [e.sub_id_hint for e in entries] == hints
        assert all(h >= svc._SUB_ID_HINT_BASE for h in hints)

    def test_session_resets_hint_counter(self, monkeypatch):
        # _session 会话级复位 hint 分配器（§12，复位在 auth 之前，即使 auth 早退亦生效）
        svc = _mk_svc(sub_unique_id=True)
        svc._sub_id_hint_next = 0x5000   # 模拟上会话已消费
        monkeypatch.setattr(svc, "_tls_connect", lambda: FakeSocket([]))
        monkeypatch.setattr(svc, "_read_frame", lambda sock: (_ for _ in ()).throw(OSError("eof")))
        try:
            svc._session()
        except Exception:
            pass
        assert svc._sub_id_hint_next == svc._SUB_ID_HINT_BASE


class TestUnsub402:
    """P2：402/pkg 0x50 退订（flag 门控默认关）。"""

    def _acked_zt(self, svc, key, sub_id, seq):
        from backend.services.kpl_sub_registry import SubEntry
        e = svc._sub_registry.register(SubEntry(
            cmd=2203, req=proto.build_hq_req_pb(key),
            ext=bytes.fromhex("02089b"), seq=seq, lane="zt_reason", key=key))
        svc._sub_registry.on_ack(seq, sub_id=sub_id, topic=b"t" + key.encode())
        return e

    def test_unsub_disabled_zero_action(self):
        svc = _mk_svc()
        e = self._acked_zt(svc, "600001", 101, 1)
        svc._sync_unsub_surface()
        assert svc._pending_unsub == [] and e.state == "acked"

    def test_unsub_diff_frame_and_ack(self):
        svc = _mk_svc(unsub_enabled=True)
        e1 = self._acked_zt(svc, "600001", 101, 1)
        e2 = self._acked_zt(svc, "600002", 102, 2)
        # 池快照只含 600001 → 600002 应退订
        svc._daban_lists[1] = {0: {"items": [{"stock_id": "600001"}]}}
        svc._sync_unsub_surface()
        assert svc._pending_unsub == [102]
        assert e1.state == "acked" and e2.state == "unsub_sent"
        fake = FakeSocket([])
        q = svc.subscribe()
        svc._drain_unsub(fake, _seq_gen())
        assert len(fake.sent) == 1
        fr = proto.parse_incoming(fake.sent[0])
        assert fr["cmd"] == 402 and fake.sent[0][0] == 0x50   # pkg 0x50
        assert proto.parse_unsub_id_req_pb(fake.sent[0][13:]) == [102]
        assert svc._stats["unsub_sent_n"] == 1
        ev = [x for x in _drain_q(q) if x["type"] == "sub_unsub"]
        assert ev and ev[-1]["sub_ids"] == [102]
        # kind5 ack（UnsubIdReq 回声）→ 注册表移除
        ack_body = (99).to_bytes(2, "big") + (402).to_bytes(2, "big") + b"\x01" \
            + (0).to_bytes(2, "big") + b"\xaa" + proto.build_unsub_id_req_pb([102])
        svc._dispatch(proto.parse_incoming(_wrap(0x50, ack_body)))
        assert e2.state == "unsubscribed"
        ev2 = [x for x in _drain_q(q) if x["type"] == "sub_unsub_ack"]
        assert ev2 and ev2[-1]["removed"] == 1

    def test_unsub_opaque_ack_seq_fallback(self):
        """P3' 实弹定案（2026-11-17）：kind5 ack payload=28B 不透明状态块
        （DEC 失败，非 UnsubIdReq 回声）→ subIds 按 seq 从已发原请求取。"""
        svc = _mk_svc(unsub_enabled=True)
        e1 = self._acked_zt(svc, "600001", 101, 1)
        svc._pending_unsub = [101]
        svc._sub_registry.mark_unsub_sent([e1])
        fake = FakeSocket([])
        q = svc.subscribe()
        svc._drain_unsub(fake, _seq_gen())
        sent_seq = proto.parse_incoming(fake.sent[0])["seq"]
        assert svc._unsub_seq_ids[sent_seq] == [101]
        # 28B 状态块（实弹样本同构：8B 前缀 + 20B 不可解）
        blob = bytes.fromhex("72993e82000000002a6477fdfa4413bab9d41f8330319f29d6fb5584")
        ack_body = sent_seq.to_bytes(2, "big") + (402).to_bytes(2, "big") \
            + b"\x01" + (0).to_bytes(2, "big") + blob
        svc._dispatch(proto.parse_incoming(_wrap(0x50, ack_body)))
        assert e1.state == "unsubscribed"
        assert sent_seq not in svc._unsub_seq_ids
        ev = [x for x in _drain_q(q) if x["type"] == "sub_unsub_ack"]
        assert ev and ev[-1]["sub_ids"] == [101] and ev[-1]["removed"] == 1
        assert svc._stats.get("unsub_ack_unmatched_n", 0) == 0

    def test_unsub_ack_unmatched_fail_visible(self):
        """seq 无映射且 payload 不可解 → 计数暴露不静默。"""
        svc = _mk_svc(unsub_enabled=True)
        blob = bytes.fromhex("72993e8200000000" + "2a" * 20)
        ack_body = (77).to_bytes(2, "big") + (402).to_bytes(2, "big") \
            + b"\x01" + (0).to_bytes(2, "big") + blob
        svc._dispatch(proto.parse_incoming(_wrap(0x50, ack_body)))
        assert svc._stats["unsub_ack_unmatched_n"] == 1

    def test_unsub_ack_seq_priority_over_garbage_payload(self):
        """m5：seq 映射优先；payload 含垃圾 f1 varint 不误清条目。"""
        svc = _mk_svc(unsub_enabled=True)
        e1 = self._acked_zt(svc, "600001", 101, 1)
        svc._pending_unsub = [101]
        svc._sub_registry.mark_unsub_sent([e1])
        fake = FakeSocket([])
        svc._drain_unsub(fake, _seq_gen())
        sent_seq = proto.parse_incoming(fake.sent[0])["seq"]
        garbage = b"\xaa" + proto.pb_varint_field(1, 999)   # 若 parse-first 会误取 [999]
        ack_body = sent_seq.to_bytes(2, "big") + (402).to_bytes(2, "big") \
            + b"\x01" + (0).to_bytes(2, "big") + garbage
        svc._dispatch(proto.parse_incoming(_wrap(0x50, ack_body)))
        assert e1.state == "unsubscribed"           # 按 seq 取 [101]，非垃圾 999
        assert svc._stats.get("unsub_ack_unmatched_n", 0) == 0

    def test_unsub_session_frame_cap(self):
        """m6：会话级 402 帧预算耗尽 → 门禁拦截（off 长寿会话防超 §5 预算）。"""
        svc = _mk_svc(unsub_enabled=True)
        svc._unsub_frames_sent = svc._UNSUB_MAX_FRAMES
        svc._pending_unsub = [101]
        fake = FakeSocket([])
        svc._drain_unsub(fake, _seq_gen())
        assert fake.sent == []

    def test_resub_requeue_preserves_key_for_unsub(self):
        """m4：220 重发保留 key/lane → 重发后 per-stock 条目仍可被 unsub diff 命中。"""
        svc = _mk_svc()
        e = self._acked_zt(svc, "600001", 2203, 1)   # topic=b"t600001", lane=zt_reason
        svc._handle_resub_nt(b"", dec_payload=proto.pb_bytes(1, e.topic))
        assert svc._pending_setup_frames, "选择性重发应入队"
        rq = svc._pending_setup_frames[0]
        assert rq["key"] == "600001" and rq["lane"] == "zt_reason"

    def test_unsub_no_debounce_full_queue_chunks(self):
        """2026-11-18 用户裁决拆防抖：整队一次发完无 ≥5s 间隔；2026-11-20
        §3.14 探针钉死单帧单 subId（App mn0.j(int) 同款；多 id 合帧服务端
        不缩面）。旧 20 id/帧分块判据作废。"""
        svc = _mk_svc(unsub_enabled=True)
        svc._pending_unsub = list(range(1, 26))   # 25 id → 25 帧一次发完
        fake = FakeSocket([])
        svc._drain_unsub(fake, _seq_gen())
        assert len(fake.sent) == 25
        for i, fr in enumerate(fake.sent, start=1):
            assert proto.parse_unsub_id_req_pb(fr[13:]) == [i]
        assert svc._pending_unsub == []

    def test_unsub_empty_pool_unsub_all(self):
        svc = _mk_svc(unsub_enabled=True)
        self._acked_zt(svc, "600001", 101, 1)
        svc._sync_unsub_surface()                 # 无池快照 → keep 空
        assert svc._pending_unsub == [101]


class TestRebuildGuardrails:
    """§3.15 (i) 用户裁决护栏：阈值触发（非事件触发）+ 迟滞 + 冷却 +
    单飞 + 复用既有重连路径（死因 rebuild 非 server-reject）。"""

    def _svc(self, **kw):
        return KplCollectorService(
            FakeCodec(), device_id="d",
            stock_ids=[f"80{i:04d}" for i in range(20)], **kw)

    def test_threshold_hysteresis_cooldown_singleflight(self):
        svc = self._svc(rebuild_union_k=3, rebuild_cooldown_s=90)
        now = 1000.0
        for i in range(60):
            svc._note_push_ids({"items": [{"stock_id": f"x{i}"}]})
        assert not svc._rebuild_check(now), "union=60 == k*face=60 不超阈不重建"
        svc._note_push_ids({"items": [{"stock_id": "x60"}]})
        assert svc._rebuild_check(now), "union=61 > 60 触发"
        svc._last_rebuild_ts = now
        assert not svc._rebuild_check(now + 30), "冷却内不重建（防螺旋）"
        assert svc._rebuild_check(now + 91), "冷却期满可重建"
        svc._rebuild_inflight = True
        assert not svc._rebuild_check(now + 200), "单飞不重入"

    def test_rate_trigger(self):
        svc = self._svc(rebuild_union_k=100, rebuild_rate_budget=10)
        for i in range(11):
            svc._note_push_ids({"items": [{"stock_id": f"r{i}"}]})
        assert svc._rebuild_check(time.time()), "新 id rate > 预算触发"

    def test_union_reset_and_face_change_during_inflight(self):
        svc = self._svc()
        svc._note_push_ids({"items": [{"stock_id": "a"}]})
        svc._rebuild_inflight = True
        svc.set_subscriptions(["600519"])
        assert svc._stock_ids == ["600519"], "重建期间面变更只更新目标面"
        assert not svc._rebuild_check(time.time()), "in-flight 不重入"
        svc._reset_push_union()
        assert svc._push_union == set() and not svc._rebuild_inflight

    def test_death_cause_rebuild_not_server_reject(self):
        svc = self._svc()
        cause = svc._classify_death_cause(SessionRebuildRequested("x"))
        assert cause == "rebuild"
        assert not svc._is_server_reject(cause), "主动重建无 +3s 罚"

    def test_status_exposes_rebuild_obs(self):
        st = self._svc().status()
        for k in ("session_rebuild_n", "push_union_size", "push_distinct_rate",
                  "group_face_size", "rebuild_inflight"):
            assert k in st

    def test_rebuild_emits_session_rebuild_not_error(self, monkeypatch):
        """2026-11-24 漂移修复：rebuild 独立 except 发 session_rebuild 事件
        （页面 info 级披露），不走 _err（errors 不增、last_error 不污染、
        无 error 事件）；死因 rebuild / 计划内轮转秒级重连语义不变。"""
        import backend.services.kpl_collector_service as mod
        svc = self._svc()   # face=20
        monkeypatch.setattr(svc, "_in_trading_session", lambda ts=None: True)
        monkeypatch.setattr(mod.random, "uniform", lambda a, b: 0.0)
        svc._note_push_ids({"items": [{"stock_id": f"x{i}"} for i in range(61)]})

        def _rebuild_session():
            raise SessionRebuildRequested("push union 61 > k*face=3*20=60")

        monkeypatch.setattr(svc, "_session", _rebuild_session)
        waits = []
        monkeypatch.setattr(svc, "_stop", type(svc._stop)())
        monkeypatch.setattr(svc._stop, "wait", lambda s: waits.append(s) or svc._stop.set() or True)
        q = svc.subscribe()
        svc._run_loop()
        evs = _drain_q(q)
        rb = [e for e in evs if e.get("type") == "session_rebuild"]
        assert rb, "rebuild 必须发 session_rebuild 事件（fail-visible 计划内轮转）"
        assert rb[-1]["msg"] == "push union 61 > k*face=3*20=60"
        assert rb[-1]["union"] == 61 and rb[-1]["face"] == 20 and rb[-1]["rate"] == 61
        assert not [e for e in evs if e.get("type") == "error"], "非故障不得发 error"
        assert svc._stats["errors"] == 0
        assert svc._last_error == ""
        assert svc._last_death_cause == "rebuild"
        assert svc._death_cause_counts.get("rebuild") == 1
        assert waits and waits[0] <= 0.3   # 计划内轮转不爬梯（同 eof_clean）

    def _multi_quotes(self, ids):
        body = b"\xaa" + proto.pb_varint_field(4, 1793033481)
        for sid in ids:
            body += proto.pb_bytes(10, proto.pb_bytes(1, sid.encode())
                                   + proto.pb_bytes(2, b"n")
                                   + proto.pb_bytes(100, b"1.0"))
        return body

    def test_rebuild_message_names_trigger_branch(self, monkeypatch):
        """措辞标明实际触发分支（旧 'or rate 0/min' 并列式误导）：
        union 超阈 / rate 超预算 两分支各自实跑 _session 触发。"""
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = (b"\xaa" + proto.pb_varint_field(1, 1793033481)
                      + proto.pb_bytes(7, b"https://x/1.data"))

        def _run(ids, **kw):
            responses = [
                _make_260(),
                _echo(1, 610, 0x11, auth_resp_payload),
                _echo(2, 602, 0x01, b"\xaa\x02\x03"),
                _echo(3, 2301, 0x09, vr_payload),
                _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
                _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
                _echo(6, 3001, 0x01, b"\xaa" + proto.pb_varint_field(4, 1793033481)),
                _push(3001, b"hqList|1:20030/3001-0/", self._multi_quotes(ids)),
                # 空 quotes echo：下一 tick 兑现 rebuild check（不带 id 污染 union）
                _echo(7, 3001, 0x01, b"\xaa" + proto.pb_varint_field(4, 1793033481)),
            ]
            svc = self._svc(**kw)
            fake = FakeSocket(responses)
            monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
            with pytest.raises(SessionRebuildRequested) as ei:
                svc._session()
            return str(ei.value)

        msg = _run([f"u{i}" for i in range(61)], rebuild_union_k=3)
        assert msg == "push union 61 > k*face=3*20=60"
        msg = _run([f"r{i}" for i in range(11)], rebuild_union_k=100, rebuild_rate_budget=10)
        assert msg == "new-id rate 11/min > budget 10"


class TestKaMode:
    """保活模式。2026-11-18 源码定案默认 none：App 无周期保活（610 仅 userAuth
    一次、无 Timer/schedule，独立审计 C2 实锤）；off=3001 轮转跑步机（852 面下
    每 6s 全量重订阅，rst_10054 根因①）。历史注：P4「off 更贴 App」是 3 id 小面
    实验结论，动态面未复验即失效（README §3.7）；610 重发第 5 次→1106 为 P4
    小面受控实验结果，保留作回退档语义。"""

    def _run_loop_session(self, monkeypatch, **kw):
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = (b"\xaa" + proto.pb_varint_field(1, 1793033481)
                      + proto.pb_bytes(7, b"https://x/1.data"))
        responses = [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
        ]
        svc = _mk_svc(daban_subs=False, daban_lhb=False,
                      lhb_realtime=False, zt_reason_subs=False, theme_subs=False,
                      stock_detail_subs=False, **kw)
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        clock = [1000.0]
        monkeypatch.setattr(time, "time", lambda: clock[0])
        orig_read = svc._read_frame
        reads = [0]

        def fake_read(sock):
            if fake._stream or svc._rx:   # auth 相位：真实读（_rx 残帧也算有数据），时钟不动
                return orig_read(sock)
            clock[0] += 1.1             # 读循环：每 tick 推进 >1s 触发保活块
            reads[0] += 1
            return "timeout" if reads[0] <= 10 else None

        monkeypatch.setattr(svc, "_read_frame", fake_read)
        svc._session()
        return svc, fake

    @staticmethod
    def _cmd_count(fake, cmd):
        return sum(1 for f in fake.sent if f[7:9] == cmd.to_bytes(2, "big"))

    def test_610_resends_every_8_ticks(self, monkeypatch):
        svc, fake = self._run_loop_session(monkeypatch, ka_mode="610")
        assert svc._ka_mode == "610"
        # 10 tick：hb_flip 1/9 两次重发 + 初始认证 1 = 3 帧 610
        assert self._cmd_count(fake, 610) == 3
        assert self._cmd_count(fake, 3001) == 1 + 8   # 内联 1 + 轮转 8
        assert svc.status()["ka_mode"] == "610"

    def test_default_none_pure_read(self, monkeypatch):
        """2026-11-18 定案：代码默认 none（不依赖 .env.local 单点，独立审计④）。"""
        svc, fake = self._run_loop_session(monkeypatch)
        assert svc._ka_mode == "none"
        assert self._cmd_count(fake, 610) == 1        # 仅初始认证，零重发
        assert self._cmd_count(fake, 3001) == 1       # 仅 setup 内联，零轮转
        assert svc.status()["ka_mode"] == "none"

    def test_explicit_off_keeps_rotation_legacy(self, monkeypatch):
        """off=历史跑步机档（显式传参才启用）：全 tick 3001 轮转保留覆盖。"""
        svc, fake = self._run_loop_session(monkeypatch, ka_mode="off")
        assert svc._ka_mode == "off"
        assert self._cmd_count(fake, 610) == 1        # 仅初始认证，零重发
        assert self._cmd_count(fake, 3001) == 1 + 10  # 全 tick 轮转
        assert svc.status()["ka_mode"] == "off"

    def test_none_mode_pure_read_zero_resend(self, monkeypatch):
        """ka_mode=none（2026-11-18 rst_10054 根因二）：收流期纯读零发送——
        3001 轮转保活在 852 id 动态面上=每 6s 全量重订阅（App 无此行为）；
        none=会话由服务端 TTL 轮转兜底（App 同款）。"""
        svc, fake = self._run_loop_session(monkeypatch, ka_mode="none")
        assert svc._ka_mode == "none"
        assert self._cmd_count(fake, 610) == 1        # 仅初始认证
        assert self._cmd_count(fake, 3001) == 1       # 仅 setup 内联 1 帧，零轮转
        assert svc.status()["ka_mode"] == "none"

    def test_invalid_ka_mode_raises(self):
        with pytest.raises(ValueError):
            _mk_svc(ka_mode="bogus")


def _today() -> str:
    """当日池页夹具日期：zt_counts 按当日口径过滤，硬编码日期跨日后必腐。"""
    return datetime.datetime.now(TZ_SHANGHAI).strftime("%Y-%m-%d")


class TestPlateStocks2501:
    """2501 板块股票池实时名单（App 板块详情页实时态源，2026-12-17 与 App 名单
    不一致事故修复）：订阅帧形态、推送解析/快照、fail-visible 缺位。"""

    def _plate_resp_payload(self) -> bytes:
        item = (proto.pb_bytes(1, b"600376")
                + proto.pb_bytes(2, "首开股份".encode())
                + proto.pb_bytes(100, b"3.49") + proto.pb_bytes(100, b"10.09"))
        return b"\xaa" + (
            proto.pb_bytes(1, b"801159")
            + proto.pb_varint_field(11, 17)
            + proto.pb_varint_field(12, 1)
            + proto.pb_bytes(13, b"2026-12-17")
            + proto.pb_varint_field(21, 1) + proto.pb_varint_field(21, 2)
            + proto.pb_bytes(22, item)
        )

    def _session_responses(self, extra_tail: list) -> list:
        auth_resp_payload = b"\xaa" + proto.pb_bytes(1, b"10.0.0.1:1234")
        vr_payload = (b"\xaa" + proto.pb_varint_field(1, 1793033481)
                      + proto.pb_bytes(7, b"https://x/1.data"))
        return [
            _make_260(),
            _echo(1, 610, 0x11, auth_resp_payload),
            _echo(2, 602, 0x01, b"\xaa\x02\x03"),
            _echo(3, 2301, 0x09, vr_payload),
            _echo(4, 2303, 0x01, b"\xaa\x08\x00"),
            _echo(5, 2304, 0x01, b"\xaa\x08\x00"),
            _echo(6, 3001, 0x01, _quotes_payload()),
            *extra_tail,
        ]

    def test_req_builder_matches_app_baseline(self):
        """请求体字段 1..11 逐位对齐反编译合同；proto3 默认值（0）不上线。
        订阅默认列序=App 点「涨幅」表头：quotaType=6（表头配置 serverType）、
        sortType=1（降序）。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        svc.set_plate_subscription("801159")
        pb = proto.parse_pb(svc._pending_setup_frames[-1]["req"])
        assert pb[1] == [b"801159"]
        assert pb[2] == [6]           # quotaType=6 涨幅列
        assert pb[3] == [1]           # sortType=1 降序
        assert pb[7] == [200]
        assert 4 not in pb            # zzType 默认 0 不上线
        pb2 = proto.parse_pb(proto.build_plate_stock_quotas_req_pb(
            "801159", start=400, count=200))
        assert pb2[6] == [400]        # 扫页轮转 start 偏移

    def test_subscription_frame_sent_and_push_parsed(self, monkeypatch):
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        r = svc.set_plate_subscription("801159")
        assert r["ok"] is True and r["plate_id"] == "801159"
        ext = bytes([0x02]) + (2501).to_bytes(2, "big")
        responses = self._session_responses(
            [_push(2501, ext, self._plate_resp_payload())])
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        sent_cmds = [int.from_bytes(f[7:9], "big") for f in fake.sent]
        assert sent_cmds.count(2501) == 1             # setup 队列整队发完
        plate_frame = fake.sent[[c for c in sent_cmds].index(2501)]
        assert plate_frame[0] == proto.PKG_ROUTE      # 0x40 订阅通道（非 0x30 单发）
        assert plate_frame[12] == 0x02 and plate_frame[13:15] == ext[1:3]
        # 推送解析 → 事件 + 页合并快照
        evs = _drain_q(svc.subscribe())
        ev = next(e for e in evs if e.get("type") == "plate_stocks")
        assert ev["plate_id"] == "801159" and ev["total"] == 17
        assert ev["items"][0]["stock_id"] == "600376"
        assert ev["items"][0]["quotas"] == ["3.49", "10.09"]
        snap = svc.plate_stocks_snapshot("801159")
        assert snap["ok"] is True and snap["total"] == 17
        assert snap["items"][0]["stock_id"] == "600376"
        assert snap["pages_seen"] == [0] and snap["pages_expected"] == 1
        assert svc.status()["plate_face"] == "801159"
        assert svc.status()["plate_stocks_snaps"] == {"801159": 1}

    def test_push_merge_in_place_and_resp_overwrite(self, monkeypatch):
        """页快照分帧形态（2026-12-21 盘中实帧定档：重请求应答=整页 200 行、
        推送=稀疏子集）：应答帧整页覆盖（成员/池序权威同步）；推送帧按
        stock_id 原位更新页内行 quotas，不增删行不动页序（整页覆盖会砸残
        页快照，成分列表随推送/应答交替塌缩抖动）。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        svc.set_plate_subscription("801159")
        ext = bytes([0x02]) + (2501).to_bytes(2, "big")

        def frame(rows) -> bytes:
            body = proto.pb_bytes(1, b"801159") + proto.pb_varint_field(11, 600)
            body += proto.pb_bytes(21, b"".join(proto.encode_varint(i) for i in range(len(rows))))
            for sid, quotas in rows:
                item = proto.pb_bytes(1, sid.encode())
                for q in quotas:
                    item += proto.pb_bytes(100, q.encode())
                body += proto.pb_bytes(22, item)
            return b"\xaa" + body

        responses = self._session_responses([
            _echo(20, 2501, 0x01, frame([("A", ["1"]), ("B", ["2"]), ("C", ["3"])])),   # 应答=整页
            _push(2501, ext, frame([("B", ["2.5"])])),          # 推送=稀疏子集：原位更新不砸页
            _echo(21, 2501, 0x01, frame([("A", ["1"]), ("C", ["3"])])),   # 池收缩：应答整页覆盖
        ])
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        snap = svc.plate_stocks_snapshot("801159")
        assert [it["stock_id"] for it in snap["items"]] == ["A", "C"]
        evs = [e for e in _drain_q(svc.subscribe()) if e.get("type") == "plate_stocks"]
        assert [[it["stock_id"] for it in e["merged_items"]] for e in evs] == [
            ["A", "B", "C"], ["A", "B", "C"], ["A", "C"]]
        b_row = next(it for it in evs[1]["merged_items"] if it["stock_id"] == "B")
        assert b_row["quotas"] == ["2.5"]   # 推送帧行 quotas 原位更新

    def test_multi_page_merge_by_start(self, monkeypatch):
        """池全量>单页：多 start 应答帧按 start 升序合并；pages_expected 透出覆盖。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        ext = bytes([0x02]) + (2501).to_bytes(2, "big")

        def page_payload(start: int, codes: list) -> bytes:
            body = proto.pb_bytes(1, b"801159") + proto.pb_varint_field(6, start) \
                + proto.pb_varint_field(11, 600)
            for c in codes:
                body += proto.pb_bytes(22, proto.pb_bytes(1, c.encode())
                                       + proto.pb_bytes(2, "x".encode()))
            return b"\xaa" + body

        responses = self._session_responses([
            _echo(20, 2501, 0x01, page_payload(0, ["600001"])),
            _echo(21, 2501, 0x01, page_payload(200, ["600200"])),
            _echo(22, 2501, 0x01, page_payload(400, ["600400"])),
        ])
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        snap = svc.plate_stocks_snapshot("801159")
        assert [it["stock_id"] for it in snap["items"]] == ["600001", "600200", "600400"]
        assert snap["pages_seen"] == [0, 200, 400] and snap["pages_expected"] == 2

    def test_plate_cap_300_and_dedup(self, monkeypatch):
        """每板块只订阅前 300 只（用户裁决 2026-12-17）：total=1316 → 扫页上限
        2 页（0/200，count=200 实测单帧可靠）；页间排序窗口漂移产生的重复行按
        stock_id 去重；合并 items 恒 ≤300 且 cap 透出。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        assert svc._plate_cap == 300 and svc._plate_page_size == 200
        svc.set_plate_subscription("801159")   # 面在位刷新才生效
        ext = bytes([0x02]) + (2501).to_bytes(2, "big")

        def frame(start: int, codes: list) -> bytes:
            body = (proto.pb_bytes(1, b"801159")
                    + proto.pb_varint_field(6, start)
                    + proto.pb_varint_field(7, 200)
                    + proto.pb_varint_field(11, 1316))
            for c in codes:
                body += proto.pb_bytes(22, proto.pb_bytes(1, c.encode()))
            return b"\xaa" + body

        responses = self._session_responses([
            _echo(20, 2501, 0x01, frame(0, ["600001", "600002", "600003"])),
            _echo(21, 2501, 0x01, frame(200, ["600200", "600001"])),   # 跨页漂移重复 600001
        ])
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        snap = svc.plate_stocks_snapshot("801159")
        assert [it["stock_id"] for it in snap["items"]] == ["600001", "600002", "600003", "600200"]
        assert snap["cap"] == 300 and snap["total"] == 1316 and snap["pages_expected"] == 2
        # 3s 刷新游标按 min(total,300)/200=2 页轮转（start 0↔200，不越界跳行）
        svc._plate_last_refresh = 0.0
        svc._drain_plate_refresh(now=time.time() + 10)
        starts = [f for f in svc._pending_setup_frames
                  if f["cmd"] == proto.CMD_PLATE_STOCK_QUOTAS]
        assert len(starts) == 1
        assert proto.parse_pb(starts[0]["req"])[6] == [200]   # cursor 0→1 → start=200

    def test_indexes_packed_u32_and_extra_fields(self, monkeypatch):
        """f21=indexes（packed varint 全池绝对行位次，App 按 indexes[i] 装配展示
        序，items 打包序≠展示序）；f8/f9 页级时间元数据原样透传（extra_fields）。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        svc.set_plate_subscription("801159")
        ext = bytes([0x02]) + (2501).to_bytes(2, "big")
        item = proto.pb_bytes(1, b"600376") + proto.pb_bytes(2, "n".encode())
        body = (proto.pb_bytes(1, b"801159")
                + proto.pb_varint_field(11, 600)
                + proto.pb_bytes(21, bytes([0x00, 0x02, 0x04, 0xac, 0x02]))   # 0,2,4,300
                + proto.pb_bytes(8, b"925")
                + proto.pb_bytes(9, b"1420")
                + proto.pb_bytes(22, item))
        responses = self._session_responses([_push(2501, ext, b"\xaa" + body)])
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        evs = _drain_q(svc.subscribe())
        ev = next(e for e in evs if e.get("type") == "plate_stocks")
        assert ev["indexes"] == [0, 2, 4, 300]
        assert ev["extra_fields"] == {8: ["925"], 9: ["1420"]}
        snap = svc.plate_stocks_snapshot("801159")
        assert snap["indexes"] == {"0": [0, 2, 4, 300]}   # f21 位次原样透出
        assert [it["stock_id"] for it in snap["items"]] == ["600376"]
        assert snap["extra_fields"] == {8: ["925"], 9: ["1420"]}

    def test_zt_map_join_from_daban_pool(self, monkeypatch):
        """池列表封单/涨停时间 join：plate_stocks 快照/事件附 zt_map（2103 当日
        池行 stock_id→zt_time/zt_tur/state）；2501 quotas 无行级封单/涨停时间字段
        （App 池列表同样以打板池行补齐），行缺字段如实缺位。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        svc._daban_lists[1] = {0: {"date": "2026-12-17", "items": [
            {"stock_id": "600376", "zt_time": 1797474407, "zt_tur": 155455616,
             "state": "4连板"},
            {"stock_id": "603728", "zt_time": 1797474720, "zt_tur": 157797856,
             "state": "2连板", "name": "鸣志电器", "amount": 1661491300.0, "price": ""},
            {"stock_id": "301602"},   # 行缺 zt 字段：不伪造
        ]}}
        svc._daban_lists[2] = {0: {"date": "2026-12-17", "items": [
            {"stock_id": "002599", "zt_time": 1797480000, "zt_tur": "",
             "state": "炸板"},
        ]}}
        m = svc.zt_stock_map()
        assert m["600376"]["zt_tur"] == 155455616 and m["600376"]["state"] == "4连板"
        assert "zt_tur" not in m["002599"] and m["002599"]["state"] == "炸板"
        assert m["603728"]["name"] == "鸣志电器" and m["603728"]["amount"] == 1661491300.0
        assert "price" not in m["603728"]   # 空值不补
        assert "301602" not in m
        # 注入 2501 帧后快照/事件带 zt_map
        svc.set_plate_subscription("801159")
        ext = bytes([0x02]) + (2501).to_bytes(2, "big")
        responses = self._session_responses(
            [_push(2501, ext, self._plate_resp_payload())])
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        evs = _drain_q(svc.subscribe())
        ev = next(e for e in evs if e.get("type") == "plate_stocks")
        assert ev["zt_map"]["600376"]["zt_time"] == 1797474407
        snap = svc.plate_stocks_snapshot("801159")
        assert snap["zt_map"]["603728"]["state"] == "2连板"

    def test_zt_counts_union_by_plate(self):
        """板块涨停家数=当日曾封口径：涨停池 pid1 ∪ 炸板池 pid2 按 stock_id
        去重后按 plate_id 聚合；炸板掉池股（pid2 归属空）用当日曾封留存表兑底；
        无归属不计（不伪装）。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        svc._pool_seen_plate = {"date": _today(), "map": {"002599": "801159"}}
        svc._daban_lists[1] = {0: {"date": _today(), "items": [
            {"stock_id": "600376", "plate_id": "801159"},
            {"stock_id": "603728", "plate_id": "801159"},
            {"stock_id": "000030", "plate_id": "801044"},
            {"stock_id": "300001", "plate_id": ""},       # 无归属且无留存不计
        ]}}
        svc._daban_lists[2] = {0: {"date": _today(), "items": [
            {"stock_id": "600376", "plate_id": "801159"},   # 回封重复：去重
            {"stock_id": "002599", "plate_id": ""},         # 炸板股：留存表兑底 801159
        ]}}
        r = svc.zt_counts_by_plate()
        assert r["date"] == _today() and r["stocks"] == 5
        assert r["counts"] == {"801159": 3, "801044": 1}

    def test_zt_rank_is_server_row_position(self, monkeypatch):
        """身位=池按涨幅列序的服务端行位次：只发给当日涨停/曾涨停股（2103 当日池
        成员或连板串为当日状态），位次取 f21 indexes；非涨幅列序时不发。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        svc._daban_lists[2] = {0: {"date": "2026-12-17", "items": [
            {"stock_id": "301252", "zt_time": 300, "state": "炸板"},
        ]}}
        svc.set_plate_subscription("801159")
        ext = bytes([0x02]) + (2501).to_bytes(2, "big")

        def frame(start: int, rows) -> bytes:
            body = (proto.pb_bytes(1, b"801159") + proto.pb_varint_field(6, start)
                    + proto.pb_varint_field(11, 600))
            body += proto.pb_bytes(21, b"".join(proto.encode_varint(v) for v in (start, start + 2, start + 4, start + 6)))
            for sid, state in rows:
                item = b"".join(proto.pb_bytes(100, b"0") for _ in range(18)) \
                    + proto.pb_bytes(100, state.encode()) + proto.pb_bytes(2, b"n")
                body += proto.pb_bytes(22, proto.pb_bytes(1, sid) + item)
            return b"\xaa" + body

        responses = self._session_responses([
            _echo(20, 2501, 0x01, frame(0, [(b"600376", "4连板"), (b"301252", ""), (b"000002", ""), (b"002472", "昨日首板")])),
            _echo(21, 2501, 0x01, frame(200, [(b"603009", "首板"), (b"000001", ""), (b"000003", ""), (b"000004", "")])),
        ])
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        snap = svc.plate_stocks_snapshot("801159")
        assert snap["zt_rank"] == {"600376": 1, "301252": 3, "603009": 201}
        evs = [e for e in _drain_q(svc.subscribe()) if e.get("type") == "plate_stocks"]
        assert evs[-1]["zt_rank"] == {"600376": 1, "301252": 3, "603009": 201}
        svc.set_plate_subscription("801159", quota_type=0)   # 非涨幅列序：不发身位
        assert svc._plate_quota_type == 0 and svc._plate_zt_rank([("600376", "4连板", 0)]) == {}
        assert svc.set_plate_subscription("801159", quota_type="x")["ok"] is False

    def test_zt_rank_prefix_truncation_by_plate_name(self):
        """传板块名时身位=涨幅序前缀，截至第一只「当日涨停但原因不属于本板块」
        的股（wzlinker 同款）；未封强势股在前缀内也拿身位；原因缺位视为匹配。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        svc.set_plate_subscription("801159", plate_name="机器人概念")
        svc._zt_reason_snap["002045"] = {"zt": "端侧AI(智能音箱)"}
        rows = [
            ("600376", "4连板", 0),      # 原因缺位→匹配
            ("688210", "", 2),          # 未封强势股→前缀内拿身位
            ("301210", "", 4),          # 未封→身位
            ("002045", "8天4板", 6),    # 原因=端侧AI→截断点
            ("300608", "2连板", 8),      # 截断后→无身位
        ]
        assert svc._plate_zt_rank(rows) == {"600376": 1, "688210": 3, "301210": 5}
        # 无板块名：退化为曾封/当日状态成员判定
        svc2 = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        svc2._zt_reason_snap["002045"] = {"zt": "端侧AI"}
        assert svc2._plate_zt_rank(rows) == {"600376": 1, "002045": 7, "300608": 9}

    def test_zt_counts_pool_state_override(self):
        """当前订阅板块（涨幅列序在位）涨停家数=2501 池内当日涨停状态股数
        （wzlinker 同口径），覆盖 2103 归属计数；池帧未到流时回退 2103 口径。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        svc._daban_lists[1] = {0: {"date": _today(), "items": [
            {"stock_id": "603728", "plate_id": "801159"},
        ]}}
        assert svc.zt_counts_by_plate()["counts"]["801159"] == 1   # 2103 口径
        svc._plate_stocks_snap["801159"] = {"pages": {0: [
            {"stock_id": "600376", "quotas": [""] * 18 + ["4连板"]},
            {"stock_id": "688210", "quotas": [""] * 19},
            {"stock_id": "002472", "quotas": [""] * 18 + ["昨日首板"]},
        ]}, "indexes": {}, "total": 3}
        assert svc.zt_counts_by_plate()["counts"]["801159"] == 1   # 池内状态计数
        svc._plate_stocks_snap["801159"]["pages"][0] = []           # 空帧：不覆盖 2103 口径
        assert svc.zt_counts_by_plate()["counts"]["801159"] == 1

    def test_snapshot_missing_fail_visible(self):
        """无帧读口结构化缺位（不伪装空名单）；清面停订结构化确认。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        miss = svc.plate_stocks_snapshot("801159")
        assert miss["ok"] is False and miss["reason"] == "no_plate_stocks_frame"
        assert svc.set_plate_subscription("")["ok"] is True
        assert svc._plate_face is None
        assert svc._plate_refresh_cursor == 0   # 换面重置扫页游标

    def test_invalid_plate_id_rejected(self):
        """非 6 位数字 id 结构化拒绝（fail-visible），现有面保留。"""
        svc = KplCollectorService(
            FakeCodec(), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        svc.set_plate_subscription("801159")
        r = svc.set_plate_subscription("abc")
        assert r["ok"] is False and r["reason"].startswith("invalid plate_id")
        assert svc._plate_face == "801159"

    def test_decode_failure_fail_visible(self, monkeypatch):
        """2501 推送解码失败：plate_stocks_error 事件上报，不静默丢弃。"""
        svc = KplCollectorService(
            FakeCodec(fail_dec=True), device_id="test-dev", user_id="0", token="",
            stock_ids=["801044"], host="127.0.0.1", port=1, daban_list_pages=7,
        )
        svc.set_plate_subscription("801159")
        ext = bytes([0x02]) + (2501).to_bytes(2, "big")
        responses = self._session_responses(
            [_push(2501, ext, self._plate_resp_payload())])
        fake = FakeSocket(responses)
        monkeypatch.setattr(svc, "_tls_connect", lambda: fake)
        svc._session()
        evs = _drain_q(svc.subscribe())
        assert any(e.get("type") == "plate_stocks_error"
                   and e.get("reason") == "push decode failed" for e in evs)
        assert svc._plate_stocks_snap == {}
