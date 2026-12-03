# -*- coding: utf-8 -*-
"""2013 题材库热度单股按需取数（2026-12-03 用户裁决走 B：App 详情屏生命周期
同款，与 2203 同构）——全 mock。

订阅面合同：同一时刻至多 N 只股在订；快照到流或超时即 402 退订，队首补位；
已到流股当日不重订（跨会话），定时重扫刷新（捕捉热度演进）；涨停池页日期
非当日不入队；退订背压/预算耗尽/开关关语义与 2203 逐项一致。
"""
from __future__ import annotations

import queue
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.services import kpl_socket_protocol as proto  # noqa: E402
from backend.services.kpl_collector_service import KplCollectorService  # noqa: E402
from backend.snapshot_collector.trading_calendar import TZ_SHANGHAI  # noqa: E402

NUL2 = b"\x00\x00"


def _wrap(pkg: int, body: bytes) -> bytes:
    return bytes([pkg]) + len(body).to_bytes(4, "big") + body


def _push(cmd: int, ext: bytes, payload: bytes) -> bytes:
    body = len(ext).to_bytes(2, "big") + ext + cmd.to_bytes(2, "big") + b"\x01" + NUL2 + payload
    return _wrap(proto.PKG_PUSH, body)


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
                host="127.0.0.1", port=1, zt_reason_subs=False, theme_subs=True,
                unsub_enabled=True, sub_unique_id=True)
    base.update(kw)
    return KplCollectorService(FakeCodec(), **base)


def _themes_payload(sid: str) -> bytes:
    item = proto.pb_bytes(1, b"118") + proto.pb_bytes(2, "AI PC".encode()) \
        + proto.pb_bytes(3, __import__("struct").pack("<f", 96.5))
    return proto.pb_bytes(1, sid.encode()) + proto.pb_bytes(2, item)


def _sent_cmd(fr: bytes) -> int:
    return int.from_bytes(fr[7:9], "big")


def _2013(sock: FakeSocket) -> list:
    return [fr for fr in sock.sent if _sent_cmd(fr) == proto.CMD_STOCK_RELATED_THEME]


def _402(sock: FakeSocket) -> list:
    return [fr for fr in sock.sent if _sent_cmd(fr) == proto.CMD_UNSUB]


def _ack_entry(svc: KplCollectorService, sid: str) -> int:
    e = next(e for e in svc._sub_registry.entries()
             if e.lane == "theme" and e.key == sid)
    svc._sub_registry.on_ack(e.seq, sub_id=e.sub_id_hint, topic=b"tp-" + sid.encode(),
                             now=time.time())
    return e.sub_id


def _arrive(svc: KplCollectorService, sid: str) -> None:
    svc._dispatch(proto.parse_incoming(_push(proto.CMD_STOCK_RELATED_THEME,
                                             b"test/", _themes_payload(sid))))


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


