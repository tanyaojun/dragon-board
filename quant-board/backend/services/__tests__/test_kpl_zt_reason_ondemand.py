# -*- coding: utf-8 -*-
"""2203 涨停原因单股按需订阅（App 详情屏生命周期同款）——全 mock。

订阅面合同：同一时刻至多 N 只股在订；快照到流或超时即 402 退订，队首补位；
已到流股当日不重订（跨会话），定时重扫刷新；涨停池页日期非当日不入队。
"""
from __future__ import annotations

import queue
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.services import kpl_daban_protocol as daban  # noqa: E402
from backend.services import kpl_socket_protocol as proto  # noqa: E402
from backend.services.kpl_collector_service import KplCollectorService  # noqa: E402
from backend.snapshot_collector.trading_calendar import TZ_SHANGHAI  # noqa: E402

NUL2 = b"\x00\x00"


def _wrap(pkg: int, body: bytes) -> bytes:
    return bytes([pkg]) + len(body).to_bytes(4, "big") + body


def _push(cmd: int, ext: bytes, payload: bytes) -> bytes:
    body = len(ext).to_bytes(2, "big") + ext + cmd.to_bytes(2, "big") + b"\x01" + NUL2 + payload
    return _wrap(proto.PKG_PUSH, body)


def _drain_q(q) -> list:
    evs = []
    while True:
        try:
            evs.append(q.get_nowait())
        except queue.Empty:
            return evs


class FakeCodec:
    def wbe(self, challenge, device_id, conn_type, cur_time):
        return "ab" * 95

    def exec(self, challenge, d):
        return 1

    def enc(self, plain: bytes):
        return b"\xaa" + plain

    def dec(self, cipher_hex: str):
        raw = bytes.fromhex(cipher_hex)
        return raw[1:] if raw.startswith(b"\xaa") else raw


class FakeSocket:
    def __init__(self):
        self.sent: list = []
        self.closed = False

    def settimeout(self, t):
        pass

    def recv(self, n):
        return b""

    def sendall(self, data):
        self.sent.append(data)

    def close(self):
        self.closed = True


def _svc(**kw) -> KplCollectorService:
    base = dict(device_id="t", user_id="0", token="", stock_ids=["801044"],
                host="127.0.0.1", port=1, zt_reason_subs=True, theme_subs=False,
                unsub_enabled=True, sub_unique_id=True)
    base.update(kw)
    return KplCollectorService(FakeCodec(), **base)


def _reasons_payload(sid: str) -> bytes:
    return proto.pb_bytes(1, sid.encode()) + proto.pb_bytes(2, "算力".encode())


def _sent_cmd(fr: bytes) -> int:
    """客户端帧：pkg(1)+len(4)+seq(2)+cmd(2)。"""
    return int.from_bytes(fr[7:9], "big")


def _2203(sock: FakeSocket) -> list:
    return [fr for fr in sock.sent if _sent_cmd(fr) == proto.CMD_HQ_REASONS]


def _402(sock: FakeSocket) -> list:
    return [fr for fr in sock.sent if _sent_cmd(fr) == proto.CMD_UNSUB]


def _ack_entry(svc: KplCollectorService, sid: str) -> int:
    """把 sid 的 2203 注册表条目置为已 ack（服务端分配 subId 回填）。"""
    e = next(e for e in svc._sub_registry.entries()
             if e.lane == "zt_reason" and e.key == sid)
    svc._sub_registry.on_ack(e.seq, sub_id=e.sub_id_hint, topic=b"tp-" + sid.encode(),
                             now=time.time())
    return e.sub_id


def _arrive(svc: KplCollectorService, sid: str) -> None:
    svc._dispatch(proto.parse_incoming(_push(proto.CMD_HQ_REASONS, b"test/", _reasons_payload(sid))))


def _page(pid: int, rows: list, date: str = "") -> bytes:
    body = proto.pb_varint_field(1, pid) + proto.pb_varint_field(4, 0)
    for sid, name, q0 in rows:
        body += proto.pb_bytes(20, proto.pb_bytes(1, sid.encode())
                               + proto.pb_bytes(2, name.encode())
                               + proto.pb_bytes(100, q0.encode()))
    body += proto.pb_varint_field(22, len(rows) * 30)
    if date:
        body += proto.pb_bytes(23, date.encode())
    return body


