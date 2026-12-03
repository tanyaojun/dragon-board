# -*- coding: utf-8 -*-
"""运维观测持久化（2026-12-03）——全 mock。

- 会话事件 JSONL：session_death/trading_gate 追加落盘；启动回灌当日
  death_cause_counts（重启观测不归零，跨日不串档）。
- 门控运行时覆盖状态：set_trading_gate 落盘 → 新实例恢复（source=restored）；
  过期残留清除不应用；TTL 到期 _maybe_expire_gate 自动回落默认值；
  reset_trading_gate 清文件回落。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.services.kpl_collector_service import KplCollectorService  # noqa: E402


class Codec:
    def enc(self, b):
        return b

    def dec(self, b):
        return b


def _svc(**kw) -> KplCollectorService:
    base = dict(device_id="t", user_id="0", token="", stock_ids=["801044"],
                host="127.0.0.1", port=1)
    base.update(kw)
    return KplCollectorService(Codec(), **base)


class TestEventLog:
    def test_death_event_appended(self, tmp_path):
        log = tmp_path / "events.jsonl"
        svc = _svc(event_log_path=str(log))
        svc._persist_event({"type": "session_death", "session": 3,
                            "cause": "rst_10054", "session_s": 41.2,
                            "err_code": None})
        rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
        assert rows[0]["cause"] == "rst_10054" and "ts" in rows[0]

    def test_death_causes_rehydrated_same_day_only(self, tmp_path):
        log = tmp_path / "events.jsonl"
        svc = _svc(event_log_path=str(log))
        now = time.time()
        svc._persist_event({"type": "session_death", "cause": "rst_10054", "ts": now})
        svc._persist_event({"type": "session_death", "cause": "rst_10054", "ts": now})
        svc._persist_event({"type": "session_death", "cause": "eof_clean", "ts": now})
        # 跨日旧行（伪造 ts）不回灌
        svc._persist_event({"type": "session_death", "cause": "eof_clean", "ts": 1000.0})
        svc2 = _svc(event_log_path=str(log))
        assert svc2._death_cause_counts == {"rst_10054": 2, "eof_clean": 1}

    def test_trading_gate_change_logged(self, tmp_path):
        log = tmp_path / "events.jsonl"
        svc = _svc(event_log_path=str(log))
        svc.set_trading_gate(enforce=False)
        rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
        assert any(r.get("type") == "trading_gate" and r["gate"]["enforce"] is False
                   for r in rows)

    def test_disabled_path_no_file(self, tmp_path):
        svc = _svc(event_log_path=None)
        svc._persist_event({"type": "session_death", "cause": "x"})
        assert not (tmp_path / "events.jsonl").exists()


class TestGateStatePersistence:
    def test_runtime_change_persisted_and_restored(self, tmp_path):
        st = tmp_path / "gate.json"
        svc = _svc(gate_state_path=str(st), gate_override_ttl_s=7200)
        svc.set_trading_gate(enforce=False, windows=[["10:00", "12:00"]])
        assert st.exists()
        payload = json.loads(st.read_text(encoding="utf-8"))
        assert payload["enforce"] is False
        assert time.time() < payload["expires_ts"]
        svc2 = _svc(gate_state_path=str(st), gate_override_ttl_s=7200)
        assert svc2._enforce_trading_hours is False
        assert svc2._gate_source == "restored"
        assert svc2.trading_gate_status()["windows"] == [["10:00", "12:00"]]

    def test_expired_state_file_ignored_and_removed(self, tmp_path):
        st = tmp_path / "gate.json"
        st.write_text(json.dumps({"enforce": False,
                                  "windows": [["10:00", "12:00"]],
                                  "weekends_off": True,
                                  "set_ts": time.time() - 100,
                                  "expires_ts": time.time() - 10}), encoding="utf-8")
        svc = _svc(gate_state_path=str(st))
        assert svc._enforce_trading_hours is True
        assert svc._gate_source == "default"
        assert not st.exists()

    def test_corrupt_state_file_ignored(self, tmp_path):
        st = tmp_path / "gate.json"
        st.write_text("{not json", encoding="utf-8")
        svc = _svc(gate_state_path=str(st))
        assert svc._gate_source == "default"
        assert svc._enforce_trading_hours is True

    def test_ttl_expiry_auto_reverts(self, tmp_path):
        st = tmp_path / "gate.json"
        svc = _svc(gate_state_path=str(st), gate_override_ttl_s=50)
        svc.set_trading_gate(enforce=False)
        svc._gate_expires_ts = time.time() - 1   # 伪造到期
        svc._maybe_expire_gate()
        assert svc._enforce_trading_hours is True
        assert svc._gate_source == "default"
        assert not st.exists()

    def test_reset_clears_file_and_reverts(self, tmp_path):
        st = tmp_path / "gate.json"
        svc = _svc(gate_state_path=str(st))
        svc.set_trading_gate(enforce=False, weekends_off=False)
        svc.reset_trading_gate()
        assert svc._enforce_trading_hours is True
        assert svc._trading_weekends_off is True
        assert svc._gate_source == "default"
        assert not st.exists()

    def test_no_path_no_file_io(self):
        svc = _svc(gate_state_path=None)
        svc.set_trading_gate(enforce=False)
        assert svc._gate_source == "runtime"   # 行为生效，仅不落盘