class TestThemeOnDemand:
    def test_inflight_cap(self):
        svc = _svc(theme_inflight=2)
        sock = FakeSocket()
        svc._queue_theme_new([f"6000{i:02d}" for i in range(20)])
        svc._drain_theme_subs(sock, _seq())
        assert len(_2013(sock)) == 2
        assert len(svc._pending_theme) == 18

    def test_no_pool_level_burst_without_arrivals(self):
        svc = _svc(theme_inflight=2, theme_timeout_s=3600)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_theme_new([f"6000{i:02d}" for i in range(100)])
        for _ in range(50):
            svc._drain_theme_subs(sock, lambda: next(seq))
        assert len(_2013(sock)) == 2   # 无到流则面不扩张（对比旧池级整队爆发）

    def test_snapshot_arrival_unsubs_and_frees_slot(self):
        svc = _svc(theme_inflight=2)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_theme_new(["000001", "000002", "000003"])
        svc._drain_theme_subs(sock, lambda: next(seq))
        sub_id = _ack_entry(svc, "000001")
        _arrive(svc, "000001")
        assert "000001" in svc._theme_done and "000001" not in svc._theme_inflight
        svc._drain_theme_subs(sock, lambda: next(seq))
        assert svc._pending_unsub == [sub_id]
        svc._drain_unsub(sock, lambda: next(seq))
        assert len(_402(sock)) == 1 and _402(sock)[0][0] == proto.PKG_UNSUB
        svc._drain_theme_subs(sock, lambda: next(seq))
        assert sorted(svc._theme_inflight) == ["000002", "000003"]
        face = svc.status()["theme_face"]
        assert face["inflight"] == 2 and face["done_n"] == 1

    def test_timeout_requeues(self):
        svc = _svc(theme_inflight=1, theme_timeout_s=8)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_theme_new(["000001", "000002"])
        svc._drain_theme_subs(sock, lambda: next(seq))
        svc._theme_inflight["000001"] -= 60
        svc._drain_theme_subs(sock, lambda: next(seq))
        assert svc._pending_theme == ["000001"]
        assert list(svc._theme_inflight) == ["000002"]
        assert svc.status()["theme_face"]["timeouts"] == 1

    def test_repeated_timeouts_drop_until_resweep(self):
        svc = _svc(theme_inflight=1, theme_timeout_s=8)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_theme_new(["000001"])
        for _ in range(3):
            svc._drain_theme_subs(sock, lambda: next(seq))
            svc._theme_inflight["000001"] -= 60
            svc._drain_theme_subs(sock, lambda: next(seq))
        assert "000001" in svc._theme_skip
        svc._drain_theme_subs(sock, lambda: next(seq))
        assert len(_2013(sock)) == 3          # 不再重发

    def test_done_persists_across_sessions(self):
        svc = _svc(theme_inflight=4)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        today = datetime.now(TZ_SHANGHAI).strftime("%Y-%m-%d")
        svc._daban_lists[1] = {0: {"pid_type": 1, "index": 0, "date": today,
                                   "items": [{"stock_id": "000001"}, {"stock_id": "000002"}],
                                   "ts": 1.0}}
        svc._queue_theme_new(["000001"])
        svc._drain_theme_subs(sock, lambda: next(seq))
        _ack_entry(svc, "000001")
        _arrive(svc, "000001")
        svc._drain_theme_subs(sock, lambda: next(seq))
        svc._drain_unsub(sock, lambda: next(seq))
        svc._reset_theme_session()
        assert svc._theme_subscribed == set()
        svc._drain_theme_subs(sock, lambda: next(seq))
        assert len(_2013(sock)) == 2 and list(svc._theme_inflight) == ["000002"]

    def test_inflight_requeued_on_session_reset(self):
        svc = _svc(theme_inflight=1)
        svc._queue_theme_new(["000001", "000002"])
        sock = FakeSocket()
        svc._drain_theme_subs(sock, _seq())
        assert list(svc._theme_inflight) == ["000001"]
        svc._reset_theme_session()
        assert svc._pending_theme[0] == "000001"   # 在订回队首

    def test_resweep_clears_done_and_requeues_pool(self):
        svc = _svc(theme_inflight=4, theme_resweep_s=10)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        today = datetime.now(TZ_SHANGHAI).strftime("%Y-%m-%d")
        svc._daban_lists[1] = {0: {"pid_type": 1, "index": 0, "date": today,
                                   "items": [{"stock_id": "000001"}], "ts": 1.0}}
        svc._queue_theme_new(["000001"])
        svc._drain_theme_subs(sock, lambda: next(seq))
        _arrive(svc, "000001")
        svc._theme_sweep_t0 -= 20   # 重扫到期
        svc._drain_theme_subs(sock, lambda: next(seq))
        assert svc._theme_done == {} and "000001" in svc._theme_inflight
        assert svc.status()["theme_face"]["resweeps"] == 1

    def test_unsub_backpressure_stalls_new_subs(self):
        svc = _svc(theme_inflight=1)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_theme_new(["000001", "000002"])
        svc._drain_theme_subs(sock, lambda: next(seq))
        _ack_entry(svc, "000001")
        _arrive(svc, "000001")
        svc._drain_theme_subs(sock, lambda: next(seq))
        assert svc._pending_unsub, "退订队积压中"
        svc._drain_theme_subs(sock, lambda: next(seq))
        assert svc.status()["theme_face"]["stalls"] >= 1, "背压期不发新订阅"

    def test_unsub_disabled_caps_session_face(self):
        svc = _svc(theme_inflight=2, unsub_enabled=False)
        sock = FakeSocket()
        seq = iter(range(100, 400))
        svc._queue_theme_new(["000001", "000002", "000003"])
        svc._drain_theme_subs(sock, lambda: next(seq))
        _arrive(svc, "000001")
        svc._drain_theme_subs(sock, lambda: next(seq))
        _arrive(svc, "000002")
        svc._drain_theme_subs(sock, lambda: next(seq))
        assert len(_2013(sock)) == 2, "退订关→在订无法释放，每会话最多发在订上限帧"

    def test_stale_pool_page_not_queued(self):
        svc = _svc()
        yday_page = _page(1, [("000001", "股A", "1")], date="2000-01-01")
        from backend.services import kpl_daban_protocol as daban
        svc._dispatch(proto.parse_incoming(_push(daban.CMD_DABAN_STOCK_LIST,
                                                 b"daban/", yday_page)))
        assert svc._pending_theme == []
        assert svc.status()["theme_face"]["stale_page_skips"] == 1

    def test_send_failure_requeues_unsent_and_fails_fast(self):
        class FailSock(FakeSocket):
            def sendall(self, data):
                self.sent.append(data)
                raise OSError(10054, "rst")

        svc = _svc(theme_inflight=4)
        sock = FailSock()
        seq = iter(range(100, 400))
        svc._queue_theme_new(["000001", "000002"])
        with pytest.raises(OSError):
            svc._drain_theme_subs(sock, lambda: next(seq))
        assert svc._pending_theme == ["000001", "000002"], "未发股回队首"
        assert svc.status()["theme_face"]["sent"] == 0

    def test_disabled_switch_no_queue(self):
        svc = _svc(theme_subs=False)
        assert svc._queue_theme_new(["000001"]) == 0
        assert svc._pending_theme == []


def _seq():
    return iter(range(100, 100000)).__next__