class TestZtReasonOnDemand:
    def test_inflight_cap_one_stock_per_slot(self):
        svc = _svc(zt_reason_inflight=2)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_zt_reason_new([f"6000{i:02d}" for i in range(20)])
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        # 20 只排队，首 tick 只发在订上限 2 帧；余量留队
        assert len(_2203(sock)) == 2
        assert len(svc._pending_zt_reason) == 18
        assert sorted(svc._zt_reason_inflight) == ["600000", "600001"]

    def test_no_pool_level_burst_without_arrivals(self):
        svc = _svc(zt_reason_inflight=2, zt_reason_timeout_s=3600)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_zt_reason_new([f"6000{i:02d}" for i in range(100)])
        for _ in range(50):
            svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert len(_2203(sock)) == 2   # 无到流则面不扩张

    def test_snapshot_arrival_unsubs_and_frees_slot(self):
        svc = _svc(zt_reason_inflight=2)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_zt_reason_new(["000001", "000002", "000003"])
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        sub_id = _ack_entry(svc, "000001")
        _arrive(svc, "000001")
        assert "000001" in svc._zt_reason_done and "000001" not in svc._zt_reason_inflight
        # 下一 tick：000001 的 subId 入退订队；退订未发出前不放新订阅
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert svc._pending_unsub == [sub_id]
        assert len(_2203(sock)) == 2
        # 402 单帧单 subId（App mn0.j 同款）
        svc._drain_unsub(sock, lambda: next(seq))
        fr = _402(sock)
        assert len(fr) == 1 and fr[0][0] == proto.PKG_UNSUB
        assert svc._pending_unsub == []
        # 再下一 tick：队首 000003 补位
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert len(_2203(sock)) == 3
        assert sorted(svc._zt_reason_inflight) == ["000002", "000003"]
        face = svc.status()["zt_reason_face"]
        assert face["inflight"] == 2 and face["queued"] == 0 and face["done_n"] == 1

    def test_timeout_requeues_to_tail_and_unsubs(self):
        svc = _svc(zt_reason_inflight=1, zt_reason_timeout_s=8)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_zt_reason_new(["000001", "000002"])
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert len(_2203(sock)) == 1 and list(svc._zt_reason_inflight) == ["000001"]
        svc._zt_reason_inflight["000001"] -= 60          # 在订超时
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        # 超时股回队尾，队首补位同 tick 完成（未 ack 无 subId，无退订积压）
        assert svc._pending_zt_reason == ["000001"]
        assert list(svc._zt_reason_inflight) == ["000002"]
        assert svc.status()["zt_reason_face"]["timeouts"] == 1

    def test_repeated_timeouts_drop_until_resweep(self):
        svc = _svc(zt_reason_inflight=1, zt_reason_timeout_s=8)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_zt_reason_new(["000001"])
        for _ in range(3):
            svc._drain_zt_reason_subs(sock, lambda: next(seq))
            svc._zt_reason_inflight["000001"] -= 60
            svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert "000001" in svc._zt_reason_skip and svc._pending_zt_reason == []
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert len(_2203(sock)) == 3          # 不再重发
        assert svc.status()["zt_reason_face"]["timeouts"] == 3

    def test_done_persists_across_sessions(self):
        svc = _svc(zt_reason_inflight=4)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        today = datetime.now(TZ_SHANGHAI).strftime("%Y-%m-%d")
        svc._daban_lists[1] = {0: {"pid_type": 1, "index": 0, "date": today,
                                   "items": [{"stock_id": "000001"}, {"stock_id": "000002"}],
                                   "ts": 1.0}}
        svc._queue_zt_reason_new(["000001"])
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        _ack_entry(svc, "000001")
        _arrive(svc, "000001")
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        svc._drain_unsub(sock, lambda: next(seq))
        # 会话重建：在订/已订集合清空，池成员重新入队，已到流股不重订
        svc._reset_zt_reason_session()
        assert svc._zt_reason_subscribed == set()
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert len(_2203(sock)) == 2 and list(svc._zt_reason_inflight) == ["000002"]

    def test_inflight_requeued_on_session_reset(self):
        svc = _svc(zt_reason_inflight=2)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_zt_reason_new(["000001", "000002"])
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        svc._reset_zt_reason_session()     # 会话断在到流前：服务器订阅随会话失效
        assert sorted(svc._pending_zt_reason) == ["000001", "000002"]
        assert svc._zt_reason_inflight == {}

    def test_resweep_clears_done_and_requeues_pool(self):
        svc = _svc(zt_reason_inflight=4, zt_reason_resweep_s=1800)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        today = datetime.now(TZ_SHANGHAI).strftime("%Y-%m-%d")
        svc._daban_lists[1] = {0: {"pid_type": 1, "index": 0, "date": today,
                                   "items": [{"stock_id": "000001"}], "ts": 1.0}}
        svc._queue_zt_reason_new(["000001"])
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        _ack_entry(svc, "000001")
        _arrive(svc, "000001")
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        svc._drain_unsub(sock, lambda: next(seq))
        assert len(_2203(sock)) == 1
        svc._zt_reason_sweep_t0 -= 10 ** 6
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert len(_2203(sock)) == 2 and svc._zt_reason_done == {}
        assert svc.status()["zt_reason_face"]["resweeps"] == 1

    def test_unsub_backpressure_stalls_new_subs(self):
        svc = _svc(zt_reason_inflight=2)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._pending_unsub.append(4242)
        svc._queue_zt_reason_new(["000001", "000002"])
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert _2203(sock) == [] and len(svc._pending_zt_reason) == 2
        assert svc.status()["zt_reason_face"]["stalls"] == 1

    def test_unsub_budget_exhaustion_clears_queue_and_releases_backpressure(self):
        """402 会话帧预算耗尽：清队放行（本会话放弃退订，在订面随会话重建归零），
        zt_reason 不停供；丢弃量与事件留痕（fail-visible）。"""
        svc = _svc(zt_reason_inflight=2)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        q = svc.subscribe()
        svc._unsub_frames_sent = svc._UNSUB_MAX_FRAMES   # 预算已耗尽
        svc._pending_unsub.append(4242)
        svc._queue_zt_reason_new(["000001", "000002"])
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert _2203(sock) == []                          # 当 tick 仍背压（清队前）
        svc._drain_unsub(sock, lambda: next(seq))         # 预算耗尽 → 清队放行
        assert svc._pending_unsub == []
        st = svc.status()
        assert st["unsub_budget_exhausted_n"] == 1 and st["unsub_budget_dropped_n"] == 1
        ev = next(e for e in _drain_q(q) if e["type"] == "sub_unsub_budget_exhausted")
        assert ev["dropped"] == 1 and ev["sent"] == svc._UNSUB_MAX_FRAMES
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert len(_2203(sock)) == 2                      # 恢复发新订阅

    def test_unsub_disabled_caps_session_face(self):
        """退订关闭时在订无法释放：每会话最多发在订上限帧（面不扩张）。"""
        svc = _svc(zt_reason_inflight=2, unsub_enabled=False)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_zt_reason_new(["000001", "000002", "000003"])
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        _arrive(svc, "000001")
        _arrive(svc, "000002")
        svc._drain_zt_reason_subs(sock, lambda: next(seq))
        assert len(_2203(sock)) == 2

    def test_stale_pool_page_not_queued(self):
        svc = _svc()
        yesterday = (datetime.now(TZ_SHANGHAI) - timedelta(days=1)).strftime("%Y-%m-%d")
        svc._dispatch(proto.parse_incoming(_push(
            daban.CMD_DABAN_STOCK_LIST, b"daban/", _page(1, [("000001", "甲", "1亿")], yesterday))))
        assert svc._pending_zt_reason == []
        assert svc.status()["zt_reason_face"]["stale_page_skips"] == 1
        today = datetime.now(TZ_SHANGHAI).strftime("%Y-%m-%d")
        svc._dispatch(proto.parse_incoming(_push(
            daban.CMD_DABAN_STOCK_LIST, b"daban/", _page(1, [("000001", "甲", "1亿")], today))))
        assert svc._pending_zt_reason == ["000001"]

    def test_send_failure_requeues_unsent_and_fails_fast(self):
        class DeadSocket(FakeSocket):
            def sendall(self, data):
                if len(self.sent) >= 1:
                    raise OSError("[WinError 10054] 远程主机强迫关闭了一个正在连接的 socket")
                self.sent.append(data)

        svc = _svc(zt_reason_inflight=2)
        sock = DeadSocket()
        seq = iter(range(100, 400))
        svc._queue_zt_reason_new(["000001", "000002", "000003"])
        q = svc.subscribe()
        with pytest.raises(OSError):
            svc._drain_zt_reason_subs(sock, lambda: next(seq))
        ev = next(e for e in _drain_q(q) if e["type"] == "subscribe_send_dropped")
        assert ev["lane"] == "zt_reason" and ev["sent"] == 1 and ev["dropped"] == 1
        assert svc._pending_zt_reason == ["000002", "000003"]
        assert list(svc._zt_reason_inflight) == ["000001"]

    def test_disabled_switch_no_queue(self):
        svc = _svc(zt_reason_subs=False)
        assert svc._queue_zt_reason_new(["000001"]) == 0
        sock = FakeSocket()
        svc._drain_zt_reason_subs(sock, lambda: 1)
        assert sock.sent == []
