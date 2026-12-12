# -*- coding: utf-8 -*-
"""竞价龙头挂链 stdout 解析 + 门控测试（零 jev / 零网络）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import schedule as S
from backend.operations.auction_leader_label import RESULT_MARKER


def test_parse_auction_marker_with_noise():
    stdout = ("降级披露行 {'driftBoards': ['x']}\n"
              + RESULT_MARKER + '{"ok": true, "leaders": 7, "okCount": 9, "tokensUsed": 1234}\n')
    result, err = S._parse_theme_leader_stdout(stdout, marker=RESULT_MARKER)
    assert err is None or result is not None
    assert result["okCount"] == 9 and result["tokensUsed"] == 1234


def test_parse_missing_marker_fails_visible():
    result, err = S._parse_theme_leader_stdout("no json here\n", marker=RESULT_MARKER)
    assert result is None and err


def test_enabled_gate_default_on(monkeypatch):
    monkeypatch.delenv("AUCTION_LEADER_LABEL_ENABLED", raising=False)
    assert S.auction_leader_label_enabled() is True
    monkeypatch.setenv("AUCTION_LEADER_LABEL_ENABLED", "0")
    assert S.auction_leader_label_enabled() is False


def test_run_once_disabled_skips(monkeypatch):
    monkeypatch.setenv("AUCTION_LEADER_LABEL_ENABLED", "0")
    res = S.run_auction_leader_label_once("2026-11-13")
    assert res["ok"] and res["skipped"] and res["reason"] == "disabled"


def test_run_once_dry_run_skips():
    res = S.run_auction_leader_label_once("2026-11-13", dry_run=True)
    assert res["ok"] and res["reason"] == "dry_run"

def test_parse_skip_marker_ok_true():
    """review major-4：缺席日 main 统一打标记 → 调度解析 ok=True 不误重试。"""
    stdout = RESULT_MARKER + '{"ok": true, "leaders": 0, "skippedReason": "auction_push_missing"}\n'
    result, err = S._parse_theme_leader_stdout(stdout, marker=RESULT_MARKER)
    assert result["ok"] is True and result["skippedReason"] == "auction_push_missing"


def test_parse_fetch_failed_ok_false():
    stdout = RESULT_MARKER + '{"ok": false, "errorCode": "auction_push_fetch_failed"}\n'
    result, err = S._parse_theme_leader_stdout(stdout, marker=RESULT_MARKER)
    assert result["ok"] is False


# ── 子进程失败证据双落点（2026-11-24 复盘：run1 stderr 只进 run_state 被覆写）──

class _FakeProc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_run_once_zero_leader_labeled_not_ok(monkeypatch):
    """零个股落档 ≠ 成功终态（2026-11-30 裁决落定 a425e16f 遗留项）：零开火/
    选股缺席日 wrapper ok=False，交 90s×3 窗内重试自愈（lastResult 原样透传）。"""
    import subprocess as sp

    stdout = (RESULT_MARKER
              + '{"ok": true, "leaders": 16, "okCount": 0, "leaderOkCount": 0, '
                '"leaderDispatched": 0, "tokensUsed": 0}\n')

    def fake_run(*a, **kw):
        return _FakeProc(returncode=0, stdout=stdout)

    monkeypatch.setattr(sp, "run", fake_run)
    monkeypatch.setattr(S, "is_trading_day_cached", lambda d: (True, "test"))
    out = S.run_auction_leader_label_once("2026-11-24")
    assert out["ok"] is False and out["leaderOkCount"] == 0


def test_run_once_leader_labeled_ok(monkeypatch):
    import subprocess as sp

    stdout = (RESULT_MARKER
              + '{"ok": true, "leaders": 2, "okCount": 2, "leaderOkCount": 2, '
                '"leaderDispatched": 2, "tokensUsed": 8957}\n')

    def fake_run(*a, **kw):
        return _FakeProc(returncode=0, stdout=stdout)

    monkeypatch.setattr(sp, "run", fake_run)
    monkeypatch.setattr(S, "is_trading_day_cached", lambda d: (True, "test"))
    out = S.run_auction_leader_label_once("2026-11-24")
    assert out["ok"] is True


def test_run_once_subprocess_failure_logs_stderr(monkeypatch, caplog):
    """子进程崩溃：ok=False + stderr 尾部进 error.message，且 logger.error
    留痕（launcher 日志可见，事后归因不查库）。"""
    import subprocess as sp

    def fake_run(*a, **kw):
        return _FakeProc(returncode=1, stderr="Traceback ...\nKeyError: 'board'\n")

    monkeypatch.setattr(sp, "run", fake_run)
    monkeypatch.setattr(S, "is_trading_day_cached", lambda d: (True, "test"))
    with caplog.at_level("ERROR", logger="backend.operations.schedule"):
        out = S.run_auction_leader_label_once("2026-11-24")
    assert out["ok"] is False
    assert out["error"]["code"] == "auction_leader_failed"
    assert "KeyError" in out["error"]["message"]
    assert any("auction leader label 子进程退出码 1" in r.message for r in caplog.records)


def test_run_once_subprocess_timeout_logs(monkeypatch, caplog):
    import subprocess as sp

    def fake_run(*a, **kw):
        raise sp.TimeoutExpired(cmd="x", timeout=900)

    monkeypatch.setattr(sp, "run", fake_run)
    monkeypatch.setattr(S, "is_trading_day_cached", lambda d: (True, "test"))
    with caplog.at_level("ERROR", logger="backend.operations.schedule"):
        out = S.run_auction_leader_label_once("2026-11-24")
    assert out["ok"] is False and out["error"]["code"] == "auction_leader_timeout"
    assert any("子进程超时" in r.message for r in caplog.records)


def test_run_once_parse_failure_logs(monkeypatch, caplog):
    import subprocess as sp

    monkeypatch.setattr(sp, "run", lambda *a, **kw: _FakeProc(stdout="no marker\n"))
    monkeypatch.setattr(S, "is_trading_day_cached", lambda d: (True, "test"))
    with caplog.at_level("ERROR", logger="backend.operations.schedule"):
        out = S.run_auction_leader_label_once("2026-11-24")
    assert out["ok"] is False and out["error"]["code"] == "auction_leader_parse_failed"
    assert any("无结果标记" in r.message for r in caplog.records)


def test_theme_run_once_subprocess_failure_logs(monkeypatch, caplog):
    """theme 链同构（_label_state_mark_result 共用，失败证据语义一致）。"""
    import subprocess as sp

    monkeypatch.setattr(sp, "run", lambda *a, **kw: _FakeProc(returncode=2, stderr="boom"))
    monkeypatch.setattr(S, "is_trading_day_cached", lambda d: (True, "test"))
    with caplog.at_level("ERROR", logger="backend.operations.schedule"):
        out = S.run_theme_leader_label_once("2026-11-24")
    assert out["ok"] is False and out["error"]["code"] == "theme_leader_failed"
    assert any("theme leader label 子进程退出码 2" in r.message for r in caplog.records)


def test_run_once_success_surfaces_stderr_traceback(monkeypatch, caplog):
    """run exit 0 但 stderr 含堆栈（单 doc 隔离吞掉的异常）→ logger.error 上浮
    launcher 日志（2026-11-25 复盘：原被丢弃致晨间全灭真凶不可考）。"""
    import subprocess as sp

    stdout = RESULT_MARKER + '{"ok": true, "leaders": 9, "okCount": 9, "leaderOkCount": 9}\n'
    monkeypatch.setattr(sp, "run", lambda *a, **kw: _FakeProc(
        returncode=0, stdout=stdout, stderr="Traceback (most recent call last):\nAttributeError: x\n"))
    monkeypatch.setattr(S, "is_trading_day_cached", lambda d: (True, "test"))
    with caplog.at_level("ERROR", logger="backend.operations.schedule"):
        out = S.run_auction_leader_label_once("2026-11-25")
    assert out["ok"] is True
    assert any("stderr 含异常堆栈" in r.message for r in caplog.records)


def test_run_once_success_surfaces_stderr_tail_and_roster_meta(monkeypatch):
    """2026-12-11 复盘：exit 0 且 stderr 无堆栈时 warning 原样被吞 → stderr 尾部
    与 rosterMeta 随结果透传 run_state（audit 面可见）。"""
    import subprocess as sp

    stdout = (RESULT_MARKER
              + '{"ok": true, "leaders": 2, "okCount": 2, "leaderOkCount": 2, '
                '"leaderDispatched": 2, "tokensUsed": 1, '
                '"rosterMeta": {"reason": "fetch_failed: upstream_unreachable: '
                'URLError: timed out", "pushState": "fetch_failed"}}\n')
    stderr = "2026-12-11 09:25:47 WARNING backend.services.kpl_live_archive: " \
             "morning live fetch failed date=2026-12-11: upstream_unreachable\n"

    def fake_run(*a, **kw):
        return _FakeProc(returncode=0, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(sp, "run", fake_run)
    monkeypatch.setattr(S, "is_trading_day_cached", lambda d: (True, "test"))
    out = S.run_auction_leader_label_once("2026-12-11")
    assert out["ok"] is True
    assert "morning live fetch failed" in (out.get("stderrTail") or "")
    assert out["rosterMeta"]["pushState"] == "fetch_failed"


def test_run_once_success_empty_stderr_tail_none(monkeypatch):
    import subprocess as sp

    stdout = (RESULT_MARKER
              + '{"ok": true, "leaders": 2, "okCount": 2, "leaderOkCount": 2, '
                '"leaderDispatched": 2, "tokensUsed": 1}\n')

    def fake_run(*a, **kw):
        return _FakeProc(returncode=0, stdout=stdout, stderr="")

    monkeypatch.setattr(sp, "run", fake_run)
    monkeypatch.setattr(S, "is_trading_day_cached", lambda d: (True, "test"))
    out = S.run_auction_leader_label_once("2026-12-11")
    assert out["ok"] is True and out["stderrTail"] is None
