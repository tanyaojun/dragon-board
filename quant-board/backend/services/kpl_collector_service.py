# -*- coding: utf-8 -*-
"""KPL socket 采集服务：后台线程维持 signsvc + TLS 会话链，解码行情事件并广播。

职责边界（2026-10-27 设计）：
- 本模块是唯一允许发起真实 KPL TLS 连接的运行时组件；pytest 不得触发（用 mock codec）。
- 加密/解密/签名全部走注入的 codec（默认 SignSvcAdbCodec → 模拟器内 signsvc 常驻进程）。
- fail-visible：连接失败 / 解码失败 / 服务器错误一律变成结构化事件广播，绝不静默丢弃；
  同时记录 last_error 供 /api/kpl/status 查询。
- 会话模型：服务器 TTL ≈ 60-90s（与心跳频率无关），连接断开后 2s 重连（app 的
  ReconnectManager 同款策略），数据流跨会话连续写入同一事件流。
- WebSocket 层（serve_kpl_socket.py）只做转发：从 subscribe() 的队列读取事件推送浏览器。

线程模型：
- 主线程（FastAPI/uvicorn）只消费事件队列，绝不阻塞在 socket 读写。
- 采集线程 _run_loop 持有 TLS socket；stop() 置位停止标志并关闭 socket。
"""
from __future__ import annotations

import json
import math
import os
import queue
import random
import re
from pathlib import Path

# 2501 池行连板串的当日状态（首板 / N连板 / N天M板）；「昨日首板」等非当日
_ZT_STATE_TODAY = re.compile(r"首板|\d+连板|\d+天\d+板")
import socket
import ssl
import struct
import subprocess
import threading
import time
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

import datetime

from backend.services import kpl_daban_protocol as daban
from backend.services import kpl_lhb_protocol as lhb
from backend.services import kpl_socket_protocol as proto
from backend.services.kpl_sub_registry import SubEntry, SubRegistry
from backend.snapshot_collector.trading_calendar import TZ_SHANGHAI

# 与 .tmp_review/kpl_collector.py 一致的连接参数（实测有效组合）
DEFAULT_HOST = "124.71.0.49"
DEFAULT_PORT = 8080
TLS_SNI = "socket.kaipan.com"


def _parse_hhmm(s: Any) -> int:
    """'HH:MM' → 当日分钟数；非法格式/越界 ValueError（配置校验 fail-fast）。"""
    if not isinstance(s, str):
        raise ValueError(f"时间须为 'HH:MM' 字符串，got {s!r}")
    parts = s.strip().split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise ValueError(f"非法时间格式 {s!r}（应 HH:MM）")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"时间越界 {s!r}")
    return h * 60 + m


class SignSvcError(RuntimeError):
    """signsvc 调用失败（含设备离线 / READY 超时 / RES null）。"""


class SessionRebuildRequested(OSError):
    """§3.15 (i) 护栏重建：push union 超阈 → 主动断连复用既有重连路径
    （App 等价 session churn；第 0 步探针实锤 union 连接级、重建清除）。
    OSError 子类，但 _run_loop 独立分支捕获（先于通用 OSError，2026-11-24
    漂移修复）：发 session_rebuild 事件供页面 info 级披露，不走 _err
    （不计 errors、不污染 last_error）；死因 'rebuild'（非 server-reject
    无 +3s；计划内轮转不爬退避梯）。"""


class AntiCheatError(RuntimeError):
    """261 反作弊轮无法作答（EXEC 缺失/VM 失败/应答加密不可用）——必须断连重连。

    App 行为同款（GameClient$onChallenge$2 / qn0.g）：execEncryptedHex 返回
    Long.MIN_VALUE → 直接关 socket，不发假答案（发 0 会被服务器判作弊）。
    """


class SignSvcAdbCodec:
    """通过 adb 驱动模拟器内 signsvc 常驻进程，提供 ENC/DEC/WBE。

    WBE(challenge, deviceId, connType, curTime) → signature bytes（hex 字符串）
    ENC(plain) → GCM 密文；DEC(cipher) → 明文。失败抛 SignSvcError（fail-visible）。
    """

    def __init__(self, adb_path: str, device: str, shell_cmd: str, ready_timeout: float = 30.0):
        self._adb = adb_path
        self._device = device
        self._shell_cmd = shell_cmd
        self._ready_timeout = ready_timeout
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        # 守护读线程 + 队列：readline 在 Windows 管道上无法被超时中断，
        # 必须由后台线程读行入队，消费侧才能带 deadline 取行（防 adb 卡死永久阻塞采集线程）
        self._lines: "queue.Queue[str]" = queue.Queue()
        self._reader: Optional[threading.Thread] = None

    def _reader_loop(self, proc: subprocess.Popen) -> None:
        """守护线程：读 signsvc stdout 入队；管道 EOF 时压入哨兵并退出。"""
        assert proc.stdout is not None
        for raw in iter(proc.stdout.readline, b""):
            self._lines.put(raw.decode(errors="replace"))
        self._lines.put("__EOF__")

    def _ensure_ready(self) -> subprocess.Popen:
        with self._lock:
            if self._proc is not None:
                return self._proc
            proc = subprocess.Popen(
                [self._adb, "-s", self._device, "shell", self._shell_cmd],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            self._lines = queue.Queue()  # 重建即重置（旧队列可能残留 EOF 哨兵）
            self._reader = threading.Thread(target=self._reader_loop, args=(proc,), daemon=True)
            self._reader.start()
            deadline = time.time() + self._ready_timeout
            while time.time() < deadline:
                try:
                    line = self._lines.get(timeout=1.0).strip()
                except queue.Empty:
                    if proc.poll() is not None:
                        raise SignSvcError("signsvc exited before READY")
                    continue
                if line == "READY":
                    self._proc = proc
                    return proc
                if line == "__EOF__":
                    raise SignSvcError("signsvc exited before READY")
            raise SignSvcError("signsvc READY timeout")

    def _cmd(self, q: str) -> str:
        for attempt in range(2):
            try:
                proc = self._ensure_ready()
                assert proc.stdin is not None
                proc.stdin.write((q + "\n").encode())
                proc.stdin.flush()
                deadline = time.time() + 15.0
                while time.time() < deadline:
                    try:
                        line = self._lines.get(timeout=1.0).strip()
                    except queue.Empty:
                        if proc.poll() is not None:
                            raise OSError("signsvc EOF (process exited)")
                        continue  # 本秒无输出，等下一轮（deadline 兑现）
                    if line == "__EOF__":
                        raise OSError("signsvc EOF (pipe closed)")
                    if line.startswith(("RESH", "RES ", "ERR")):
                        return line
                    # MARK 等杂音跳过
            except Exception:
                if attempt == 1:
                    raise SignSvcError(f"signsvc pipe broken: {q[:12]}…")
                # 重建进程后重试一次
                with self._lock:
                    try:
                        if self._proc is not None:
                            self._proc.kill()
                    except Exception:
                        pass
                    self._proc = None
        raise SignSvcError("unreachable")

    def enc(self, plain: bytes) -> Optional[bytes]:
        line = self._cmd("ENC|" + plain.hex())
        if line.startswith("RESH "):
            _, _, hx = line.split(" ", 2)
            return bytes.fromhex(hx.strip())
        return None

    def dec(self, cipher_hex: str) -> Optional[bytes]:
        line = self._cmd("DEC|" + cipher_hex)
        if line.startswith("RESH "):
            _, _, hx = line.split(" ", 2)
            return bytes.fromhex(hx.strip())
        return None

    def wbe(self, challenge: str, device_id: str, conn_type: str, cur_time: str) -> Optional[str]:
        line = self._cmd(f"WBE|{challenge}|{device_id}|{conn_type}|{cur_time}")
        if line.startswith("RESH "):
            _, _, hx = line.split(" ", 2)
            return hx.strip()
        return None

    def exec(self, challenge: str, d: int) -> Optional[int]:
        """EXEC|<挑战串>|<d> → RES <int>（261 反作弊轮答案，白盒 execEncryptedHex）。

        signsvc 的 RES 行直接是 int；`RES <Long.MIN_VALUE>` 由调用方按失败处理（App 同款）。
        """
        line = self._cmd(f"EXEC|{challenge}|{int(d)}")
        if line.startswith("RES "):
            try:
                return int(line[4:].strip())
            except ValueError:
                return None
        return None

    def close(self) -> None:
        with self._lock:
            if self._proc is not None:
                try:
                    self._proc.kill()
                except Exception:
                    pass
                self._proc = None


class KplEvent(dict):
    """结构化事件：type ∈ auth/sub/push/error/status；全部可 JSON 序列化。"""


# 3004/3101 RealtimeLHB 事件名（ServiceHqList 族，Resp 与 daban 同构但族属不同）
LHB_EVENT_NAMES: Dict[int, str] = {
    lhb.CMD_REALTIME_LHB_SUB: "realtime_lhb",
    lhb.CMD_REALTIME_LHB_RANGE: "realtime_lhb",
}


# 个股详情四通道（2026-11-11 ④，mock 全绿；实弹开火另走预登记）事件名与落库 lane 映射
DETAIL_EVENT_NAMES: Dict[int, str] = {
    proto.CMD_STOCK_RELATED_PLATE: "stock_related_plate",
    proto.CMD_STOCK_ZT_BIG_ORDER: "stock_zt_big_order",
    proto.CMD_ABNORMAL_PRICE: "abnormal_price",
    proto.CMD_BF_REASON: "bf_reason",
}

DETAIL_LANE_BY_CMD: Dict[int, str] = {
    proto.CMD_STOCK_RELATED_PLATE: "rplate",
    proto.CMD_STOCK_ZT_BIG_ORDER: "bdo",
    proto.CMD_ABNORMAL_PRICE: "abn",
    proto.CMD_BF_REASON: "bf",
}

# 解析器映射（kpl_socket_protocol 详情四通道，字段合同见各 parse docstring）
DETAIL_PARSERS: Dict[int, Any] = {
    proto.CMD_STOCK_RELATED_PLATE: proto.parse_stock_related_plate_resp,
    proto.CMD_STOCK_ZT_BIG_ORDER: proto.parse_stock_zt_big_order_resp,
    proto.CMD_ABNORMAL_PRICE: proto.parse_abnormal_price_resp,
    proto.CMD_BF_REASON: proto.parse_bf_reason_resp,
}

DABAN_EVENT_NAMES: Dict[int, str] = {
    daban.CMD_ZD_STAT: "zd_stat",
    daban.CMD_MARKET_OVERVIEW: "market_overview",
    daban.CMD_PLATE_STRENGTH: "plate_strength",
    daban.CMD_WEIGHT_PERF_V2: "weight_perf",
    daban.CMD_ZT_SITUATION_V2: "zt_situation",
    daban.CMD_ZT_STOCK_LIST: "zt_stocks",
    daban.CMD_ZT_STOCK_LIST_PB: "dt_stocks",
    daban.CMD_WIND_VANE: "wind_vane",
    daban.CMD_DABAN_STOCK_LIST: "daban_stocks",
    daban.CMD_DABAN_HEAD: "daban_head",
    daban.CMD_FORECAST_LHB: "lhb_forecast",
}


# 2103 同 tick 各页响应的代一致性窗（秒）：页 ts 差超窗视为旧代，不参与合并。
# 取 tick 间隔（3.0s）略小值——同代页在窗内拼接，旧代页待本代重推自然补齐。
_DABAN_BURST_WINDOW_S = 2.8


class KplCollectorService:
    """采集 + 广播服务。start() 后事件进入广播队列，WebSocket 消费者各持游标。"""

    def __init__(
        self,
        codec: Any,
        *,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        device_id: str = "",
        user_id: str = "0",
        token: str = "",
        version_name: str = "6.3.20.2",
        channel_id: int = 129,
        conn_type: int = 99,
        api_version: str = "w48",
        stock_ids: Optional[List[str]] = None,
        history: int = 200,
        daban_subs: bool = True,
        daban_market_type: int = 1,
        daban_list_pids: Optional[Tuple[int, ...]] = (8, 0, 6, 1, 2, 3),
        daban_list_page_size: int = 30,
        # P1 收敛（2026-11-17 用户裁决「按股票代码落库」）：非竞价池 1 页/池——归档层
        # 本就按 stock_id 并集落库（全日成员覆盖），涨停时间倒序下进池瞬间必在页首，
        # 1 页即可捕获全部进池成员；同刻池深度快照无消费者。
        # **例外 pid=8 竞价池保持 _daban_list_pages 页（默认 7）**：竞价池非「进池即
        # 页首」成员表（按委买类排序，小委买股恒沉尾部），且竞价链 universe
        # （派生源/序列 n≈78-114）直接依赖其页深——1 页会把 universe 砍到 ≤30
        # （§7.12 宇宙漂移恶化）。11-18 实测后若竞页面深可降（委买额排序头部
        # 覆盖足够）再收敛。回滚 KPL_DABAN_LIST_PAGES。
        # 2026-11-24 用户裁决（推翻非竞价池 1 页预算）：其余页签页深按缓存 maxSize
        # 动态扩展（ceil(maxSize/30)，cap 封顶）—— maxSize>30 的池在 1 页预算下
        # 永远页缺口，burst 不完整 → current_ids 无从观察，池页展示退化为全日并集。
        daban_list_pages: int = 7,
        daban_pool_pages_cap: int = 7,
        daban_lhb: bool = False,
        lhb_realtime: bool = False,
        lhb_realtime_count: int = 120,
        zt_reason_subs: bool = True,
        zt_reason_inflight: int = 2,
        zt_reason_timeout_s: float = 8.0,
        zt_reason_resweep_s: float = 1800.0,
        theme_subs: bool = True,
        # 2013 单股按需取数（2026-12-03 用户裁决走 B：App 详情屏生命周期同款，
        # 与 2203 同构）：theme_inflight=同一时刻在订股数上限；theme_timeout_s=
        # 在订未到流退订回队秒数；theme_resweep_s=已到流集合重扫周期（0=不重扫）。
        theme_inflight: int = 2,
        theme_timeout_s: float = 8.0,
        theme_resweep_s: float = 1800.0,
        stock_detail_subs: bool = False,
        corpus_db_factory: Optional[Any] = None,
        # 运维观测持久化（2026-12-03，fail-visible 落盘；None=关闭，测试默认关）：
        # event_log_path=会话生命周期事件 JSONL 追加文件（session_death/
        # session_rebuild/trading_gate，启动回灌当日 death_cause_counts）；
        # gate_state_path=门控运行时覆盖状态文件（重启恢复+TTL 到期自动回落）。
        event_log_path: Optional[str] = None,
        gate_state_path: Optional[str] = None,
        gate_override_ttl_s: float = 7200.0,
        # 2026-11-10 假说判别实验：读循环开始后前 N 秒纯读不发（保活/drain 全部延后），
        # 看杀连时刻落在宽限期内（=setup 打标定时处决）还是宽限期结束时（=循环期发送
        # 触发）。生产经 serve_kpl_socket env KPL_LOOP_SEND_GRACE 传 5；测试传 0。
        # 2026-11-10 探针 E1-E4 曾定性「0x40 帧只许 setup 窗口内发送，窗外→1002」——
        # 2026-11-18 源码定案证伪：E1-E4 队列尾同样带 3101 错通道帧，1002 真凶是它
        # 而非时间窗（README §3.7）。inline 保留纯因 App qn0.z() 零节流同款且实弹稳定。
        # True = 全部订阅内联回 setup（含 2203/2013 全量），读循环期不再发任何 0x40 帧
        # （会话内新入池成员等下一会话 6g 重建；注意：App 实际允许会话中屏 onResume
        # 随时发订阅，未来重启用 zt/theme/detail 循环期发送需重评估此门禁）。
        setup_inline_subs: bool = False,
        # 交易时段门控（2026-11-11 防患设备风控累积）：非交易时段不建连，_run_loop
        # 进入 idle_offhours 每分钟复查，下一时段自动恢复。夜间 7×24 TTL 重连的
        # 纯空转连接是风控打标的累积来源，砍掉后日常连接数降一个数量级。
        enforce_trading_hours: bool = True,
        # 订阅注册表化 + 211 批量增强（2026-11-17 P0-P3，方案唯一来源
        # docs/kpl-socket/sub-registry-refactor-plan.md）：
        # sub_registry_enabled：220 选择性重发开关（False=全量重发旧行为；
        #   注册表观测始终在，单一事实源不双轨）
        # sub_batch_mode：direct=单帧（现状逐字节）| 211=SubReqs 批量信封
        #   （探针 U1-U8 钉死前默认 direct；会话级熔断自动回退）
        # sub_batch_codec：item.data 编码 0=明文 pb / 1=GCM（U2 待探针）
        # unsub_enabled：402/pkg 0x50 退订（探针 P3 钉死前默认关）
        sub_registry_enabled: bool = True,
        sub_batch_mode: str = "direct",
        sub_batch_codec: int = 1,   # U2 实弹定案（2026-11-17）：item.data 必须 GCM，
                                    # 明文（0）→ ErrResp 2008 杀连，默认 1 为安全值
        sub_batch_max_items: int = 10,
        sub_batch_ack_timeout_s: float = 10.0,
        unsub_enabled: bool = False,
        ka_mode: str = "none",   # 2026-11-18 定案默认：App 无周期保活（源码 C2）；off=3001 轮转跑步机（根因①）
        sub_unique_id: bool = False,
        sub_staged: bool = False,
        # App 同款 pid8 3s 重请求 lane（2026-11-19 密度根因修复，
        # auction-trial-density-storage-fix-plan §3；源码依据：盯盘竞价页
        # BiddingZTQuotaFragment 继承 MVPTimerTaskFragment→BaseTimerTaskFragment
        # 默认周期 3000ms，Xf(666)→Pg()→p.j0(firstVisible,count)→a0(i,i2,true)
        # →y(2103,true) 0x40 订阅通道重发请求；.tmp_review/jadx_out_signsvc）。
        # 服务端对 2103 按「请求-快照」回整页 burst，会话内无周期更新——
        # App 靠 3s 定时重请求取密度，不是靠服务端周期推送。socket 无客户端频控
        # （2026-11-19 用户裁决；App 3s 即接受证据），默认 on；协议正确性归红线 9，
        # 1002/rst 走既有 fail-fast+退避，帧数/evicted_n fail-visible 观测（=0 可关）。
        pid8_refresh: bool = True,
        rebuild_enabled: bool = True, rebuild_union_k: int = 3,
        rebuild_cooldown_s: float = 90.0, rebuild_rate_budget: int = 300,
    ):
        if ka_mode not in ("610", "off", "none"):
            raise ValueError(f"ka_mode 非法值 {ka_mode!r}（仅支持 610|off|none）")
        if sub_staged and setup_inline_subs:
            raise ValueError("sub_staged 与 setup_inline_subs 不兼容（分波依赖读循环 drain 架构）")
        self._codec = codec
        self._host = host
        self._port = port
        self._device_id = device_id
        self._user_id = user_id
        self._token = token
        self._version_name = version_name
        self._channel_id = channel_id
        self._conn_type = conn_type
        self._api_version = api_version
        # 2026-11-19 用户裁决 A：帧间拟人停顿全拆（human_delay/drain_pause 机制
        # 整体删除）——App SocketWriterThread take→write→flush 零 sleep 零节流、
        # qn0.z() 连接后一次性连发；旧「爆发指纹/贴沿窗口」动机已证伪（README §3.7）。
        # 保活模式。2026-11-18 源码定案默认 none：
        # App 无周期保活（610 仅 userAuth 一次、无 Timer，独立审计 C2 实锤）；
        # off=3001 轮转跑步机（根因①）。历史注：P4「off 更贴 App」是 3 id 小面
        # 实验，动态面未复验即失效（README §3.7）；610→1106 为小面受控结果。
        self._ka_mode = ka_mode
        self._setup_inline_subs = bool(setup_inline_subs)
        self._retry_fail_count = 0        # App ReconnectManager.c：重连失败计数（退避梯索引）
        # App 忠实移植（§15）：服务端主动断连计数（SocketRepository.b）+ 上次时刻
        # （>10min 衰减）；健康长会话归零（App u()/j()，PC 适配判据 >=60s）。
        self._server_disconnect_count = 0
        self._last_server_disconnect_ts = 0.0
        # 死因分类观测：区分爆发指纹 RST(10054) / ErrResp 杀连(1106/1002/2008) /
        # 干净 EOF / 网络/auth/反作弊失败，供隔离探针与退避决策（README §3.4）。
        self._last_death_cause = ""
        self._death_cause_counts: Dict[str, int] = {}
        self._session_err_code: Optional[int] = None   # 本会话最近 ErrResp code（每会话复位）
        self._session_streaming = False                # 本会话是否进入收流（setup 早退判别）
        # 分波订阅（历史件，KPL_SUB_STAGED 默认关）：iso1「爆发窗体积阈值
        # ~110-130 帧/窗」模型已证伪（真凶=3101 错通道+3001 跑步机，README §3.7）：
        # 订阅爆发 rst_10054 曾被归因为**爆发窗体积阈值**触发（阈值 ∈ ~110-130 帧/窗，
        # staged1 三会话收敛；非会话累计——累计 ~300 帧存活 130s）。分波把初始
        # 爆发压到阈值下，wave2/3 漏斗错峰补齐；会话死亡未释放波次随会话作废。
        self._sub_staged = bool(sub_staged)
        self._staged_waves: List[Dict[str, Any]] = []
        self._staged_t0 = 0.0
        # 漏斗轮转游标（方案 A，用户裁决 2026-11-17）：跨会话持久，全池 ~300 ids
        # 约 2 会话轮完，单股 per-stock 刷新周期 ~3min
        self._staged_pool_cursor = 0
        self._enforce_trading_hours = bool(enforce_trading_hours)
        # 交易时段窗口（分钟数，默认=历史裁决值：09:00 建连预热竞价、15:35 收盘缓冲；
        # 运行时可改，set_trading_gate 单一出口）
        self._trading_windows: List[Tuple[int, int]] = [(9 * 60, 11 * 60 + 30),
                                                        (13 * 60, 15 * 60 + 35)]
        self._trading_weekends_off = True
        # offhours 复查等待唤醒事件：门控运行时切换/stop 立即唤醒（不等满 60s）
        self._gate_wake = threading.Event()
        # 打板/情绪订阅（0x40 通道 21xx 号段）；market_type 对应 app MoodPresenterImpl 的 l（市场类型）
        self._daban_subs = daban_subs
        self._daban_market_type = daban_market_type
        # 2103 打板个股列表页签（8=集合竞价 0=即将涨停 6=风向标 1=涨停 2=炸板 3=跌停，
        # kpl_daban_protocol.DABAN_LIST_PIDS；2026-11-08 增补炸板/跌停，历史存档同入
        # kpl_daban_pool 日档 zb_/dt_ 前缀通道，不新增数据集）。
        # 2026-10-27 实测（KPL_DEBUG 帧解密核对）：请求 count=200 服务器接受但推送页固定
        # 30 行（Resp.count 恒 30，竞价页 maxSize≈183）——分页只能 index 偏移多页订阅（App
        # 翻页同款），每页一帧订阅、按 Resp.index 合并成全量快照。
        self._daban_list_pids = tuple(daban_list_pids or ())
        self._daban_list_page_size = daban_list_page_size
        self._daban_list_pages = daban_list_pages
        self._daban_pool_pages_cap = max(int(daban_pool_pages_cap), 1)
        # 2112 会不会上龙虎榜预测订阅（2026-10-29 逆向 LhbWillStockModel 基线：count=30/
        # sortType=1/quotaType=0；0x40 通道同 daban 家族，默认关，开火验证后决定默认值）
        self._daban_lhb = bool(daban_lhb)
        # 3004/3101 RealtimeLHB 实时龙虎榜选股（ServiceHqList 族，App 基线 quotaType=6/
        # sortType=1/limitType=4/bjsType=1；默认关，独立于 daban_subs/daban_lhb）
        # count 采集放宽：App 原 UI count=1 → 2026-10-29 放宽 30 → 2026-10-30 用户裁决
        # 放宽 120（实际上榜全名单 ~83 只需一次拉全；服务器若设上限会在开火验证中暴露）
        self._lhb_realtime = bool(lhb_realtime)
        self._lhb_realtime_count = max(1, int(lhb_realtime_count))
        # 2203 个股涨停原因推送：订阅面=涨停池（2103 pid=1）当日成员，单股按需取数
        # （App 详情屏生命周期同款：订阅 → 快照 → 退订）。请求 Hq.HQReq{f1 stockId}。
        # zt_reason_inflight=同一时刻在订股数上限；zt_reason_timeout_s=在订未到流即退订
        # 回队的秒数；zt_reason_resweep_s=已到流集合的重扫周期（0=不重扫）。
        self._zt_reason_subs = bool(zt_reason_subs)
        self._zt_reason_snap: Dict[str, Dict[str, Any]] = {}   # stock_id → 推送解析 + ts
        self._zt_reason_subscribed: set = set()                # 本会话已发订阅的股
        self._pending_zt_reason: List[str] = []                # 待取队列（队首优先）
        self._zt_reason_inflight_max = max(1, int(zt_reason_inflight))
        self._zt_reason_timeout_s = max(1.0, float(zt_reason_timeout_s))
        self._zt_reason_resweep_s = max(0.0, float(zt_reason_resweep_s))
        self._zt_reason_inflight: Dict[str, float] = {}        # stock_id → 订阅发出时刻
        self._zt_reason_done: Dict[str, float] = {}            # stock_id → 快照到流时刻
        self._zt_reason_fail: Dict[str, int] = {}              # stock_id → 本轮超时次数
        self._zt_reason_skip: set = set()                      # 本轮多次超时不再重发
        self._zt_reason_sweep_t0 = time.time()
        # 2026-11-10 重排：daban 家族（21xx/2103/2112/3004/3101）不再在 setup 内联发送，
        # 改为入队由读循环限流续发（_drain_setup_subs）——见 _session 6c 注释
        self._pending_setup_frames: List[Dict[str, Any]] = []
        # 2501 板块股票池实时名单（App 板块详情页实时态源，IndexQuotaTLinePresenter
        # D2/k 反编译合同）：面=浏览器当前选中板块（单值）；换板块=同 subId(2501)
        # 换 req 重发（3001 换面同款，不 402）；会话重建后重发（App 进页即订同款）。
        # 3s 重请求（App BaseTimerTaskFragment「页可见且静止」同款）：一次性订阅
        # 丢包天然重试，同 2103 §3.13 自愈语义。快照按 plate_id 保留页合并视图。
        self._plate_face: Optional[str] = None
        self._plate_face_sent: Optional[tuple] = None   # 本会话已发的 (plate, start)
        self._plate_last_refresh = 0.0
        self._plate_stocks_snap: Dict[str, Dict[str, Any]] = {}   # plate_id → 页合并快照
        # pages/start → items；indexes/start → f21 行位次数组（App 按 indexes[i] 装配
        # 行序，items 打包序≠展示序）；top_stock_ids/index_names 末帧透传
        self._plate_refresh_s = 3.0
        # 页大小固定 200（服务端同参多帧分片且排序窗口随行情漂移，动态页帽会误判
        # 扫页步进产生重复行）
        self._plate_page_size = 200
        self._plate_cap = 300              # 每板块只订阅前 300 只（竞品同款「共N只(显示前300)」口径）
        self._plate_refresh_cursor = 0     # 3s 重请求轮转页游标（start = cursor*页大小）
        self._plate_sort_type = 1          # 2501 sortType：排序方向（1=降序）
        self._plate_quota_type = 6         # 2501 quotaType：排序列=表头配置 serverType
                                           # （涨幅=6，App 股票池默认列序）
        self._plate_name = ""              # 订阅板块名（身位归属截断判据，前端传入）
        self._plate_last_face_sig = None   # 最近一次下发帧的面签名（同面去重）
        # 当日曾封股 → 最后见到的 plate_id（pid=1 页帧内见到才更新，掉池不删）：
        # 炸板股掉入 pid=2 后 quotas[21] 上游清空，板块涨停家数（当日曾封口径）
        # 用它兑底；跨会话保留，仅服务进程重启/翻日重置。
        self._pool_seen_plate = {"date": "", "map": {}}
        # 订阅注册表（2026-11-17 P1，App qn0.e 同款语义，单一事实源替代旧
        # _resub_cache）：已发订阅原料 + ack attr2/attr3 回填 + 220 选择性重发
        # + 402 退订 diff + 211 批跟踪；会话重建时 clear_session（App qn0.f）
        self._sub_registry = SubRegistry()
        self._sub_registry_enabled = bool(sub_registry_enabled)
        mode = str(sub_batch_mode or "direct").strip().lower()
        if mode not in ("direct", "211"):
            raise ValueError(f"sub_batch_mode 非法值 {sub_batch_mode!r}（仅 direct|211）")
        self._sub_batch_mode = mode
        if int(sub_batch_codec) not in (0, 1):
            raise ValueError(f"sub_batch_codec 非法值 {sub_batch_codec!r}（仅 0|1）")
        self._sub_batch_codec = int(sub_batch_codec)
        self._sub_batch_max_items = max(1, int(sub_batch_max_items))
        self._sub_batch_ack_timeout_s = max(1.0, float(sub_batch_ack_timeout_s))
        self._batch_broken = False   # 会话级熔断：批 ack 超时/ErrResp → 本会话回退单帧
        self._unsub_enabled = bool(unsub_enabled)
        # §3.15 (i) 护栏重建：union 会话级观测 + 阈值/冷却/单飞护栏
        self._rebuild_enabled = bool(rebuild_enabled)
        self._rebuild_union_k = int(rebuild_union_k)
        self._rebuild_cooldown_s = float(rebuild_cooldown_s)
        self._rebuild_rate_budget = int(rebuild_rate_budget)
        self._push_union: set = set()
        self._union_new_ts: deque = deque()
        self._last_rebuild_ts = 0.0
        self._rebuild_inflight = False
        # per-stock 唯一 subId hint（KPL_SUB_UNIQUE_ID，方案 §12）：默认关沿用 cmd
        # （App w30 同款，多股共享 subId）；开启后会话内单调递增 unique hint。
        self._sub_unique_id = bool(sub_unique_id)
        self._sub_id_hint_next = self._SUB_ID_HINT_BASE   # _session 复位
        self._pending_unsub: List[int] = []   # 待退订 subId（2026-11-18 防抖已拆：整队分块一次发）
        # 402 已发帧 seq→subIds（2026-11-17 P3' 实弹：kind5 ack payload=28B 不透明
        # 状态块非 UnsubIdReq 回声，App qn0.d/q 同款按 seq 从原请求取 subIds）
        self._unsub_seq_ids: Dict[int, List[int]] = {}
        self._unsub_frames_sent = 0   # 会话级 402 帧计数（_session 复位，m6）
        self._zt_reason_lock = threading.Lock()
        # 2013 个股题材库热度推送（2026-11-08 题材龙头语料第 2 项）：单股按需取数
        # （2026-12-03 走 B，与 2203 同构，订阅面合同见 README §3.16）；
        # 请求 Hq.HQReq{f1 stockId}，number=题材热度（float）。
        self._theme_subs = bool(theme_subs)
        self._theme_snap: Dict[str, Dict[str, Any]] = {}   # stock_id → {stock_id, themes, ts}
        self._theme_subscribed: set = set()                # 本会话已发订阅的股
        self._pending_theme: List[str] = []                # 待取队列（队首优先）
        self._theme_inflight_max = max(1, int(theme_inflight))
        self._theme_timeout_s = max(1.0, float(theme_timeout_s))
        self._theme_resweep_s = max(0.0, float(theme_resweep_s))
        self._theme_inflight: Dict[str, float] = {}        # stock_id → 订阅发出时刻
        self._theme_done: Dict[str, float] = {}            # stock_id → 快照到流时刻
        self._theme_fail: Dict[str, int] = {}              # stock_id → 本轮超时次数
        self._theme_skip: set = set()                      # 本轮多次超时不再重发
        self._theme_sweep_t0 = time.time()
        self._theme_lock = threading.Lock()
        # 个股详情四通道订阅（2026-11-11 ④，2014/2202/2030/2010）：与 2203/2013 完全同款
        # 模式（订阅面=涨停池成员自动跟随、无退订、每会话重建订阅）。**默认关**——本轮
        # 只到 mock 全绿，实弹开火另走预登记 + 频控预算确认（AGENTS §1.2-9）：帧数上限
        # =涨停池成员数×4/会话（每通道每股一帧），块发语义（静默期 flush 合同，
        # 2026-11-19 裁决 A 后零节流），status 经 corpus_persist 计数 fail-visible。
        self._stock_detail_subs = bool(stock_detail_subs)
        self._detail_lane_cmds: Dict[str, int] = {
            "rplate": proto.CMD_STOCK_RELATED_PLATE,     # 所属板块（Hq.HQReq）
            "bdo": proto.CMD_STOCK_ZT_BIG_ORDER,         # 封板大单（ZTBigOrderDetailReq）
            "bf": proto.CMD_BF_REASON,                   # 爆发原因（Hq.HQReq）
            "abn": proto.CMD_ABNORMAL_PRICE,             # 异动提醒（AbnormalPriceReq）
        }
        self._detail_snaps: Dict[str, Dict[str, Dict[str, Any]]] = {
            k: {} for k in self._detail_lane_cmds}
        self._detail_subscribed: Dict[str, set] = {k: set() for k in self._detail_lane_cmds}
        self._pending_detail: Dict[str, List[str]] = {k: [] for k in self._detail_lane_cmds}
        self._detail_locks: Dict[str, threading.Lock] = {
            k: threading.Lock() for k in self._detail_lane_cmds}
        # 推送即落库（2026-11-10 用户裁决，与直播文本同款时点）：2013/2203 推送解析成功
        # 后立即写 kpl_daban_pool 日档（不再等 ：8000 archiver 盘后轮询拉快照）。
        # corpus_db_factory 可注入（pytest 用假库）；默认 storage_backend=mongodb 时才
        # 启用真实落库，其它后端结构化跳过（fail-visible，不静默）。
        self._corpus_db_factory = corpus_db_factory
        self._corpus_persist_stats: Dict[str, Any] = {
            "theme_ok": 0, "theme_fail": 0, "reason_ok": 0, "reason_fail": 0,
            # 2026-11-11 ③/④：2112/3004/3101 落库计数 + 个股详情四通道计数（fail-visible）
            "fc_ok": 0, "fc_fail": 0, "rt_ok": 0, "rt_fail": 0,
            "bdo_ok": 0, "bdo_fail": 0, "bf_ok": 0, "bf_fail": 0,
            "abn_ok": 0, "abn_fail": 0, "rplate_ok": 0, "rplate_fail": 0,
            # 竞价过程事实序列（2026-11-16 用户裁决：页面实时看竞价过程→事实采集落库）
            "bid_series_ok": 0, "bid_series_fail": 0,
            "last_error": ""}
        # 订阅页签 3s 重请求 lane（2026-11-19 裁决 C 立 pid8；2026-11-20 早盘事故
        # 根因修复泛化到全部订阅页签，README §3.13；App BaseTimerTaskFragment
        # 3000ms 同款）。socket 无客户端频控（2026-11-19 用户裁决）：默认 6 页签
        # （pid8 7 页+其余各 1 页=12 帧）/3s≈4 帧/s、全天≈57.6k 帧/日仅作 status
        # 观测（非门控）；每页周期=App 静止刷新周期（3s），非自创轮询；读循环
        # 2s recv 网格量化→实际节拍 3-4s（披露）；frames_sent/send_drops 进 status
        # fail-visible。会话在位即重请求（App「页可见且静止」语义不限时刻，
        # headless 等价=订阅即可见），window_active 纯观测；ErrResp 1002 → 既有
        # fail-fast+退避梯，不新增重试循环（红线 9）。kwarg/env 名 pid8 为历史兼容。
        self._daban_refresh = bool(pid8_refresh)
        self._daban_refresh_stats: Dict[str, Any] = {
            "frames_sent": 0, "last_ts": 0.0, "send_drops": 0,
            "mode": "rotate", "visible_pid": None,
            # 应答观测（周期=两次重请求 tick 间隔）：cycle_pages=本周期已收 2103
            # 页应答数；cycles=已闭合周期数；resp_pages_hist=每周期应答页数分布
            # （页数串键 → 周期数）；empty_frames=空帧计数（回包无任何有效条目）
            "cycle_pages": 0, "cycles": 0, "resp_pages_hist": {}, "empty_frames": 0}
        self._daban_last_refresh = 0.0   # 会话重建随 setup 初始 burst 重置（_session）
        # 重请求目标选择（12-19 结构化修正，链通道+显示通道两段式）：
        # 链通道=竞价窗（09:00-09:35）pid=8 全页每 tick 固定重请求（竞价链
        # universe+密度依赖，§3.11；tick 丢失不可挽回），不参与显示优先级竞争；
        # 显示通道=前端可见页上报（set_daban_visible，TTL 内）> 池页上报
        # （set_pool_view，TTL 内自愈）> 窗外单帧轮转兑底；窗内显示附加帧帽封顶。
        self._daban_visible_pid: Optional[int] = None
        self._daban_visible_ts = 0.0
        self._pool_view = False             # 板块行情页可见（zt_counts 源显示附加）
        self._pool_view_ts = 0.0            # 池页上报时刻（TTL 判定，set_pool_view 写）
        self._chain_last_frame_at: Optional[float] = None   # 最近一帧 pid=8 应答到达时刻（断流观测原料）
        self._chain_stale_state: Optional[bool] = None      # 断流跃迁态（None=未评估；窗外清回 None）
        self._daban_rotate_cursor = 0
        # 2026-11-20 §3.13：订阅面变更事件驱动 3001/3006 chunk 帧队列
        # （API 线程加锁入队、会话线程单写者发送；面不变不重发防跑步机）
        self._pending_group_frames: List[Dict[str, Any]] = []
        self._group_q_lock = threading.Lock()
        self._group_face_sig: Optional[tuple] = None   # setup 内联后设基线
        # §3.14 裁决 (d)：3001 推送可见窗 (start,count,sort)；None=全量推。
        # App mn0.b/SelectedStockChildPresenter.k() 同款：订阅清单=页签全量、
        # 推送窗=可见页；滚动/排序同 subId 重发移窗（组内 upsert 不累加）。
        self._group_window: Optional[Tuple[int, int, int]] = None
        # 竞价序列：2026-11-18 窗门控+节流已拆，pid=8 推送即全量落库（§3.9）
        # 龙虎榜快照缓存（task-4 读口）：2112/3004 均**空帧抑制**（同 2103 规：空 items
        # 不覆盖非空快照，仅刷 ts + last_empty_seen；2112 以 total=0 为语义清空）
        self._lhb_forecast_snap: Optional[Dict[str, Any]] = None
        self._lhb_realtime_snap: Optional[Dict[str, Any]] = None
        self._daban_lists: Dict[int, Dict[int, Dict[str, Any]]] = {}   # pidType → {index: 页快照}
        # 板块(801044/885423) + 个股(000001 平安银行)：3001 同时承载板块与个股行情订阅
        self._default_stock_ids = list(stock_ids or ["801044", "885423", "000001"])
        self._stock_ids = list(self._default_stock_ids)
        # 行情订阅面来源（2026-11-18 用户裁决：只进不出累积器是 rst_10054 残余根因
        # ——浏览器 relay 页板块树 merge 717 板块+31 股后永不衰减，852 id×2cmd/会话
        # 全量重发 vs App 离屏即清；ws 全断开时回落默认面，修 SubSource 透出）
        self._sub_source = "default"
        # 末帧归因环（2026-11-18）：1002/杀连时看最后发的是哪类帧
        self._sent_cmd_log: List[Dict[str, Any]] = []
        self._sub_prio_all: List[str] = []   # 优先块成员（分块轮询见 _resplit）
        self._sub_prio: List[List[str]] = []
        self._sub_rest: List[List[str]] = []
        self._resplit()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._subs_lock = threading.Lock()
        self._subs: List[queue.Queue] = []
        self._history = deque(maxlen=history)
        self._status = "idle"
        self._plate_url = ""
        self._plate_version = 0
        self._plate_tree = None      # {板块id: {name/parent/flag/py}}，懒下载快照解析
        self._rx = bytearray()       # 接收缓冲（帧对齐：跨 socket.timeout 保留残帧，新会话清零）
        self._last_error = ""
        self._session_no = 0
        self._stats = {"sessions": 0, "pushes": 0, "errors": 0, "started_at": 0.0,
                       "last_setup_s": 0.0, "last_session_s": 0.0,
                       "anti_cheat_rounds": 0}
        # 门控运行时覆盖持久化（2026-12-03）：运行时改门控落盘，重启恢复、TTL 到期
        # 自动回落默认值——防「夜间临时改门控验证→忘恢复→整夜空转连接」（
        # 11-30/12-02/12-03 夜间建连实证，详见 README §3.4 门控条目）。置于 _stats
        # 之后：恢复失败路径需 _err 可用。
        self._gate_defaults = {"enforce": bool(enforce_trading_hours),
                               "windows": list(self._trading_windows),
                               "weekends_off": True}
        self._gate_state_path = gate_state_path
        self._gate_override_ttl_s = max(0.0, float(gate_override_ttl_s))
        self._gate_source = "default"            # default|runtime|restored
        self._gate_expires_ts: Optional[float] = None
        self._load_gate_state()
        # 会话事件落盘（session_death/session_rebuild/trading_gate 追加 JSONL；
        # None=关闭，测试默认关）。启动回灌当日 death_cause_counts（观测跨重启连续）。
        self._event_log_path = event_log_path
        self._event_log_fails = 0
        self._rehydrate_death_causes()

    # ---- 公共 API ----

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._gate_wake.clear()
        self._stats["started_at"] = time.time()
        self._thread = threading.Thread(target=self._run_loop, name="kpl-collector", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._gate_wake.set()   # offhours 挂起中的等待立即唤醒退出

    def get_plate_tree(self) -> Dict[str, Any]:
        """板块树读口（二级目录映射）：2301 快照懒下载+解析，version 变化才重新拉取。"""
        if not self._plate_url:
            return {"ok": False, "degraded": True,
                    "reason": "plate_url 尚未捕获（等待下一个会话的 2301 应答）",
                    "sessions": self._stats["sessions"]}
        if self._plate_tree is not None and self._plate_version == self._plate_tree.get("version"):
            return {"ok": True, "version": self._plate_version, "tree": self._plate_tree}
        import urllib.request
        req = urllib.request.Request(self._plate_url, headers={"User-Agent": "ad"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
        tree = proto.parse_plate_snapshot(data)
        self._plate_tree = {"version": self._plate_version, "plates": tree}
        return {"ok": True, "version": self._plate_version, "tree": self._plate_tree}

    @staticmethod
    def _jsonable(obj: Any) -> Any:
        """递归净化为 JSON 可序列化载荷（读口兑底防线，2026-11-11）。

        bytes → utf-8 解码（失败 errors='replace'）；其余原样。背景：2103 f21
        packed indexes 原始 bytes 透传曾致读口 500 → :8000 代理降级
        kpl_upstream_unavailable、前端「即将涨停」页空。解析器层已修
        （_decode_packed_varints），此兑底保证任何未来漏网 bytes 不再 500。"""
        if isinstance(obj, (bytes, bytearray)):
            return bytes(obj).decode("utf-8", "replace")
        if isinstance(obj, dict):
            return {k: KplCollectorService._jsonable(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [KplCollectorService._jsonable(v) for v in obj]
        return obj

    def get_daban_list(self, pid_type: int) -> Dict[str, Any]:
        """2103 打板个股列表快照读口：按 index 合并已收到的推送页（跨页拼接成全量）。

        fail-visible：尚无任何页（采集未运行/页签未订阅/非法 pid_type）返回结构化降级
        载荷，不伪装成空列表。页缺口（如第 3 页未到流）在 pages_missing 里显式暴露。
        """
        try:
            key = int(pid_type)
        except (TypeError, ValueError):
            key = -1
        pages_all = self._daban_lists.get(key) or {}
        # burst 一致性合并：同一 tick 的各页响应属同一池状态代；跨代页（ts 差超窗）
        # 拼接会把旧代成员当当前池（股池收缩/切换窗口）。窗宽取 tick 间隔（3s）
        # 略小值：窗内页∈当前代，窗外页待本代重推自然补齐（缺页照常 pages_missing 披霞）。
        latest_ts = max((p.get("ts", 0.0) for p in pages_all.values()), default=0.0)
        pages = {i: p for i, p in pages_all.items()
                 if latest_ts - p.get("ts", 0.0) <= _DABAN_BURST_WINDOW_S}
        if not pages:
            return {"ok": False, "degraded": True,
                    "reason": "no_daban_list_snapshot",
                    "note": f"尚无 2103 快照（pid_type={pid_type}；订阅页签={list(self._daban_list_pids)}）",
                    "pid_type": pid_type, "running": self.is_running()}
        ordered = [pages[i] for i in sorted(pages)]
        items: List[Dict[str, Any]] = []
        for p in ordered:
            # 条目带页级 content_ts（该页最后一次非空回包时刻；页级空帧刷新不推进），
            # 供存档层按条目落成员内容时刻；旧缓存页无该字段 → 条目不带（不可判新鲜）
            cts = p.get("content_ts")
            for it in p.get("items") or []:
                items.append({**it, "content_ts": cts} if cts is not None else it)
        max_size = next((p.get("max_size") for p in ordered if p.get("max_size") is not None), 0)
        page_size = max(self._daban_list_page_size, 1)
        expected_pages = max(1, -(-int(max_size or 0) // page_size))
        present = {i // page_size for i in pages if isinstance(i, int) and i >= 0}
        latest = max(p.get("ts", 0.0) for p in ordered)
        content_ts = max((p.get("content_ts") for p in ordered
                          if p.get("content_ts") is not None), default=None)
        # 页级元数据全量透出（order_type/sort_type/index/count/indexes），供存档层
        # 全字段落库（2026-11-07 涨停池全量存档要求）；items 内含完整 quotas×28 原始数组。
        pages_meta = [
            {k: p.get(k) for k in ("index", "count", "order_type", "sort_type",
                                    "indexes", "max_size", "date", "raw_len", "ts",
                                    "content_ts")}
            for p in ordered
        ]
        return self._jsonable({
            "ok": True, "pid_type": key, "items": items,
            "max_size": max_size, "date": ordered[-1].get("date", ""),
            "pages": len(pages), "pages_expected": expected_pages,
            "pages_missing": sorted(set(range(expected_pages)) - present),
            "pages_meta": pages_meta,
            "ts": latest, "content_ts": content_ts,
            "raw_len": sum(p.get("raw_len", 0) for p in ordered),
        })

    def get_lhb_forecast(self) -> Dict[str, Any]:
        """2112 会不会上龙虎榜预测快照读口（task-4）。

        fail-visible：无快照（未开 daban_lhb/未收到帧）返回结构化降级载荷，
        不伪装空列表。09:35 前服务器回 total=0 属正常时段态（非降级）。
        """
        snap = self._lhb_forecast_snap
        if not snap:
            return {"ok": False, "degraded": True, "reason": "no_lhb_forecast_snapshot",
                    "note": f"尚无 2112 快照（daban_lhb={'on' if self._daban_lhb else 'off'}）",
                    "running": self.is_running()}
        return {"ok": True, **snap}

    def get_zt_reasons(self) -> Dict[str, Any]:
        """2203 涨停原因快照读口（试点）：{stock_id → 推送解析详情}。

        fail-visible：无快照（未开订阅/未到流）结构化降级，不伪装空表。
        订阅面=涨停池（2103 pid=1）成员，详情/梯队/题材字段见
        parse_hq_reasons_resp（proto 反编译合同）。
        快照时效由条目内推送 ts 自证（采集进程重启后自然清零；跨日残留
        由次日重启消除，属已知边界）。"""
        with self._zt_reason_lock:
            snap = {k: dict(v) for k, v in self._zt_reason_snap.items()}
            n_sub = len(self._zt_reason_subscribed)
        if not snap:
            return {"ok": False, "degraded": True, "reason": "no_zt_reason_snapshot",
                    "note": ("2203 订阅开关未开启（KPL_ZT_REASON_SUBS=0）"
                             if not self._zt_reason_subs else
                             "尚无 2203 快照（需当日盘中运行，订阅面=涨停池成员，进池后数秒内到流）"),
                    "running": self.is_running()}
        return {"ok": True,
                "reasons": snap,
                "count": len(snap),
                "ts": max(v.get("ts", 0) for v in snap.values()),
                "subscribed": n_sub}

    def get_theme_heat(self) -> Dict[str, Any]:
        """2013 题材库热度快照读口：{stock_id → {stock_id, themes[], ts}}。

        fail-visible：无快照结构化降级（与 2203 同款），不伪装空表。
        themes = parse_stock_related_theme_resp.items（id/name/number=题材热度）。
        """
        with self._theme_lock:
            snap = {k: {**v, "themes": list(v.get("themes") or [])}
                    for k, v in self._theme_snap.items()}
            n_sub = len(self._theme_subscribed)
        if not snap:
            return {"ok": False, "degraded": True, "reason": "no_theme_snapshot",
                    "note": ("2013 订阅开关未开启（KPL_THEME_SUBS=0）"
                             if not self._theme_subs else
                             "尚无 2013 快照（需当日盘中运行，订阅面=涨停池成员，进池后数秒内到流）"),
                    "running": self.is_running()}
        return {"ok": True,
                "themes": snap,
                "count": len(snap),
                "ts": max(v.get("ts", 0) for v in snap.values()),
                "subscribed": n_sub}

    def _pool_date_for_corpus(self) -> str:
        """推送落库用的交易日：涨停池（2103 pid=1）快照自带的 date 字段。

        无快照/无日期 → ""（调用方跳过本次落库并结构化暴露，不猜日期不错挂）。
        """
        snap = self.get_daban_list(1)
        return str(snap.get("date") or "") if snap.get("ok") else ""

    def _corpus_db(self):
        """落库连接（懒取）；不可用时返 None（fail-visible，不静默）。"""
        if self._corpus_db_factory is not None:
            return self._corpus_db_factory()
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return None   # pytest 进程内未注入假库 → 不落库（测试不碰真库）
        from backend.core.settings import get_settings
        from backend.data.repositories.repository_factory import (
            get_runtime_mongodb_database,
        )
        if get_settings().storage_backend != "mongodb":
            return None
        return get_runtime_mongodb_database()

    @staticmethod
    def _auction_window_active(now: Optional[float] = None) -> bool:
        """竞价语义窗 [09:15,09:30) CST——纯观测字段（status window_active）。

        2026-11-19 用户裁决 C：窗门控已拆——pid8 3s 重请求是 App「页可见且静止」
        语义（BaseTimerTaskFragment，不限时刻），会话在位即重请求；本字段仅披露
        当前时刻是否处于竞价窗，不再作用于发送判定。"""
        from datetime import datetime, timedelta, timezone
        dt = datetime.fromtimestamp(now if now is not None else time.time(),
                                    timezone(timedelta(hours=8)))
        hm = dt.hour * 3600 + dt.minute * 60 + dt.second
        return 9 * 3600 + 15 * 60 <= hm < 9 * 3600 + 30 * 60

    def _effective_stock_ids(self) -> List[str]:
        """3006 setup 面=浏览器面（2026-11-19 3006 竞价 lane 退役，单主链对齐 App）。"""
        return list(self._stock_ids)

    _PID8_REFRESH_INTERVAL_S = 3.0   # App BaseTimerTaskFragment 默认 3000ms 同款
    _DABAN_VISIBLE_TTL_S = 90.0      # 前端可见页上报有效期（30s 心跳+裕量）
    _POOL_VIEW_TTL_S = 90.0          # 池页上报有效期（与可见页同款；前端 20s 心跳维持，停跳自愈）
    _CHAIN_STALE_S = 15.0            # 竞价窗 pid=8 断流判定阈（App 3s 节奏×5）
    _DISPLAY_LANE_CAP = 4            # 窗内显示附加帧帽（叠加在 pid=8 链通道之上，预算红线 10）

    def _in_auction_refresh_window(self, now: Optional[float] = None) -> bool:
        """竞价链通道窗 [09:00,09:35) CST：pid=8 链通道（全页固定重请求，
        竞价链 universe 与竞价序列密度依赖，§3.11）；窗外 pid=8 仅随可见页/
        轮转出现。作用于链通道开关，非门控。"""
        dt = datetime.datetime.fromtimestamp(
            now if now is not None else time.time(), tz=TZ_SHANGHAI)
        hm = dt.hour * 60 + dt.minute
        return 9 * 60 <= hm < 9 * 60 + 35

    def set_daban_visible(self, pid: Optional[int]) -> Dict[str, Any]:
        """前端可见页上报（relay 个股行情/试盘页当前模式）：TTL 内该 pid 页签按
        App 可见页语义 3s 重请求；上报过期回落竞价窗/轮转语义。pid=None 清除。"""
        if pid is not None:
            pid = int(pid)
            if pid not in self._daban_list_pids:
                raise ValueError(
                    f"pid 须在订阅页签集 {list(self._daban_list_pids)} 内，got {pid!r}")
        self._daban_visible_pid = pid
        self._daban_visible_ts = time.time() if pid is not None else 0.0
        self._daban_refresh_stats["visible_pid"] = pid   # 立即观测（mode 随下 tick 更新）
        return self._daban_refresh_status()

    def set_pool_view(self, on: bool) -> Dict[str, Any]:
        """板块行情页可见上报（显示通道）：pid1/pid2（涨停池/炸板池）提为重请求
        优先（板块涨停家数 zt_counts 源，App「页可见才重请求」同语义）；TTL 内
        有效，前端驻留期 20s 心跳续期，页关/崩溃停跳即过期自愈（与可见页上报
        同款）；竞价窗内只作 pid=8 链通道之上的显示附加（帧帽 _DISPLAY_LANE_CAP），
        不参与链竞争（见 _daban_refresh_targets）。status pool_view=TTL 判定后
        有效态，滞留可观测。"""
        self._pool_view = bool(on)
        self._pool_view_ts = time.time() if on else 0.0
        return self._daban_refresh_status()

    def _pool_view_effective(self) -> bool:
        """池页上报有效态（TTL 判定后；过期=失效，页关/崩溃自愈）。"""
        return bool(self._pool_view) \
            and (time.time() - self._pool_view_ts) <= self._POOL_VIEW_TTL_S

    def _daban_refresh_targets(self, now: float) -> List[Tuple[int, int]]:
        """本 tick 应重请求的 (pid, page) 集合（链通道+显示通道两段式）。

        结构化根因修复（12-18 实证：显示优先旗压过 pid=8 致竞价序列断流
        136s/266s，试盘个股列表冻结）：数据链义务与显示偏好分段，显示旗
        不可能再挤压竞价链——
        - 链通道（窗内必选）：竞价窗 [09:00,09:35) pid=8 全页每 tick 固定重
          请求（竞价链 universe+密度依赖，§3.11；tick 丢失不可挽回）；
        - 显示通道（可选叠加）：前端可见页上报（TTL 内）> 池页可见（TTL 内）
          > 窗外单帧轮转兜底。窗内显示附加叠加在链通道之上，帧数
          _DISPLAY_LANE_CAP 封顶（溢出 display_cap_drop_n 计数留痕，红线 10
          不静默）；可见页=pid=8 时与链通道去重（同页集不重复发）。
        窗内无显示页 → mode=chain（纯链通道）；窗外无显示页 → mode=rotate。
        """
        pages = {pid: list(range(self._daban_pid_pages(pid)))
                 for pid in self._daban_list_pids}
        in_window = self._in_auction_refresh_window(now) and 8 in pages
        chain = [(8, pg) for pg in pages[8]] if in_window else []
        self._daban_refresh_stats["chain_frames_last"] = len(chain)
        display: List[Tuple[int, int]] = []
        visible: Optional[int] = None
        if (self._daban_visible_pid is not None
                and now - self._daban_visible_ts <= self._DABAN_VISIBLE_TTL_S
                and self._daban_visible_pid in pages):
            visible = self._daban_visible_pid
            mode = "visible"
            if not (in_window and visible == 8):
                display = [(visible, pg) for pg in pages[visible]]
                if in_window and len(display) > self._DISPLAY_LANE_CAP:
                    # 窗内显示附加统一帧帽（可见页同样适用：深池页深可达
                    # _daban_pool_pages_cap，无帽则链+可见可达 14 帧/3s）
                    self._daban_refresh_stats["display_cap_drop_n"] = (
                        self._daban_refresh_stats.get("display_cap_drop_n", 0)
                        + len(display) - self._DISPLAY_LANE_CAP)
                    display = display[:self._DISPLAY_LANE_CAP]
        elif (self._pool_view
                and (now - self._pool_view_ts) <= self._POOL_VIEW_TTL_S
                and (1 in pages or 2 in pages)):
            mode = "pool"
            display = [(pid, pg) for pid in (1, 2) if pid in pages
                       for pg in pages[pid]]
            if in_window and len(display) > self._DISPLAY_LANE_CAP:
                # 页级交错排序（同页码两池并列）后再截断：pid1 深池时 pid2
                # 页仍入帽内，不整窗饥饿
                display.sort(key=lambda t: (t[1], t[0]))
                self._daban_refresh_stats["display_cap_drop_n"] = (
                    self._daban_refresh_stats.get("display_cap_drop_n", 0)
                    + len(display) - self._DISPLAY_LANE_CAP)
                display = display[:self._DISPLAY_LANE_CAP]
        elif in_window:
            mode = "chain"
        else:
            mode = "rotate"
            flat = [(pid, pg) for pid in sorted(pages) for pg in pages[pid]]
            if flat:
                cur = self._daban_rotate_cursor % len(flat)
                self._daban_rotate_cursor = (cur + 1) % len(flat)
                display = [flat[cur]]
        self._daban_refresh_stats["mode"] = mode
        self._daban_refresh_stats["visible_pid"] = visible
        return chain + display

    def _check_chain_stale(self, now: float) -> None:
        """竞价窗 pid=8 断流跃迁观测（fail-visible，非门控）：窗内帧到达超阈
        → chain_stale 事件；恢复 → chain_recover；窗外清回未评估。首评即滞留
        也发（进程窗中段启动即断链不被静默）。"""
        if not self._in_auction_refresh_window(now):
            self._chain_stale_state = None
            return
        if 8 not in self._daban_list_pids:
            # 页签集无 pid8（非默认配置）：链通道不存在，观测不适用（与
            # targets「窗内不硬选」同口径，不假阳性）
            self._chain_stale_state = None
            return
        last = self._chain_last_frame_at
        stale = last is None or (now - last) > self._CHAIN_STALE_S
        prev = self._chain_stale_state
        self._chain_stale_state = stale
        if prev is not None and prev == stale:
            return
        if prev is None and not stale:
            return   # 首评健康静默（无先前滞留态可恢复，不发 chain_recover）
        if stale:
            self._emit(KplEvent(type="chain_stale", ts=time.time(),
                                lane="daban_refresh",
                                stale_s=(round(now - last, 1)
                                         if last is not None else None)))
        else:
            self._emit(KplEvent(type="chain_recover", ts=time.time(),
                                lane="daban_refresh"))

    def _daban_pid_pages(self, pid: int) -> int:
        """页深：pid=8 固定 _daban_list_pages；其余页签按缓存 maxSize 动态覆盖全池。

        页深=ceil(maxSize/30)，cap 封顶约束订阅面预算（红线 10：订多少随池规模，
        面帽硬顶）；无缓存（首个会话）先 1 页，首帧 maxSize 到流后下一轮即扩展。
        取缓存最大值（棘轮向上）：页缺口期部分页缺席不缩小覆盖面；收缩由淘汰
        （按新帧 maxSize 裁掉越界页）承担。
        """
        if pid == 8:
            return self._daban_list_pages
        max_size = 0
        for p in (self._daban_lists.get(pid) or {}).values():
            ms = p.get("max_size")
            if isinstance(ms, (int, float)) and ms > max_size:
                max_size = int(ms)
        if max_size <= 0:
            return 1
        page_size = max(self._daban_list_page_size, 1)
        return min(-(-max_size // page_size), self._daban_pool_pages_cap)

    def _drain_daban_refresh(self, sock: Any, next_seq: Any,
                             now: Optional[float] = None) -> None:
        """App 同款订阅页签 3s 重请求（仅会话线程）。

        2026-11-19 裁决 C 立 pid8 lane；2026-11-20 早盘事故根因修复泛化到全部
        订阅页签（README §3.13）：裁决 A 零节流后 setup 一次性 2103 订阅帧同瞬
        burst，上游对部分一次性请求不回包（pid=0/1/2/3/6 五页签全天无快照 →
        no_pool_date 链式拒落库）；pid8 因 3s 重请求形成天然重试而幸存。App
        语义=BaseTimerTaskFragment「页可见且静止」3000ms 重请求；2026-12-03
        用户裁决前 headless 等价误取「订阅即可见=全部页签不限时刻重发」，
        本轮收敛（见下方订阅面语义段）。
        帧形态与 setup 6d 完全同款（pkg 0x40 + ext 02 0837）；零节流（裁决 A）；
        send 失败 fail-visible 后 fail-fast 上抛重连（ErrResp 1002 既有杀连链）。
        落库联动：2103 pid8 每帧即归档（既有钩子不变）。

        订阅面语义（12-19 链通道+显示通道两段式）：本 tick 目标由
        _daban_refresh_targets 决定——窗内 pid=8 链通道必选（全页固定重请求，
        显示旗不可挤压）+ 显示通道（可见页/池页，TTL 内；窗内帧帽封顶）>
        窗外无显示页时单帧轮转。帧形态与 setup 6d 完全同款（pkg 0x40 + ext
        02 0837）；零节流（裁决 A）；send 失败 fail-visible 后 fail-fast 上抛
        重连（ErrResp 1002 既有杀连链）。落库联动：2103 每帧即归档（既有钩子
        不变）。帧数观测（非门控）：窗内=pid8 页深+显示附加（封顶 4）；窗外=
        显示页页深×1/3s 或轮转 1 帧/3s。注册表同 topic 重登记合并更新既有条目。
        """
        if not self._daban_refresh or not self._daban_subs:
            return
        if not self._daban_list_pids:
            return
        now = now if now is not None else time.time()
        if now - self._daban_last_refresh < self._PID8_REFRESH_INTERVAL_S:
            return
        self._daban_last_refresh = now
        self._close_refresh_cycle()
        self._check_chain_stale(now)
        items = []
        for pid, page in self._daban_refresh_targets(now):
            req_pb = daban.build_daban_stock_list_req_pb(
                pid, index=page * self._daban_list_page_size,
                count=self._daban_list_page_size)
            items.append({
                "cmd": daban.CMD_DABAN_STOCK_LIST, "req": req_pb,
                "ext": bytes([0x02]) + struct.pack(">H", daban.CMD_DABAN_STOCK_LIST),
                "priority": pid == 8, "key": f"pid{pid}:{page}"})
        try:
            self._drain_send(sock, next_seq, items, "daban_refresh")
        except OSError as exc:
            sent = getattr(exc, "sent_count", 0)
            dropped = len(items) - sent
            # review L1：部分发送成功帧也计入 frames_sent（观测面不少计）
            self._daban_refresh_stats["frames_sent"] += sent
            self._daban_refresh_stats["send_drops"] += dropped
            self._err(f"daban refresh send failed: {exc} "
                      f"(sent={sent} dropped={dropped}, fail-fast reconnect)")
            self._emit(KplEvent(type="subscribe_send_dropped", ts=time.time(),
                                lane="daban_refresh", cmd=daban.CMD_DABAN_STOCK_LIST,
                                sent=sent, dropped=dropped, session=self._session_no,
                                error=str(exc)))
            raise
        self._daban_refresh_stats["frames_sent"] += len(items)
        self._daban_refresh_stats["last_ts"] = now

    def _close_refresh_cycle(self) -> None:
        """闭合上一个应答周期：cycle_pages 计入分布并清零（纯统计，不改发送面）。"""
        st = self._daban_refresh_stats
        key = str(st["cycle_pages"])
        st["resp_pages_hist"][key] = st["resp_pages_hist"].get(key, 0) + 1
        st["cycles"] += 1
        st["cycle_pages"] = 0

    def _daban_refresh_status(self) -> Dict[str, Any]:
        """订阅页签重请求 lane 结构化观测（status 透出；不藏状态）。"""
        st = self._daban_refresh_stats
        return {"enabled": self._daban_refresh,
                "frames_sent": st["frames_sent"],
                "last_ts": st["last_ts"],
                "send_drops": st["send_drops"],
                "window_active": self._auction_window_active(),
                "mode": st["mode"],
                "visible_pid": st["visible_pid"],
                "pool_view": self._pool_view_effective(),
                "chain_frames_last": st.get("chain_frames_last", 0),
                "display_cap_drop_n": st.get("display_cap_drop_n", 0),
                "chain_last_frame_at": self._chain_last_frame_at,
                "chain_stale": self._chain_stale_state,
                "cycles": st["cycles"],
                "cycle_open_pages": st["cycle_pages"],
                "resp_pages_hist": dict(st["resp_pages_hist"]),
                "empty_frames": st["empty_frames"],
                "pages_by_pid": {str(pid): self._daban_pid_pages(pid)
                                 for pid in self._daban_list_pids}}

    def _drain_group_frames(self, sock: Any, next_seq: Any) -> None:
        """订阅面变更入队的 3001/3006 chunk 帧续发（仅会话线程）。

        2026-11-20 早盘事故根因修复（README §3.13）：11-18 ka_mode=none 拆 3001
        轮转保活后 set_subscriptions 只改内存清单无发送路径，动态面（relay 页
        签引导/详情补订）交付依赖 setup 时刻竞态——POST 落在 setup 后则服务端
        只有初始默认面（实弹观测：718 板块订阅面实际仅 3 id 在推）。修复=App
        页开即订语义：面变更即入队 chunk 帧由读循环续发（零节流裁决 A）；面不变
        不重发（relay 周期同清单 POST 不形成跑步机）。API 线程只入队（锁保护），
        socket 单写者=会话线程不变；send 失败 fail-fast 重连重建。

        2026-11-20 裁决 (a)：**每 tick 续发一帧**（2s recv 网格自然间距、不加
        人工 sleep，裁决 A 零节流不变）——App 订阅随页开事件逐个入队、从无
        同瞬多 chunk；headless 同瞬多 chunk burst 在服务端批内丢部分 chunk
        （实弹 pending 无 ack，§3.13 三轮），每 tick 一帧=重建 App 自然事件间距。
        """
        with self._group_q_lock:
            if not self._pending_group_frames:
                return
            batch = [self._pending_group_frames.pop(0)]   # 裁决 (a)：每 tick 一帧
        try:
            self._drain_send(sock, next_seq, batch, "dynamic_group")
        except OSError as exc:
            sent = getattr(exc, "sent_count", 0)
            dropped = len(batch) - sent
            self._err(f"dynamic group send failed: {exc} "
                      f"(sent={sent} dropped={dropped}, fail-fast reconnect)")
            self._emit(KplEvent(type="subscribe_send_dropped", ts=time.time(),
                                lane="dynamic_group", cmd=proto.CMD_GROUP_QUOTAS,
                                sent=sent, dropped=dropped, session=self._session_no,
                                error=str(exc)))
            raise

    def _group_face_signature(self) -> tuple:
        """当前 3001/3006 chunk 面签名（同面判定单一事实源）。"""
        chunks3001 = list(self._sub_prio + self._sub_rest) or [list(self._stock_ids)]
        chunks3006 = list(self._chunks(self._effective_stock_ids()))
        return (tuple(tuple(c) for c in chunks3001),
                tuple(tuple(c) for c in chunks3006),
                self._group_window)

    def _gq_req(self, chunk: List[str]) -> bytes:
        """3001 req 单一出口（§3.14 (d)）：可见窗 start/count/sort（App mn0.b
        同款字段号 1/2/3/4/10）；count=min(窗, len(chunk)) 防 2000（count>len
        实测相关）；无窗=全量（count=len，旧合同）。"""
        w = self._group_window
        if w is None:
            return proto.build_group_quotas_req_pb(chunk)
        return proto.build_group_quotas_req_pb(
            chunk, sort_type=w[2], start=w[0], count=min(w[1], len(chunk)))

    def _queue_group_face_change(self) -> None:
        """面变更 → 入队 3001/3006 chunk 帧（§3.13 事件驱动订阅）；同面短路。"""
        sig = self._group_face_signature()
        if sig == self._group_face_sig:
            return
        self._group_face_sig = sig
        chunks3001 = list(self._sub_prio + self._sub_rest) or [list(self._stock_ids)]
        chunks3006 = list(self._chunks(self._effective_stock_ids()))
        frames: List[Dict[str, Any]] = []
        for chunk in chunks3001:
            frames.append({"cmd": proto.CMD_GROUP_QUOTAS,
                           "req": self._gq_req(chunk),
                           "ext": bytes([0x02]) + struct.pack(">H", proto.CMD_GROUP_QUOTAS),
                           "key": ",".join(chunk), "lane": "dynamic_group"})
        for chunk in chunks3006:
            hq = b"".join(proto.pb_bytes(1, sid.encode()) for sid in chunk)
            frames.append({"cmd": proto.CMD_HQ_ID_LIST, "req": hq,
                           "ext": bytes([0x02]) + struct.pack(">H", proto.CMD_HQ_ID_LIST),
                           "key": ",".join(chunk), "lane": "dynamic_group"})
        with self._group_q_lock:
            self._pending_group_frames.extend(frames)

    def _persist_corpus(self, lane: str, payload: Dict[str, Any]) -> None:
        """单条推送即时落库（线程内同步写，单写者=本采集线程；失败不阻断收流）。

        lane="theme" → archive_theme_corpus；"reason" → archive_reason_corpus；
        2026-11-11 ③扩展："fc" → archive_lhb_forecast（2112），"rt" →
        archive_lhb_realtime（3004/3101）；④扩展："bdo"/"bf"/"abn"/"rplate" →
        archive_stock_detail_corpus（个股详情四通道，订阅默认关）。
        跨日残留/无交易日/空 payload 由归档函数结构化拒绝（不猜不补）。
        """
        from backend.services.kpl_daban_archiver import (
            archive_bidding_series,
            archive_lhb_forecast,
            archive_lhb_realtime,
            archive_reason_corpus,
            archive_stock_detail_corpus,
            archive_theme_corpus,
        )
        fns = {"theme": archive_theme_corpus, "reason": archive_reason_corpus,
               "fc": archive_lhb_forecast, "rt": archive_lhb_realtime,
               "bdo": lambda db, snap: archive_stock_detail_corpus(db, snap, lane="bdo"),
               "bf": lambda db, snap: archive_stock_detail_corpus(db, snap, lane="bf"),
               "abn": lambda db, snap: archive_stock_detail_corpus(db, snap, lane="abn"),
               "rplate": lambda db, snap: archive_stock_detail_corpus(db, snap, lane="rplate"),
               "bid_series": archive_bidding_series}
        events = {"theme": "theme_heat_persist", "reason": "zt_reasons_persist",
                  "fc": "lhb_forecast_persist", "rt": "lhb_realtime_persist",
                  "bdo": "stock_detail_persist", "bf": "stock_detail_persist",
                  "abn": "stock_detail_persist", "rplate": "stock_detail_persist",
                  "bid_series": "bidding_series_persist"}
        try:
            # 2026-11-11 评审 nit-6：lane 校验入 try（拼错 lane 走 fail 计数不杀会话）
            if lane not in fns:
                raise ValueError(f"unknown corpus lane: {lane}")
            if lane == "bid_series":
                # 竞价序列日期源=自身合并快照（pid=8 自带 date；早盘 pid=1 池可能无日期，
                # 不能拿池快照当唯一日期源）
                date = str((payload or {}).get("date") or "")
            else:
                date = self._pool_date_for_corpus()
            if not date:
                raise RuntimeError("no_pool_date")
            db = self._corpus_db()
            if db is None:
                raise RuntimeError("corpus_db_unavailable")
            result = fns[lane](db, {"ok": True, "date": date, **payload})
            if result.get("ok"):
                self._corpus_persist_stats[f"{lane}_ok"] += 1
            else:
                self._corpus_persist_stats[f"{lane}_fail"] += 1
                self._corpus_persist_stats["last_error"] = (
                    f"{lane}:{result.get('reason')}")
            self._emit(KplEvent(type=events[lane],
                                ts=time.time(), date=date,
                                ok=bool(result.get("ok")),
                                reason=str(result.get("reason") or "")))
        except Exception as exc:   # 落库失败绝不阻断收流（fail-visible 进 stats/事件）
            self._corpus_persist_stats[f"{lane}_fail"] = \
                self._corpus_persist_stats.get(f"{lane}_fail", 0) + 1
            self._corpus_persist_stats["last_error"] = f"{lane}:{exc}"
            self._err(f"{lane} push persist failed: {exc}")
            self._emit(KplEvent(type=events.get(lane, "corpus_persist_error"),
                                ts=time.time(), ok=False,
                                reason=f"persist failed: {type(exc).__name__}"))

    def _pool_stock_ids(self) -> List[str]:
        """涨停池（2103 pid=1）合并快照成员 id（跨页去重，保序）。"""
        out: List[str] = []
        for page in (self._daban_lists.get(1) or {}).values():
            for it in (page.get("items") or []):
                sid = str(it.get("stock_id") or "").strip()
                if sid and sid not in out:
                    out.append(sid)
        return out

    def _pool_stock_ids_today(self) -> List[str]:
        """涨停池（2103 pid=1）当日日期页的成员 id（跨页去重，保序）。

        页日期缺席按当日处理；页日期早于当日=上一交易日成员（2203 回的是旧日详情），
        不进订阅队列。"""
        today = self._today_cn()
        out: List[str] = []
        for page in (self._daban_lists.get(1) or {}).values():
            date = str((page or {}).get("date") or "").strip()
            if date and date != today:
                continue
            for it in ((page or {}).get("items") or []):
                sid = str((it or {}).get("stock_id") or "").strip()
                if sid and sid not in out:
                    out.append(sid)
        return out

    def _today_cn(self) -> str:
        """CST 当日日期 YYYY-MM-DD。"""
        n = datetime.datetime.now(TZ_SHANGHAI)
        return f"{n.year:04d}-{n.month:02d}-{n.day:02d}"

    def _queue_zt_reason_new(self, stock_ids: List[str]) -> int:
        """涨停池成员入 2203 待取队列：已到流、在订、已排队、本轮多次超时的不重复入队。"""
        if not self._zt_reason_subs:
            return 0
        new_ids: List[str] = []
        with self._zt_reason_lock:
            for sid in stock_ids:
                sid = str(sid or "").strip()
                if (not sid or sid in self._zt_reason_done or sid in self._zt_reason_inflight
                        or sid in self._zt_reason_skip or sid in self._pending_zt_reason):
                    continue
                self._pending_zt_reason.append(sid)
                new_ids.append(sid)
        if new_ids:
            self._emit(KplEvent(type="zt_reasons_status", ts=time.time(),
                                note=f"queued {len(new_ids)} new 2203 subscriptions",
                                stock_ids=new_ids))
        return len(new_ids)

    def _reset_zt_reason_session(self) -> None:
        """会话开始：服务器订阅随上一会话失效，在订股回队首；已到流股不重订。"""
        with self._zt_reason_lock:
            stale = list(self._zt_reason_inflight)
            self._zt_reason_inflight.clear()
            self._zt_reason_subscribed.clear()
            self._pending_zt_reason = stale + [
                s for s in self._pending_zt_reason if s not in stale]
        if not self._sub_staged:
            self._queue_zt_reason_new(self._pool_stock_ids_today())

    def _on_zt_reason_arrived(self, sid: str) -> None:
        """在订股快照到流：释放在订位并记完成（跨会话不重订，重扫时清空）。"""
        with self._zt_reason_lock:
            if sid not in self._zt_reason_inflight:
                return
            del self._zt_reason_inflight[sid]
            self._zt_reason_done[sid] = time.time()
            self._zt_reason_fail.pop(sid, None)
            self._stats["zt_reason_arrived"] = self._stats.get("zt_reason_arrived", 0) + 1

    def _sync_zt_reason_unsub(self) -> None:
        """已不在订的 2203 条目入 402 退订队（App 页面 onPause 同款）；未 ack 条目
        尚无服务端 subId，留待会话失效。"""
        if not self._unsub_enabled:
            return
        with self._zt_reason_lock:
            keep = set(self._zt_reason_inflight)
        cands = self._sub_registry.unsub_candidates("zt_reason", proto.CMD_HQ_REASONS, keep)
        for e in cands:
            if e.sub_id not in self._pending_unsub:
                self._pending_unsub.append(e.sub_id)
        self._sub_registry.mark_unsub_sent(cands)

    def _zt_reason_face(self) -> Dict[str, Any]:
        """2203 单股按需订阅面观测（尽力快照，供 status 跨线程读）。"""
        with self._zt_reason_lock:
            inflight, queued = len(self._zt_reason_inflight), len(self._pending_zt_reason)
            done = len(self._zt_reason_done)
            sweep_age = time.time() - self._zt_reason_sweep_t0
        return {
            "inflight_max": self._zt_reason_inflight_max,
            "timeout_s": self._zt_reason_timeout_s,
            "resweep_s": self._zt_reason_resweep_s,
            "inflight": inflight, "queued": queued, "done_n": done,
            "sweep_age_s": round(sweep_age, 1),
            "sent": self._stats.get("zt_reason_sent", 0),
            "arrived": self._stats.get("zt_reason_arrived", 0),
            "timeouts": self._stats.get("zt_reason_timeouts", 0),
            "stalls": self._stats.get("zt_reason_stalls", 0),
            "resweeps": self._stats.get("zt_reason_resweeps", 0),
            "stale_page_skips": self._stats.get("zt_reason_stale_page_skips", 0),
        }

    # drain 每 tick 最多发送帧数（2026-11-10 修复 10054 循环）：6g 一次性入队全池成员

    # App ReconnectManager 忠实移植（§15，替换 §14 拍脑袋 2·2^n/<60s/120s）：
    # 退避梯 j={0,1,2,4,8,15,30}s（App j 数组，末项 WorkRequest.DEFAULT_BACKOFF_DELAY=30000），
    # ±20% 抖动（App v()）；服务端主动断开 base 3s、从未 auth 且断连计数>3 → 60s
    # （App r()/a.d）；服务端断连计数 >10min 间隔衰减（App SocketRepository.i）。
    _APP_RETRY_LADDER_S = (0.0, 1.0, 2.0, 4.0, 8.0, 15.0, 30.0)
    _APP_RETRY_JITTER = 0.2
    _APP_SERVER_REJECT_BASE_S = 3.0
    _APP_SERVER_REJECT_DEGRADE_S = 60.0
    _APP_SERVER_DISCONNECT_DECAY_S = 600.0
    # PC 适配：App auth-success≈健康长会话（故归零）；PC auth 后仍 ~60s 被杀，
    # 归零判据用健康长会话 >=60s（仅 auth 归零会致每次快重连螺旋）。
    _APP_HEALTHY_SESSION_S = 60.0
    # 2026-11-19 用户裁决 B：App SocketReaderThread 读超时 20s（b.c().d(20L,SECONDS)），
    # SocketTimeoutException → msg103 断线重连——20s 无任何帧即自断，靠服务端推数据活着。
    _APP_READ_SILENCE_TIMEOUT_S = 20.0

    # 211 可批白名单（U1 实弹：仅 hqDaban 全局族受理；2103 列表页/2203/2013/
    # detail per-stock 批内逐项拒 2000+无 topic。仅 2114/2115/2116 经探针验证，
    # 其余同族推定；flag 默认 direct 不启用，白名单为灰度前置硬护栏，review M2）。
    _BATCHABLE_CMDS = frozenset(daban.DABAN_SUB_CMDS)
    # per-stock 唯一 subId hint 基址（方案 §12）：高于 cmd 域（max cmd ~0x0C1D），
    # 避免与全局族 subId=cmd 撞；会话内单调递增，每股独立 subId → 402 精准退单股。
    _SUB_ID_HINT_BASE = 0x4000

    # ---- 订阅注册表化 + 211 批量增强（2026-11-17 P0-P3）----

    def _sub_batch_active(self) -> bool:
        """211 批量信封是否生效：flag=211 且未熔断且非 inline 模式
        （setup_inline_subs 模式始终单帧，方案 §4 P3；「0x40 窗口合同」动机已证伪，
        README §3.7）。"""
        return (self._sub_batch_mode == "211" and not self._batch_broken
                and not self._setup_inline_subs)

    def _batch_fallback(self, reason: str) -> None:
        """会话级熔断：本会话后续订阅回退单帧 drain（fail-visible 事件+计数）。
        触发源：批 ack 超时 / 批 ack 解析失败 / 未决批期间收 ErrResp。
        新会话复位（探针未钉死前不跨会话持久化熔断态）。"""
        if self._batch_broken:
            return
        self._batch_broken = True
        self._stats["batch_fallback_n"] = self._stats.get("batch_fallback_n", 0) + 1
        self._err(f"211 batch fallback to direct: {reason}")
        self._emit(KplEvent(type="batch_fallback", ts=time.time(), reason=reason,
                            session=self._session_no,
                            unacked=self._sub_registry.unacked_batches()))

    def _drain_send(self, sock: Any, next_seq: Any, items: List[Dict[str, Any]],
                    lane: str) -> int:
        """订阅帧发送统一出口（drain 四队列共用；2026-11-17 P3）。

        items=[{cmd, req, ext, key?, priority?, plain?}]。direct 模式逐帧
        （帧序/enc 回退）；211 模式打包 ≤max_items 项/批信封。
        2026-11-19 裁决 A：帧间零节流（App SocketWriterThread take→write→flush
        同款，qn0.z() 零延迟连发）。
        plain 项走 0x30 普通通道不入注册表（3101，README §3.7）。发送成功后
        register 入注册表（P1 单一事实源）。返回已发项数；OSError 附
        sent_count 上抛，调用方 fail-visible 后 fail-fast 结束会话重连
        （2026-11-18 拆 _sock_dead 静默门禁）。"""
        sent = 0
        try:
            direct_items = list(items)
            if self._sub_batch_active():
                # M2 白名单分流：仅 hqDaban 全局族入批，其余（2103 页/per-stock/
                # detail/lhb）恒 direct——批内必拒通道不得入批（U1 裁决）。
                batchable = [it for it in items if it["cmd"] in self._BATCHABLE_CMDS]
                direct_items = [it for it in items if it["cmd"] not in self._BATCHABLE_CMDS]
                if batchable and self._sub_batch_codec == 1:
                    # m1 预检 enc：任一项失败→熔断+全部回退 direct，绝不产出
                    # codec=0 明文项（U2 实弹：明文→2008 杀连）。
                    if any(not self._codec.enc(it["req"]) for it in batchable):
                        self._stats["batch_enc_fallback_n"] = \
                            self._stats.get("batch_enc_fallback_n", 0) + 1
                        self._batch_fallback("batch_enc_failed")
                        direct_items, batchable = list(items), []
                if batchable:
                    entries = [SubEntry(cmd=it["cmd"], req=it["req"], ext=it["ext"],
                                        seq=0, lane=str(it.get("lane") or lane),
                                        key=str(it.get("key") or ""),
                                        priority=bool(it.get("priority")))
                               for it in batchable]
                    for chunk in self._sub_registry.plan_batches(
                            entries, next_seq, max_items=self._sub_batch_max_items):
                        batch_seq = next_seq()
                        specs = []
                        for spec in chunk:
                            data, codec = spec["data"], 0
                            if self._sub_batch_codec == 1:
                                data, codec = self._codec.enc(spec["data"]), 1  # 预检已保非空
                            specs.append({**spec, "data": data, "codec": codec})
                        pb = proto.build_sub_reqs_pb(specs)
                        enc = self._codec.enc(pb)
                        frame = proto.build_frame(
                            proto.CMD_SUB_BATCH, batch_seq, enc or pb, d=0,
                            encrypted=bool(enc), pkg=proto.PKG_ROUTE,
                            ext=bytes([0x02]) + struct.pack(">H", proto.CMD_SUB_BATCH))
                        self._dbg("C", frame)
                        sock.sendall(frame)
                        now = time.time()
                        chunk_entries = [s["_entry"] for s in chunk]
                        for s, e in zip(chunk, chunk_entries):
                            e.seq = int(s["seqId"])
                            e.sent_at = now
                            self._sub_registry.register(e)
                        self._sub_registry.bind_batch(batch_seq, chunk_entries)
                        self._sub_registry.track_batch(batch_seq, len(chunk), now)
                        self._stats["batch_frames_sent"] = \
                            self._stats.get("batch_frames_sent", 0) + 1
                        sent += len(chunk)
            for it in direct_items:
                enc = self._codec.enc(it["req"])
                seq = next_seq()
                plain = bool(it.get("plain"))
                # 2026-11-18 源码定案：plain 项（3101 一次性查询）走 0x30 普通通道
                # 无 ext 路由头、不入注册表（App e((byte)3) 同款；0x40 通道发 3101
                # = ErrResp 1002 杀连）
                frame = proto.build_frame(it["cmd"], seq, enc or it["req"], d=0,
                                          encrypted=bool(enc),
                                          pkg=proto.PKG_AUTH if plain else proto.PKG_ROUTE,
                                          ext=b"" if plain else it["ext"])
                self._dbg("C", frame)
                sock.sendall(frame)
                if not plain:
                    self._sub_registry.register(SubEntry(
                        cmd=it["cmd"], req=it["req"], ext=it["ext"], seq=seq,
                        lane=str(it.get("lane") or lane), key=str(it.get("key") or ""),
                        priority=bool(it.get("priority")), sent_at=time.time()))
                else:
                    self._stats["plain_req_sent"] = self._stats.get("plain_req_sent", 0) + 1
                sent += 1
            return sent
        except OSError as exc:
            exc.sent_count = sent   # 调用方 drop 计数/回队用
            raise

    def _flush_pending_inline(self, sock: Any, next_seq: Any, lane: str) -> None:
        """setup_inline_subs 模式：待发订阅帧 setup 内一次性连发（App qn0.z()
        连接后一次性全发 b 队列同款，零分波）。历史注：当初「0x40 帧窗口关闭后
        发送→1002」的动机已证伪——11-18 源码定案 ErrResp 1002 真凶=3101 错用
        0x40 通道（README §3.7），E1-E4 探针结论同为该误归因；inline 保留纯因
        App 同款且实弹稳定。OSError 直接上抛交给 _run_loop 重连链（此时
        连接已死，继续 setup 无意义，fail-visible 由 network 错误日志承载）。"""
        if lane == "setup":
            items = list(self._pending_setup_frames)
            self._pending_setup_frames = []
            for it in items:
                enc = self._codec.enc(it["req"])
                # pkg=0x40 订阅路由（2026-11-10 根因修复：daban 族帧此前漏传 pkg，
                # build_frame 默认 0x30 鉴权通道 + ext 路由头=非法帧，服务器杀连）；
                # plain 项（3101）走 0x30 普通通道（2026-11-18 源码定案，不入注册表）
                seq = next_seq()
                plain = bool(it.get("plain"))
                frame = proto.build_frame(it["cmd"], seq, enc or it["req"], d=0,
                                          encrypted=bool(enc),
                                          pkg=proto.PKG_AUTH if plain else proto.PKG_ROUTE,
                                          ext=b"" if plain else it["ext"])
                self._dbg("C", frame)
                sock.sendall(frame)
                if plain:
                    self._stats["plain_req_sent"] = self._stats.get("plain_req_sent", 0) + 1
                    continue
                self._sub_registry.register(SubEntry(
                    cmd=it["cmd"], req=it["req"], ext=it["ext"], seq=seq,
                    lane="setup", priority=bool(it.get("priority")),
                    sent_at=time.time()))
            return
        if lane == "detail":
            # 2026-11-11 评审 major-2：setup_inline_subs=True 时详情四通道改 setup
            # 内联发送（同 2203/2013 的 zt_reason/theme lane）。「窗口关闭后 0x40→1002」
            # 动机已证伪（真凶=3101 错通道，README §3.7）。OSError 上抛交 _run_loop 重连链。
            for dl, dcmd in self._detail_lane_cmds.items():
                with self._detail_locks[dl]:
                    batch = list(self._pending_detail[dl])
                    self._pending_detail[dl].clear()
                for sid in batch:
                    req = self._detail_req_for(dcmd, sid)
                    enc = self._codec.enc(req)
                    seq = next_seq()
                    dext = self._stock_sub_ext(dcmd)   # per-stock 唯一 subId hint（§12）
                    frame = proto.build_frame(dcmd, seq, enc or req, d=0,
                                              encrypted=bool(enc), pkg=proto.PKG_ROUTE,
                                              ext=dext)
                    self._dbg("C", frame)
                    sock.sendall(frame)
                    self._sub_registry.register(SubEntry(
                        cmd=dcmd, req=req, ext=dext, seq=seq,
                        lane=f"detail:{dl}", key=sid, sent_at=time.time()))
            return
        # 2013 theme lane 不再 setup 内联（2026-12-03 走 B）：在订上限必须在唯一
        # 发送点（_drain_theme_subs 读循环维护 tick）维持，同 2203 决策口径。

    def _drain_setup_subs(self, sock: Any, next_seq: Any) -> None:
        """发送待发 setup 订阅帧（daban 家族 21xx/2103/2112/3004/3101，2026-11-10 重排）。

        历史注：当年「setup 结束后 ~1s 被上游 RST」的误归因已证伪——真凶=队列尾
        3101 错用 0x40 通道（README §3.7，2026-11-18 源码定案）。2026-11-18 拆
        门控：整队一次发完（2026-11-19 裁决 A 后零节流）；sendall 失败 fail-fast 结束会话
        重连重建（拆 _sock_dead）；inline 模式循环期不再静默（新入池成员续发）。
        plain 项（3101）必须透传（独立 review blocker-1：丢键=杀连帧型复活）。"""
        if not self._pending_setup_frames:
            return
        batch = self._pending_setup_frames   # 2026-11-18 拆 8 帧/tick 限流：整队一次发完
        self._pending_setup_frames = []
        items = [{"cmd": it["cmd"], "req": it["req"], "ext": it["ext"],
                  "priority": it.get("priority"),
                  "key": it.get("key"), "lane": it.get("lane"),
                  # 2026-11-18 独立 review blocker-1 修复：plain 必须透传——丢键则
                  # 3101 在非 inline/staged 路径以 0x40+ext 发出，复活 1002 杀连帧型
                  "plain": it.get("plain")} for it in batch]   # m4：保留 key/lane
        try:
            self._drain_send(sock, next_seq, items, "setup")
        except OSError as exc:
            sent = getattr(exc, "sent_count", 0)
            dropped = len(batch) - sent + len(self._pending_setup_frames)
            self._stats["setup_send_drops"] = self._stats.get("setup_send_drops", 0) + dropped
            fail_cmd = items[min(sent, len(items) - 1)]["cmd"] if items else 0
            self._err(f"setup subscribe send failed (cmd={fail_cmd}): {exc} "
                      f"(sent={sent} dropped={dropped}, fail-fast reconnect)")
            self._emit(KplEvent(type="subscribe_send_dropped", ts=time.time(),
                                lane="setup", cmd=fail_cmd,
                                sent=sent, dropped=dropped, session=self._session_no,
                                error=str(exc)))
            raise   # 2026-11-18 拆 _sock_dead：send 失败=连接已死，结束会话重连重建
        # 队深观测随 drain 递减（评审 P2：否则 status 读到的是会话初队深非当前队深）
        self._stats["queued_setup_subs"] = len(self._pending_setup_frames)

    def _stock_sub_ext(self, cmd: int) -> bytes:
        """per-stock 订阅 ext attr2（subId hint）。唯一 hint 模式（KPL_SUB_UNIQUE_ID）
        会话内单调递增，使服务端授予每股独立 subId → 402 可精准退单股（方案 §12）；
        否则沿用 cmd（App w30 同款，多股共享 subId，402 仅全局族可用）。
        仅改 ext hint，帧头 cmd 与 req{stockId} 不变 → 推送按 topic 路由不受影响。"""
        hint = self._next_sub_id_hint() if self._sub_unique_id else cmd
        return bytes([0x02]) + struct.pack(">H", hint)

    def _next_sub_id_hint(self) -> int:
        v = self._sub_id_hint_next
        self._sub_id_hint_next += 1
        if self._sub_id_hint_next > 0x7FFF:   # Short 正域上限（按需模型全日数百帧仍
            # 远不及；耗尽回绕会撞在订 hint → 服务端回声撞 subId，M3 护栏退订静默空转）
            self._sub_id_hint_next = self._SUB_ID_HINT_BASE
        return v

    _ZT_REASON_MAX_TIMEOUTS = 3   # 单股本轮超时次数达此值即停发，待下次重扫

    def _drain_zt_reason_subs(self, sock: Any, next_seq: Any) -> None:
        """2203 单股按需取数（仅会话线程每 tick 调用；App 详情屏生命周期同款：
        订阅 → 快照 → 退订）。在订 ≤ 在订上限；快照到流或超时的股退订后由队首补位。
        退订瞬态积压时不再发新订阅（背压，退订清空即恢复）；402 会话帧预算耗尽即
        清队放行（本会话不再退订，在订面随会话重建归零）；退订关闭时在订无法释放，
        每会话最多发在订上限帧。sendall 失败 fail-visible 后 fail-fast
        结束会话重连（未发股回队首）。"""
        if not self._zt_reason_subs:
            return
        now = time.time()
        if (self._zt_reason_resweep_s > 0
                and now - self._zt_reason_sweep_t0 >= self._zt_reason_resweep_s):
            with self._zt_reason_lock:
                self._zt_reason_done.clear()
                self._zt_reason_fail.clear()
                self._zt_reason_skip.clear()
                self._zt_reason_sweep_t0 = now
            self._stats["zt_reason_resweeps"] = self._stats.get("zt_reason_resweeps", 0) + 1
            self._queue_zt_reason_new(self._pool_stock_ids_today())
        with self._zt_reason_lock:
            timed_out = [sid for sid, t0 in self._zt_reason_inflight.items()
                         if now - t0 > self._zt_reason_timeout_s]
            for sid in timed_out:
                del self._zt_reason_inflight[sid]
                fails = self._zt_reason_fail.get(sid, 0) + 1
                self._zt_reason_fail[sid] = fails
                if fails < self._ZT_REASON_MAX_TIMEOUTS:
                    self._pending_zt_reason.append(sid)
                else:
                    self._zt_reason_skip.add(sid)
        if timed_out:
            self._stats["zt_reason_timeouts"] = (
                self._stats.get("zt_reason_timeouts", 0) + len(timed_out))
            self._emit(KplEvent(type="zt_reasons_status", ts=now,
                                note=f"{len(timed_out)} inflight 2203 subscriptions timed out",
                                stock_ids=timed_out))
        self._sync_zt_reason_unsub()
        blocked = bool(self._pending_unsub) or (
            not self._unsub_enabled
            and len(self._zt_reason_subscribed) >= self._zt_reason_inflight_max)
        if blocked:
            if self._pending_zt_reason:
                self._stats["zt_reason_stalls"] = self._stats.get("zt_reason_stalls", 0) + 1
            return
        with self._zt_reason_lock:
            slots = self._zt_reason_inflight_max - len(self._zt_reason_inflight)
            batch = self._pending_zt_reason[:max(0, slots)]
            del self._pending_zt_reason[:len(batch)]
            for sid in batch:
                self._zt_reason_inflight[sid] = now
                self._zt_reason_subscribed.add(sid)
        if not batch:
            return
        items = [{"cmd": proto.CMD_HQ_REASONS, "req": proto.build_hq_req_pb(sid),
                  "ext": self._stock_sub_ext(proto.CMD_HQ_REASONS), "key": sid} for sid in batch]
        try:
            self._drain_send(sock, next_seq, items, "zt_reason")
        except OSError as exc:
            sent = getattr(exc, "sent_count", 0)
            with self._zt_reason_lock:
                for sid in batch[sent:]:
                    self._zt_reason_inflight.pop(sid, None)
                    self._zt_reason_subscribed.discard(sid)
                self._pending_zt_reason[:0] = batch[sent:]
            dropped = len(batch) - sent
            self._stats["zt_reason_send_drops"] = self._stats.get("zt_reason_send_drops", 0) + dropped
            fail_sid = batch[min(sent, len(batch) - 1)] if batch else ""
            self._err(f"2203 subscribe send failed ({fail_sid}): {exc} "
                      f"(sent={sent} dropped={dropped}, fail-fast reconnect)")
            self._emit(KplEvent(type="subscribe_send_dropped", ts=now,
                                lane="zt_reason", cmd=proto.CMD_HQ_REASONS,
                                sent=sent, dropped=dropped, session=self._session_no,
                                error=str(exc)))
            raise   # send 失败=连接已死，结束会话重连重建
        self._stats["zt_reason_sent"] = self._stats.get("zt_reason_sent", 0) + len(batch)

    def _queue_detail_new(self, stock_ids: List[str]) -> int:
        """四通道新入池成员入队订阅（去重；会话线程 drain 块发）。开关关 → 零动作。

        2026-11-18 用户裁决删每 lane 硬帽：全量新成员入队（超限永不采集=
        数据拒绝，§4.0）；块发后静默 flush 合同不变。"""
        if not self._stock_detail_subs:
            return 0
        queued = 0
        for lane in self._detail_lane_cmds:
            new_ids: List[str] = []
            with self._detail_locks[lane]:
                for sid in stock_ids:
                    sid = str(sid or "").strip()
                    if not sid or sid in self._detail_subscribed[lane]:
                        continue
                    self._detail_subscribed[lane].add(sid)
                    self._pending_detail[lane].append(sid)
                    new_ids.append(sid)
            if new_ids:
                queued += len(new_ids)
                self._emit(KplEvent(type="detail_subs_status", ts=time.time(),
                                    lane=lane, note=f"queued {len(new_ids)} new subscriptions",
                                    stock_ids=new_ids))
        return queued

    def _queue_theme_new(self, stock_ids: List[str]) -> int:
        """涨停池成员入 2013 待取队列（2026-12-03 走 B：与 2203 同款去重，
        已到流/在订/已排队/本轮多次超时的不重复入队）。"""
        if not self._theme_subs:
            return 0
        new_ids: List[str] = []
        with self._theme_lock:
            for sid in stock_ids:
                sid = str(sid or "").strip()
                if (not sid or sid in self._theme_done or sid in self._theme_inflight
                        or sid in self._theme_skip or sid in self._pending_theme):
                    continue
                self._pending_theme.append(sid)
                new_ids.append(sid)
        if new_ids:
            self._emit(KplEvent(type="theme_heat_status", ts=time.time(),
                                note=f"queued {len(new_ids)} new 2013 subscriptions",
                                stock_ids=new_ids))
        return len(new_ids)

    def _drain_theme_subs(self, sock: Any, next_seq: Any) -> None:
        """2013 单股按需取数（2026-12-03 用户裁决走 B；与 _drain_zt_reason_subs
        同构：App 详情屏生命周期同款 订阅 → 快照 → 退订）。在订 ≤ 上限；快照到流
        或超时退订后由队首补位；退订瞬态积压时背压不发新订阅；402 会话帧预算耗尽
        清队放行；退订关闭时每会话最多发在订上限帧。sendall 失败 fail-visible 后
        fail-fast 结束会话重连（未发股回队首）。重扫清空已到流集合捕捉热度演进
        （resweep_s=0 不重扫）。"""
        if not self._theme_subs:
            return
        now = time.time()
        if (self._theme_resweep_s > 0
                and now - self._theme_sweep_t0 >= self._theme_resweep_s):
            with self._theme_lock:
                self._theme_done.clear()
                self._theme_fail.clear()
                self._theme_skip.clear()
                self._theme_sweep_t0 = now
            self._stats["theme_resweeps"] = self._stats.get("theme_resweeps", 0) + 1
            self._queue_theme_new(self._pool_stock_ids_today())
        with self._theme_lock:
            timed_out = [sid for sid, t0 in self._theme_inflight.items()
                         if now - t0 > self._theme_timeout_s]
            for sid in timed_out:
                del self._theme_inflight[sid]
                fails = self._theme_fail.get(sid, 0) + 1
                self._theme_fail[sid] = fails
                if fails < self._ZT_REASON_MAX_TIMEOUTS:
                    self._pending_theme.append(sid)
                else:
                    self._theme_skip.add(sid)
        if timed_out:
            self._stats["theme_timeouts"] = (
                self._stats.get("theme_timeouts", 0) + len(timed_out))
            self._emit(KplEvent(type="theme_heat_status", ts=now,
                                note=f"{len(timed_out)} inflight 2013 subscriptions timed out",
                                stock_ids=timed_out))
        self._sync_theme_unsub()
        blocked = bool(self._pending_unsub) or (
            not self._unsub_enabled
            and len(self._theme_subscribed) >= self._theme_inflight_max)
        if blocked:
            if self._pending_theme:
                self._stats["theme_stalls"] = self._stats.get("theme_stalls", 0) + 1
            return
        with self._theme_lock:
            slots = self._theme_inflight_max - len(self._theme_inflight)
            batch = self._pending_theme[:max(0, slots)]
            del self._pending_theme[:len(batch)]
            for sid in batch:
                self._theme_inflight[sid] = now
                self._theme_subscribed.add(sid)
        if not batch:
            return
        items = [{"cmd": proto.CMD_STOCK_RELATED_THEME, "req": proto.build_hq_req_pb(sid),
                  "ext": self._stock_sub_ext(proto.CMD_STOCK_RELATED_THEME), "key": sid} for sid in batch]
        try:
            self._drain_send(sock, next_seq, items, "theme")
        except OSError as exc:
            sent = getattr(exc, "sent_count", 0)
            with self._theme_lock:
                for sid in batch[sent:]:
                    self._theme_inflight.pop(sid, None)
                    self._theme_subscribed.discard(sid)
                self._pending_theme[:0] = batch[sent:]
            dropped = len(batch) - sent
            self._stats["theme_send_drops"] = self._stats.get("theme_send_drops", 0) + dropped
            fail_sid = batch[min(sent, len(batch) - 1)] if batch else ""
            self._err(f"2013 subscribe send failed ({fail_sid}): {exc} "
                      f"(sent={sent} dropped={dropped}, fail-fast reconnect)")
            self._emit(KplEvent(type="subscribe_send_dropped", ts=now,
                                lane="theme", cmd=proto.CMD_STOCK_RELATED_THEME,
                                sent=sent, dropped=dropped, session=self._session_no,
                                error=str(exc)))
            raise   # send 失败=连接已死，结束会话重连重建
        self._stats["theme_sent"] = self._stats.get("theme_sent", 0) + len(batch)

    def _reset_theme_session(self) -> None:
        """会话开始：服务器订阅随上一会话失效，在订股回队首；已到流股不重订。"""
        with self._theme_lock:
            stale = list(self._theme_inflight)
            self._theme_inflight.clear()
            self._theme_subscribed.clear()
            self._pending_theme = stale + [
                s for s in self._pending_theme if s not in stale]
        if not self._sub_staged:
            self._queue_theme_new(self._pool_stock_ids_today())

    def _on_theme_arrived(self, sid: str) -> None:
        """在订股 2013 快照到流：释放在订位并记完成（跨会话不重订，重扫时清空）。"""
        with self._theme_lock:
            if sid not in self._theme_inflight:
                return
            del self._theme_inflight[sid]
            self._theme_done[sid] = time.time()
            self._theme_fail.pop(sid, None)
            self._stats["theme_arrived"] = self._stats.get("theme_arrived", 0) + 1

    def _sync_theme_unsub(self) -> None:
        """已不在订的 2013 条目入 402 退订队（App 详情屏 onPause 同款）。"""
        if not self._unsub_enabled:
            return
        with self._theme_lock:
            keep = set(self._theme_inflight)
        cands = self._sub_registry.unsub_candidates(
            "theme", proto.CMD_STOCK_RELATED_THEME, keep)
        for e in cands:
            if e.sub_id not in self._pending_unsub:
                self._pending_unsub.append(e.sub_id)
        self._sub_registry.mark_unsub_sent(cands)

    def _theme_face(self) -> Dict[str, Any]:
        """2013 单股按需订阅面观测（尽力快照，供 status 跨线程读）。"""
        with self._theme_lock:
            inflight, queued = len(self._theme_inflight), len(self._pending_theme)
            done = len(self._theme_done)
            sweep_age = time.time() - self._theme_sweep_t0
        return {
            "inflight_max": self._theme_inflight_max,
            "timeout_s": self._theme_timeout_s,
            "resweep_s": self._theme_resweep_s,
            "inflight": inflight, "queued": queued, "done_n": done,
            "sweep_age_s": round(sweep_age, 1),
            "sent": self._stats.get("theme_sent", 0),
            "arrived": self._stats.get("theme_arrived", 0),
            "timeouts": self._stats.get("theme_timeouts", 0),
            "stalls": self._stats.get("theme_stalls", 0),
            "resweeps": self._stats.get("theme_resweeps", 0),
            "stale_page_skips": self._stats.get("theme_stale_page_skips", 0),
        }

    # 详情四通道发送语义（2026-11-11 探针 K1/K3/I1 定案）：服务器对 detail 订阅的
    # 响应是「静默期 flush」——订阅帧连续发送期间零响应，发送停止后 <1s 内全量
    # 批回（K1：10 帧块停发后 0.3s 即回 19 帧；K3：124 帧连发 50s 后 0.1s 内
    # 批回 142 帧）。因此 drain 整队列块发（一次调用发完 pending，随后读循环
    # 自然静默 → flush）。2026-11-18 用户裁决删每 lane 15 只硬帽：超限成员
    # 永不采集=数据拒绝（§4.0）；全量入队，块长由池深决定（跨会话续发自愈）。

    @staticmethod
    def _detail_req_for(cmd: int, sid: str) -> bytes:
        """详情四通道订阅 Req 构造（drain/inline flush 共用单一实现）。"""
        if cmd == proto.CMD_STOCK_ZT_BIG_ORDER:
            return proto.build_stock_zt_big_order_req_pb(sid, 0, 0)
        if cmd == proto.CMD_ABNORMAL_PRICE:
            return proto.build_abnormal_price_req_pb(sid)
        return proto.build_hq_req_pb(sid)   # 2010/2202 同 Hq.HQReq{f1 stockId}

    def _drain_detail_subs(self, sock: Any, next_seq: Any) -> None:
        """发送待订阅详情四通道帧。2026-11-11 块发语义（探针 K1/K3/I1 定案的静默期
        flush 合同）：一次调用发完整个 pending 队列（块），随后读循环不再发 detail
        帧（新入池成员的小块同理）→ 服务器静默期触发全量批回（块尾停顿已随
        2026-11-19 裁决 A 拆除，块后静默由读循环 recv 自然形成，flush 合同不变）。与 _drain_zt_reason_subs
        send 失败 fail-fast 结束会话重连，下一会话 6g 全量补订自愈。
        setup_inline_subs=True 时 setup 队列已由 6h _flush_pending_inline 内联
        发完；循环期新入池成员仍由本函数续发（2026-11-18 拆 inline 循环期静默，
        App 屏 onResume 随时可发订阅）。"""
        if not self._stock_detail_subs:
            return
        for lane, cmd in self._detail_lane_cmds.items():
            with self._detail_locks[lane]:
                batch = list(self._pending_detail[lane])
                self._pending_detail[lane] = []
            items = [{"cmd": cmd, "req": self._detail_req_for(cmd, sid),
                      "ext": self._stock_sub_ext(cmd), "key": sid} for sid in batch]
            try:
                self._drain_send(sock, next_seq, items, f"detail:{lane}")
            except OSError as exc:
                sent = getattr(exc, "sent_count", 0)
                rest = batch[sent:]
                with self._detail_locks[lane]:
                    self._pending_detail[lane][:0] = rest
                self._stats["detail_send_drops"] = \
                    self._stats.get("detail_send_drops", 0) + len(rest)
                fail_sid = batch[min(sent, len(batch) - 1)] if batch else ""
                self._err(f"detail {lane} subscribe send failed ({fail_sid}): {exc} "
                          f"(sent={sent} dropped={len(rest)}, fail-fast reconnect)")
                self._emit(KplEvent(type="subscribe_send_dropped", ts=time.time(),
                                    lane=lane, cmd=cmd, sent=sent,
                                    dropped=len(rest), session=self._session_no,
                                    error=str(exc)))
                raise   # 2026-11-18 拆 _sock_dead：send 失败=结束会话重连重建

    def get_lhb_realtime(self) -> Dict[str, Any]:
        """3004/3101 RealtimeLHB 快照读口（task-4）：空帧抑制后最新非空帧。

        fail-visible：无快照（未开 lhb_realtime/未收到帧）返回结构化降级载荷。
        """
        snap = self._lhb_realtime_snap
        if not snap:
            return {"ok": False, "degraded": True, "reason": "no_lhb_realtime_snapshot",
                    "note": f"尚无 3004 快照（lhb_realtime={'on' if self._lhb_realtime else 'off'}）",
                    "running": self.is_running()}
        return {"ok": True, **snap}

    _CHUNK = 200  # 3001 单请求 id 上限（实测 241 可、784 → ErrResp 1106 连接错误）

    @staticmethod
    def _chunks(lst: List[str], size: Optional[int] = None):
        size = size or KplCollectorService._CHUNK
        for i in range(0, len(lst), size):
            yield lst[i:i + size]

    def _resplit(self) -> None:
        """按优先块/普通块切分订阅清单（订阅帧与保活轮询都按块发）。"""
        prio_set = set(self._sub_prio_all)
        self._sub_prio = list(self._chunks([i for i in self._stock_ids if i in prio_set]))
        self._sub_rest = list(self._chunks([i for i in self._stock_ids if i not in prio_set]))
        if not self._sub_prio:   # 无优先块时全部视为优先（保持旧行为：一清单轮询）
            self._sub_prio = list(self._chunks(list(self._stock_ids)))
            self._sub_rest = []

    def set_subscriptions(self, stock_ids: List[str], priority_ids: Optional[List[str]] = None,
                          merge: bool = False,
                          window: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
        """动态更新订阅清单（下一个 3001 构造即生效，轮询间隔 ~2s）。

        priority_ids：优先块（顶级板块等高频行情），轮询时与普通块交替发——
        单请求 id 数超 ~241 会被服务器 1106 拒绝（2026-10-27 实测），故分块。
        merge=True（2026-11-11 行业页签补引导）：与现有清单求并（保序去重）而非替换——
        多页签共享订阅面，替换语义会抹掉别页已订个股；默认 False 保持旧合同。
        fail-visible：空清单拒绝（保留现有订阅），变更结构化返回供调用方透出。
        """
        ids = [str(s).strip() for s in (stock_ids or []) if str(s).strip()]
        if not ids:
            return {"ok": False, "reason": "empty stock_ids rejected", "count": len(self._stock_ids)}
        prio = [str(s).strip() for s in (priority_ids or []) if str(s).strip()]
        if merge:
            old = list(self._stock_ids)
            old_set = set(old)
            ids = old + [i for i in ids if i not in old_set]
            old_prio = list(self._sub_prio_all)
            old_prio_set = set(old_prio)
            prio = old_prio + [p for p in prio if p not in old_prio_set]
        self._stock_ids = ids
        self._sub_prio_all = prio
        # §3.14 (d)：可见窗（start/count/sort）；count 帽 200=面预算（红线 10）；
        # 无窗字段=全量推（旧合同）；非法结构化拒（fail-visible 不猜不补）
        if window is not None:
            try:
                w = (int(window.get("start", 0)), int(window.get("count", 0)),
                     int(window.get("sort", 2)))
            except (TypeError, ValueError):
                return {"ok": False, "reason": "window fields must be int",
                        "count": len(self._stock_ids)}
            if w[0] < 0 or not 1 <= w[1] <= 200:
                return {"ok": False, "reason": "window count must be 1..200 (surface budget)",
                        "count": len(self._stock_ids)}
            self._group_window = w
        else:
            self._group_window = None
        self._resplit()
        self._shrink_list_face(ids)   # §3.14 (d)：旧面 chunk 402 缩面（跨批累加防漏）
        self._queue_group_face_change()   # §3.13 事件驱动：面变更即入队 3001/3006
        self._sub_source = "dynamic"
        return {"ok": True, "count": len(self._stock_ids),
                "chunks": len(self._sub_prio) + len(self._sub_rest),
                "running": self.is_running()}

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def set_plate_subscription(self, plate_id: str, sort_type: Optional[int] = None,
                               quota_type: Optional[int] = None,
                               plate_name: Optional[str] = None) -> Dict[str, Any]:
        """设置 2501 板块股票池订阅面（浏览器当前选中板块，单值；空串=清面停订）。

        quota_type / sort_type：2501 排序列与方向（App 点表头 quotaType=该列
        serverType、sortType=升降序；None=维持现值）。plate_name：板块名（前端
        传入，供身位前缀的归属截断判据；None/空=不截断）。换板块=同 subId(2501) 换 req 重发（3001 换面同款，不 402）；帧入
        _pending_setup_frames 由读循环续发；面未变不重发（3s 周期重请求另行
        自愈）。fail-visible：非 6 位数字板块 id 结构化拒绝，保留现有面。
        """
        pid = str(plate_id or "").strip()
        if pid and not (len(pid) == 6 and pid.isdigit()):
            return {"ok": False, "reason": "invalid plate_id (expect 6-digit)",
                    "plate_id": pid, "face": self._plate_face}
        if plate_name is not None:
            self._plate_name = str(plate_name).strip()[:40]
        for name, val in (("sort_type", sort_type), ("quota_type", quota_type)):
            if val is None:
                continue
            try:
                iv = int(val)
            except (TypeError, ValueError):
                return {"ok": False, "reason": f"{name} 须为整数", "plate_id": pid}
            if not 0 <= iv <= 64:
                return {"ok": False, "reason": f"{name} 越界(0..64)", name: iv}
            setattr(self, "_plate_" + name, iv)
        prev_face = self._plate_face
        changed = (pid or None) != prev_face
        if changed:
            self._plate_refresh_cursor = 0   # 换板块从首页重扫
        self._plate_face = pid or None
        queued = False
        if self._plate_face and (changed or self._plate_last_face_sig != self._face_sig()):
            self._plate_last_face_sig = self._face_sig()
            queued = self._queue_plate_face(force=True)
        return {"ok": True, "plate_id": self._plate_face, "queued": queued,
                "sort_type": self._plate_sort_type,
                "quota_type": self._plate_quota_type,
                "plate_name": self._plate_name,
                "running": self.is_running(),
                "snapshot": bool(self._plate_stocks_snap.get(self._plate_face or ""))}

    def _face_sig(self) -> tuple:
        return (self._plate_face, self._plate_quota_type, self._plate_sort_type,
                self._plate_name)

    def _queue_plate_face(self, force: bool = False, start: int = 0) -> bool:
        """2501 订阅帧入队（返回是否实际入队）；force=True 跳过会话内去重。

        已发标记在入队时置位：发送失败走 fail-fast 重连重建，会话重建钩子会
        复位标记并重发，不存在「标记已发但帧丢了」的静默缺口。
        count=页大小 200（采集放宽，同 2112/3004 先例）；池全量>页大小时由
        3s 重请求按 start 轮转扫页（快照读口按页合并，页覆盖状态透出）。
        """
        pid = self._plate_face
        if not pid:
            return False
        if not force and self._plate_face_sent == (pid, start):
            return False
        self._pending_setup_frames.append({
            "cmd": proto.CMD_PLATE_STOCK_QUOTAS,
            "req": proto.build_plate_stock_quotas_req_pb(
                pid, quota_type=self._plate_quota_type, sort_type=self._plate_sort_type,
                start=start,
                count=self._plate_page_size),
            "ext": bytes([0x02]) + struct.pack(">H", proto.CMD_PLATE_STOCK_QUOTAS),
            "key": f"plate{pid}:{start}", "lane": "plate_stocks"})
        self._plate_face_sent = (pid, start)
        self._plate_last_refresh = time.time()   # 刷新门锚定订阅时刻（订阅→+3s→重请求）
        return True

    def _drain_plate_refresh(self, now: float) -> None:
        """2501 面在位时每 3s 重请求一页（App BaseTimerTaskFragment 页可见重请求
        同款自愈 + daban §3.13 轮转语义）：游标按 min(total,前300帽)/页大小 周期
        扫页；total 未知的首轮按帽算页数。仅入队，发送由本 tick 后续的
        _drain_setup_subs 统一出口完成。"""
        if not self._plate_face:
            return
        if now - self._plate_last_refresh < self._plate_refresh_s:
            return
        self._plate_last_refresh = now
        total = int((self._plate_stocks_snap.get(self._plate_face) or {}).get("total") or 0)
        n_total = min(total, self._plate_cap) if total else self._plate_cap
        n_pages = max(1, math.ceil(n_total / self._plate_page_size))
        self._plate_refresh_cursor = (self._plate_refresh_cursor + 1) % n_pages
        self._queue_plate_face(force=True,
                               start=self._plate_refresh_cursor * self._plate_page_size)

    def _plate_stocks_merged(self, pid: str) -> Optional[Dict[str, Any]]:
        """页合并视图：按 start 升序拼接各页 items，按 stock_id 去重（服务端排序
        窗口随行情漂移，页间行移动会产生跨页重复，同码保留首见），前 300 帽截断；
        页覆盖元数据透出（pages_seen/pages_expected——fail-visible：扫页未完时
        不伪装全量；total=池真实规模，与 items 差值=帽截断，不伪装全池）。"""
        snap = self._plate_stocks_snap.get(pid)
        if not snap:
            return None
        total = int(snap.get("total") or 0)
        pages: Dict[int, List[Dict[str, Any]]] = snap.get("pages") or {}
        starts = sorted(pages)
        items: List[Dict[str, Any]] = []
        board: List[Tuple[str, str, int]] = []
        tags: set = set()
        seen: set = set()
        for st in starts:
            page_idx = (snap.get("indexes") or {}).get(st) or []
            for j, it in enumerate(pages[st]):
                sid = str(it.get("stock_id") or "").strip()
                if not sid or sid in seen:
                    continue
                seen.add(sid)
                items.append(it)
                q19 = (it.get("quotas") or []) + [""] * 31
                board.append((sid, str(q19[18] or ""),
                              int(page_idx[j]) if j < len(page_idx) else j))
                for tok in str(q19[30] or "").split("、"):
                    tok = tok.strip()
                    if tok:
                        tags.add(tok)
                if len(items) >= self._plate_cap:
                    break
            if len(items) >= self._plate_cap:
                break
        return {"plate_id": pid, "total": total, "state": snap.get("state"),
                "days": snap.get("days") or [],
                "items": items, "cap": self._plate_cap,
                "indexes": {str(k): v for k, v in (snap.get("indexes") or {}).items()},
                "top_stock_ids": snap.get("top_stock_ids") or [],
                "index_names": snap.get("index_names") or [],
                "extra_fields": snap.get("extra_fields") or {},
                "zt_map": self.zt_stock_map(),
                "zt_rank": self._plate_zt_rank(board, tags),
                "pages_seen": starts, "pages_expected": max(1, math.ceil(min(total, self._plate_cap) / self._plate_page_size)) if total else None,
                "ts": snap.get("ts"), "page_size": self._plate_page_size}

    def _plate_zt_rank(self, rows: List[Tuple[str, str, int]],
                       tags: Optional[set] = None) -> Dict[str, int]:
        """板块内身位（龙一、龙二…）＝池按涨幅列序的前缀行位次，截至第一只
        「当日涨停状态但涨停原因不属于本板块」的股。归属匹配词=板块名（去
        「概念」后缀）∪ 池帧子题材标签；原因缺位（未封股无 2203 推送）视为
        匹配。未传板块名时退化为曾封/当日状态股编号（无法判归属不截断）。"""
        if self._plate_quota_type != 6 or self._plate_sort_type != 1:
            return {}
        zt = self.zt_stock_map()
        name = (self._plate_name or "").strip()
        kws: set = set(tags or set())
        if name:
            kws.add(name)
            if name.endswith("概念"):
                kws.add(name[:-2])

        def reason_of(sid: str) -> str:
            # 2203 全文优先（2103 行内 zt_reason 为短标签，如首开=「地产链」，
            # 会误判截断；2203=「房地产+宇树机器人」）
            return (str(self._zt_reason_snap.get(sid, {}).get("zt") or "")
                    or str(zt.get(sid, {}).get("zt_reason") or ""))

        def foreign(sid: str) -> bool:
            r = reason_of(sid)
            return bool(r) and not any(k and k in r for k in kws)

        out: Dict[str, int] = {}
        for sid, state, pos in rows:
            if name and _ZT_STATE_TODAY.fullmatch(state or "") and foreign(sid):
                break
            if name or sid in zt or _ZT_STATE_TODAY.fullmatch(state or ""):
                out[sid] = pos + 1
        return out

    def zt_counts_by_plate(self) -> Dict[str, Any]:
        """板块涨停家数（当日曾封口径，App「涨停」列同源）：
        涨停池 pid=1 ∪ 炸板池 pid=2 当日成员并集 → 归属=quotas[21] plate_id，
        炸板掉池股（pid2 上游清空归属）用当日曾封留存表兑底（_pool_seen_plate，
        pid=1 帧内见到即留存，掉池不删）。无归属不计缺位不伪造；行业板块（881）
        无池归属 → 自然缺位。当前订阅板块（2501 涨幅列序在位时）改用池内
        当日涨停状态计数（wzlinker 同口径实证：机器人概念 26 逐位吻合）；
        池帧未到流时回退 2103 归属口径。"""
        seen: set = set()
        counts: Dict[str, int] = {}
        date = datetime.datetime.now(TZ_SHANGHAI).strftime("%Y-%m-%d")
        seen_map = self._pool_seen_plate or {}
        for pid_page in (self._daban_lists.get(1) or {}), (self._daban_lists.get(2) or {}):
            for page in pid_page.values():
                d = str(page.get("date") or "").strip()
                if d and d != date:
                    continue   # 跨日残留页不计入今日家数
                for it in page.get("items") or []:
                    sid = str(it.get("stock_id") or "").strip()
                    if not sid or sid in seen:
                        continue
                    seen.add(sid)
                    pl = (str(it.get("plate_id") or "").strip()
                          or str(seen_map.get("map", {}).get(sid) or "").strip())
                    if pl:
                        counts[pl] = counts.get(pl, 0) + 1
        face = self._plate_face
        if (face and self._plate_quota_type == 6 and self._plate_sort_type == 1
                and face in self._plate_stocks_snap):
            merged = self._plate_stocks_merged(face)
            n = sum(1 for it in (merged or {}).get("items") or []
                    if _ZT_STATE_TODAY.fullmatch(str(((it.get("quotas") or []) + [""] * 19)[18]) or ""))
            if n or (merged or {}).get("items"):
                counts[face] = n   # 池在位才覆盖；空帧（重建窗口）保持 2103 口径
        return {"date": date, "stocks": len(seen), "counts": counts}


    def zt_stock_map(self) -> Dict[str, Dict[str, Any]]:
        """当日打板池行 map（stock_id → 涨停时间/收盘封单/连板态，2103 pid1∪pid2）。
        供板块股票池列表 join（2501 quotas 无封单/涨停时间行级字段，App 池列表
        同样以打板池行补齐这两列）；行缺字段如实缺位不伪装。"""
        out: Dict[str, Dict[str, Any]] = {}
        for pid_page in (self._daban_lists.get(1) or {}), (self._daban_lists.get(2) or {}):
            for page in pid_page.values():
                for it in page.get("items") or []:
                    sid = str(it.get("stock_id") or "").strip()
                    if not sid or sid in out:
                        continue
                    zt = it.get("zt_time")
                    tur = it.get("zt_tur")
                    state = str(it.get("state") or "").strip()
                    row: Dict[str, Any] = {}
                    if zt not in (None, ""):
                        row["zt_time"] = zt
                    if tur not in (None, ""):
                        row["zt_tur"] = tur
                    if state:
                        row["state"] = state
                    if it.get("zt_reason") not in (None, ""):
                        row["zt_reason"] = it["zt_reason"]
                    for k in ("name", "price", "pct", "amount", "main_net",
                              "turnover_rate", "volume_ratio"):
                        if it.get(k) not in (None, ""):
                            row[k] = it[k]
                    if row:
                        out[sid] = row
        return out

    def plate_stocks_snapshot(self, plate_id: str) -> Dict[str, Any]:
        """2501 板块股票池快照读口（fail-visible：无帧时结构化缺位，不伪装空名单；
        扫页未完时 pages_seen/pages_expected 如实透出）。"""
        pid = str(plate_id or "").strip()
        merged = self._plate_stocks_merged(pid)
        if not merged:
            return {"ok": False, "degraded": True, "reason": "no_plate_stocks_frame",
                    "plate_id": pid, "face": self._plate_face,
                    "note": "该板块尚无 2501 帧（订阅未生效/未到流），缺位如实透出"}
        return {"ok": True, **self._json_safe(merged)}

    def status(self) -> Dict[str, Any]:
        return {
            "status": self._status,
            "last_error": self._last_error,
            "sessions": self._stats["sessions"],
            "pushes": self._stats["pushes"],
            "errors": self._stats["errors"],
            "zt_reasons": len(self._zt_reason_snap),
            "theme_heat": len(self._theme_snap),
            "zt_reasons_subscribed": len(self._zt_reason_subscribed),
            "zt_reason_face": self._zt_reason_face(),
            "theme_face": self._theme_face(),
            # 开关位观测（2026-11-11 ④）：详情四通道订阅是否开启 + 各 lane 待发/已订计数
            "stock_detail_subs": self._stock_detail_subs,
            "stock_detail_pending": {lane: len(self._pending_detail[lane])
                                     for lane in self._detail_lane_cmds},
            "stock_detail_subscribed": {lane: len(self._detail_subscribed[lane])
                                        for lane in self._detail_lane_cmds},
            "stock_detail_snaps": {lane: len(self._detail_snaps[lane])
                                   for lane in self._detail_snaps},
            # 订阅注册表/211 批量/402 退订观测（2026-11-17 P0-P3，fail-visible）
            "sub_registry": self._sub_registry.stats(),
            "sub_registry_enabled": self._sub_registry_enabled,
            "sub_batch_mode": self._sub_batch_mode,
            "sub_batch_active": self._sub_batch_active(),
            "batch_frames_sent": self._stats.get("batch_frames_sent", 0),
            "batch_fallback_n": self._stats.get("batch_fallback_n", 0),
            "unsub_enabled": self._unsub_enabled,
            "unsub_sent_n": self._stats.get("unsub_sent_n", 0),
            "unsub_budget_exhausted_n": self._stats.get("unsub_budget_exhausted_n", 0),
            "unsub_budget_dropped_n": self._stats.get("unsub_budget_dropped_n", 0),
            # §3.15 (i) 护栏重建观测（fail-visible）
            "session_rebuild_n": self._stats.get("session_rebuild_n", 0),
            "push_union_size": len(self._push_union),
            "push_distinct_rate": len(self._union_new_ts),
            "group_face_size": len(self._stock_ids),
            "plate_face": self._plate_face,
            "plate_sort_type": self._plate_sort_type,
            "plate_quota_type": self._plate_quota_type,
            "plate_stocks_snaps": {pid: len((self._plate_stocks_merged(pid) or {}).get("items") or [])
                                    for pid in self._plate_stocks_snap},
            "zt_counts_plates": len(self.zt_counts_by_plate().get("counts") or {}),
            "rebuild_inflight": self._rebuild_inflight,
            "unsub_pending_n": len(self._pending_unsub),
            "ka_mode": self._ka_mode,
            "sub_unique_id": self._sub_unique_id,
            # 分波订阅观测（2026-11-17 iso1 体积阈值定案；KPL_SUB_STAGED 默认关）
            "sub_staged": self._sub_staged,
            "staged_pending_n": sum(len(w.get("frames") or []) for w in self._staged_waves)
                                + sum(w.get("remaining") or 0 for w in self._staged_waves
                                      if w.get("kind") == "perstock"),
            "staged_released_n": self._stats.get("staged_released_n", 0),
            "staged_dropped_n": self._stats.get("staged_dropped_n", 0),
            "staged_pool_cursor": self._staged_pool_cursor,
            "staged_funnel_batches": self._stats.get("staged_funnel_batches", 0),
            # 订阅构成观测（2026-11-11 行业页签空态排查）：hy=881 行业板块数，
            # 页面引导/补引导是否落地一眼可核（fail-visible，不藏状态）
            "subscriptions": {
                "count": len(self._stock_ids),
                "source": self._sub_source,
                "priority": len(self._sub_prio_all),
                "hy": sum(1 for i in self._stock_ids if len(i) == 6 and i.startswith("881")),
                "sectors": sum(1 for i in self._stock_ids
                               if len(i) == 6 and i.startswith("8") and not i.startswith("881")),
                "stocks": sum(1 for i in self._stock_ids
                              if not (len(i) == 6 and i.startswith("8"))),
                "chunks": len(self._sub_prio) + len(self._sub_rest),
            },
            # pid8 3s 重请求 lane 观测（2026-11-19 密度修复，fail-visible）
            "daban_refresh": self._daban_refresh_status(),
            "pending_group_frames": len(self._pending_group_frames),
            "group_window": list(self._group_window) if self._group_window else None,
            "corpus_persist": dict(self._corpus_persist_stats),
            "anti_cheat_rounds": self._stats.get("anti_cheat_rounds", 0),
            # 会话寿命观测（2026-11-09 抖动根因修复验证）：setup=连接到订阅完成耗时，
            # session=单会话存活时长；§3.4 时长档对照（拟人档 15-25s / adb 档 75-160s）
            "last_setup_s": self._stats.get("last_setup_s", 0.0),
            "last_session_s": self._stats.get("last_session_s", 0.0),
            # 重连螺旋防线观测（2026-11-10）：连续短命会话退避秒数 + 当前连击数
            "reconnect_backoff_s": self._stats.get("reconnect_backoff_s"),
            "retry_fail_count": self._retry_fail_count,
            # App 忠实移植观测（§15）：服务端断连计数 + 本次退避决策依据死因
            "server_disconnect_count": self._server_disconnect_count,
            "last_backoff_cause": self._stats.get("last_backoff_cause"),
            # 死因分类观测：爆发指纹 RST(10054) vs ErrResp 杀连 vs 干净 EOF；退避决策底座
            "last_death_cause": self._last_death_cause,
            "death_cause_counts": dict(self._death_cause_counts),
            "last_session_err_code": self._session_err_code,
            "last_err_resp": self._stats.get("last_err_resp"),
            "sent_cmd_log": list(self._sent_cmd_log[-12:]),
            # 交易时段门控观测（2026-11-11）：当前是否在交易窗口 + 是否启用门控
            "trading_session": (self._in_trading_session()
                                if self._enforce_trading_hours else True),
            "enforce_trading_hours": self._enforce_trading_hours,
            # 门控运行时合同：开关/窗口/周末/盘中判定单一出口
            "trading_gate": self.trading_gate_status(),
            "uptime_s": round(time.time() - self._stats["started_at"], 1)
            if self._stats["started_at"]
            else 0,
            "running": self.is_running(),
        }

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=1000)
        with self._subs_lock:
            self._subs.append(q)
            # 新订阅者先回放最近历史（fail-visible：不丢已发生的事件）
            for ev in list(self._history):
                try:
                    q.put_nowait(ev)
                except queue.Full:
                    break
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._subs_lock:
            if q in self._subs:
                self._subs.remove(q)

    def subscriber_count(self) -> int:
        """当前事件订阅者数（ws 客户端）；0 = 无浏览器在听（回落判据）。"""
        with self._subs_lock:
            return len(self._subs)

    def reset_subscriptions_to_default(self) -> Dict[str, Any]:
        """行情订阅面回落默认（2026-11-18 用户裁决，App 同款离屏生命周期）。

        根因：relay 页 merge 进来的板块/个股 id 只进不出，浏览器关闭后仍每会话
        全量重发（852 id×2cmd），构成 rst_10054 残余超支。浏览器 ws 全断开时由
        serve 层调用本方法；页面重开时自会重新 POST。默认面=构造参数（3 id）。
        fail-visible：结构化返回变更前后，不掭不假。
        """
        with self._subs_lock:
            before = {"count": len(self._stock_ids), "prio": len(self._sub_prio_all)}
            self._stock_ids = list(self._default_stock_ids)
            self._sub_prio_all = []
            self._group_window = None   # §3.14 (d)：离屏回落默认面=全量推旧合同
            self._resplit()
            self._shrink_list_face(self._stock_ids)   # (d)：离屏缩面（App onPause 402）
            self._queue_group_face_change()   # 默认面事件驱动重发（防累加残留）
            self._sub_source = "default"
            after = {"count": len(self._stock_ids), "prio": 0}
        return {"ok": True, "before": before, "after": after,
                "default_ids": list(self._default_stock_ids)}

    # ---- 内部 ----

    @staticmethod
    def _json_safe(value: Any) -> Any:
        if isinstance(value, bytes):
            return value.hex()
        if isinstance(value, dict):
            return {k: KplCollectorService._json_safe(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [KplCollectorService._json_safe(v) for v in value]
        return value

    def _emit(self, event: KplEvent) -> None:
        event = KplCollectorService._json_safe(dict(event))
        self._history.append(event)
        with self._subs_lock:
            dead = []
            for q in self._subs:
                try:
                    q.put_nowait(event)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                # 溢出移除前先尽力塞一条降级事件，避免前端连接看似健康但数据已停
                try:
                    q.put_nowait({"type": "error", "ts": time.time(),
                                  "msg": "subscriber queue overflow, re-subscribe required"})
                except queue.Full:
                    pass
                self._subs.remove(q)

    def _note_push_ids(self, quotes: Dict[str, Any]) -> None:
        """§3.15 (i)：会话级 push union 观测（首见 id 记时供 rate 触发）。"""
        for it in quotes.get("items") or []:
            sid = str((it or {}).get("stock_id") or "")
            if sid and sid not in self._push_union:
                self._push_union.add(sid)
                self._union_new_ts.append(time.time())

    def _reset_push_union(self) -> None:
        self._push_union = set()
        self._union_new_ts = deque()
        self._rebuild_inflight = False

    def _rebuild_check(self, now: float) -> bool:
        """§3.15 (i) 护栏：union > k×face 或 新 id rate > 预算 才重建；
        冷却 ≥cooldown 单飞不重入；重建后 union 归零=自然迟滞。滚动只在
        超阈时兑现（面变更本身不触发重建）。"""
        if not self._rebuild_enabled or self._rebuild_inflight:
            return False
        if now - self._last_rebuild_ts < self._rebuild_cooldown_s:
            return False
        while self._union_new_ts and now - self._union_new_ts[0] > 60.0:
            self._union_new_ts.popleft()
        face = len(self._stock_ids) or 1
        if len(self._push_union) > self._rebuild_union_k * face:
            return True
        return len(self._union_new_ts) > self._rebuild_rate_budget

    def _classify_death_cause(self, exc: Optional[BaseException]) -> str:
        """会话死因分类（2026-11-17 纯观测，零行为变更）。

        区分爆发指纹 RST(10054) / ErrResp 杀连(1106/1002/2008) / 干净 EOF /
        网络/auth/反作弊失败，供隔离探针（README §3.4 爆发指纹议题）与**死因感知
        退避**（§14，App ReconnectManager 对齐）提供实证底座。

        判据优先级：异常类型/winerror → 本会话 ErrResp code →
        setup 早退 → 干净 EOF。（drain send 失败已改 fail-fast 上抛，走异常分类。）10054=服务器 RST；1106/1002=ErrResp 杀连；2008=明文
        211 lethal；eof_clean=无错误码服务器关连（干净轮换）。历史注：「爆发指纹主导」
        归因已证伪（10054=3001 跑步机超支、1002=3101 错通道，README §3.7）。
        """
        if exc is not None:
            winerr = getattr(exc, "winerror", None)
            if isinstance(exc, ConnectionResetError) or winerr == 10054:
                return "rst_10054"
            if winerr == 10053:
                return "abort_10053"
            if isinstance(exc, SignSvcError):
                return "signsvc"
            if isinstance(exc, AntiCheatError):
                return "anti_cheat"
            if isinstance(exc, SessionRebuildRequested):
                return "rebuild"   # §3.15 (i) 主动护栏重建（非故障，观测独立）
            if isinstance(exc, socket.timeout):
                return "timeout"
            return f"network:{type(exc).__name__}"
        # 无异常 = _session 正常 return（服务器关连 / setup 早退 / ErrResp 后关连）
        code = self._session_err_code
        if code is not None:
            return f"errresp_{code}"
        if not self._session_streaming:
            return "setup_fail"
        return "eof_clean"

    @staticmethod
    def _is_server_reject(cause: str) -> bool:
        """服务端拒绝类死因（App f6127a==20 「服务器主动断开」）：风控 RST/ErrResp 杀连。
        这类退避走 App r()：base 3s + 螺旋，连续 >3 降级 60s。"""
        return cause == "rst_10054" or cause.startswith("errresp_")

    def _err(self, msg: str, **extra: Any) -> None:
        self._last_error = msg
        self._stats["errors"] += 1
        self._emit(KplEvent(type="error", ts=time.time(), msg=msg, **extra))

    def _tls_connect(self) -> Optional[ssl.SSLSocket]:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        try:
            ctx.set_ciphers("ECDHE-RSA-AES128-GCM-SHA256")
        except Exception:
            pass
        # 客户端证书：服务器要求 mTLS（缺证书 → sslv3 alert handshake failure）
        cert = Path(os.environ.get(
            "KPL_CLIENT_CERT", r"D:/dragon-board/.tmp_review/client_cert.pem"))
        key = Path(os.environ.get(
            "KPL_CLIENT_KEY", r"D:/dragon-board/.tmp_review/client_key.pem"))
        if cert.exists() and key.exists():
            ctx.load_cert_chain(str(cert), str(key))
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        raw = socket.create_connection((self._host, self._port), timeout=15)
        return ctx.wrap_socket(raw, server_hostname=TLS_SNI)

    def _read_frame(self, sock: ssl.SSLSocket) -> Optional[Dict[str, Any]]:
        """帧对齐读：超时可能发生在帧中途（头已读、体未齐）——无缓冲恢复会让流
        错位（后续帧长解析成天文数字，"frame too large" 的根因），必须把残帧状态
        存在 self._rx 里跨超时续读。对端关闭返回 None；帧长护栏异常照抛。"""
        buf = self._rx
        while True:
            if len(buf) >= 5:
                pkg = buf[0]
                ln = int.from_bytes(buf[1:5], "big")
                if ln > 8 * 1024 * 1024:
                    raise proto.FrameDecodeError(f"frame too large: {ln}B")
                if len(buf) >= 5 + ln:
                    frame = bytes(buf[:5 + ln])
                    del buf[:5 + ln]
                    if os.environ.get("KPL_DEBUG"):
                        with open(os.environ["KPL_DEBUG"], "a") as f:
                            f.write(f"S {int(time.time())} {frame.hex()}" + '\n')
                    return proto.parse_incoming(frame)
            c = sock.recv(65536)
            if not c:
                return None
            buf.extend(c)

    def _read_frame_tolerant(self, sock, deadline: float):
        """读帧容忍 socket.timeout：握手期服务器静默数秒属正常，超时继续等至 deadline。

        返回：帧 / None（对端关闭）/ "timeout"（deadline 到，由调用方走超时错误路径）。
        """
        while time.time() < deadline:
            try:
                return self._read_frame(sock)
            except socket.timeout:
                continue
        return "timeout"

    def _in_trading_session(self, ts: Optional[float] = None) -> bool:
        """A 股交易时段判断（2026-11-11 交易时段门控）。

        窗口：09:00-11:30、13:00-15:35（2026-11-17 用户裁决 09:15→09:00：序列
        首帧基线须覆盖 09:15:00 竞价起点——09:15 建连+订阅爆发时序使首 tick 恒晚
        ~1min，涨停开盘股拉升段被跳过（11-17 对拍 first比 2-3.5× 实证）；09:00
        建连给竞价池订阅留 15min 预热；下午收盘 15:30——交易所规则
        调整，用户口径 2026-11-11；收盘后 5min 缓冲收尾盘推送）。
        周末默认不采集；法定节假日不识别（节假日会空转重连——与旧行为一致，不倒退；
        如需节假日静默由上层手动 stop）。ts 参数仅供测试注入（UTC epoch）。
        窗口默认值=上述历史裁决值；窗口/周末开关运行时可改
        （set_trading_gate，前端页面控制），本方法只读
        self._trading_windows/_trading_weekends_off，不另存硬编码副本。
        时区用 Asia/Shanghai（评审 P1：不依赖宿主机 localtime，与
        trading_calendar.TZ_SHANGHAI 同源——:8002 宿主机非 CST 时窗口不错位）。"""
        dt = datetime.datetime.fromtimestamp(ts if ts is not None else time.time(),
                                             tz=TZ_SHANGHAI)
        if self._trading_weekends_off and dt.weekday() >= 5:   # 周六/周日
            return False
        hm = dt.hour * 60 + dt.minute
        return any(s <= hm < e for s, e in self._trading_windows)

    def trading_gate_status(self) -> Dict[str, Any]:
        """门控观测单一出口（status()/trading_gate 事件/前端共用，不双源）。"""
        expires = None
        if self._gate_expires_ts:
            expires = datetime.datetime.fromtimestamp(
                self._gate_expires_ts, tz=TZ_SHANGHAI).isoformat(timespec="seconds")
        return {
            "enforce": self._enforce_trading_hours,
            "windows": [[f"{s // 60:02d}:{s % 60:02d}", f"{e // 60:02d}:{e % 60:02d}"]
                        for s, e in self._trading_windows],
            "weekends_off": self._trading_weekends_off,
            "in_session": self._in_trading_session(),
            # 运行时覆盖来源与到期（2026-12-03）：default=默认值；runtime=前端运行时
            # 改（落盘+TTL 到期自动回落）；restored=重启从状态文件恢复
            "source": self._gate_source,
            "expires_at": expires,
            "override_ttl_s": self._gate_override_ttl_s,
        }

    def set_trading_gate(self, enforce: Optional[bool] = None,
                         windows: Optional[List[Any]] = None,
                         weekends_off: Optional[bool] = None) -> Dict[str, Any]:
        """交易时段门控运行时控制（前端页面切换，无需重启进程；
        env KPL_ENFORCE_TRADING_HOURS 仅作启动默认值）。

        enforce=门控开关；windows=[["HH:MM","HH:MM"],...] 交易窗口（start<end、
        互不重叠，非法值 ValueError fail-fast）；weekends_off=周末是否不采集。
        变更立即唤醒 offhours 复查等待（关门控即时恢复建连/开门控即时挂起），
        并广播 trading_gate 事件（fail-visible，页面/日志可感知）。"""
        if enforce is not None:
            if not isinstance(enforce, bool):
                raise ValueError(f"enforce 须为布尔值，got {enforce!r}")
            self._enforce_trading_hours = enforce
        if windows is not None:
            if not isinstance(windows, (list, tuple)) or not windows:
                raise ValueError("windows 须为非空列表")
            parsed: List[Tuple[int, int]] = []
            for w in windows:
                if not isinstance(w, (list, tuple)) or len(w) != 2:
                    raise ValueError(f"窗口须为 [start, end]，got {w!r}")
                s, e = _parse_hhmm(w[0]), _parse_hhmm(w[1])
                if s >= e:
                    raise ValueError(f"窗口起点须早于终点：{w!r}")
                parsed.append((s, e))
            parsed.sort()
            for (s1, e1), (s2, _e2) in zip(parsed, parsed[1:]):
                if s2 < e1:
                    raise ValueError("交易窗口不得重叠")
            self._trading_windows = parsed
        if weekends_off is not None:
            if not isinstance(weekends_off, bool):
                raise ValueError(f"weekends_off 须为布尔值，got {weekends_off!r}")
            self._trading_weekends_off = weekends_off
        self._gate_source = "runtime"
        if self._gate_override_ttl_s > 0:
            self._gate_expires_ts = time.time() + self._gate_override_ttl_s
        self._persist_gate_state()
        gate = self.trading_gate_status()
        self._emit(KplEvent(type="trading_gate", ts=time.time(), gate=gate,
                            note="交易时段门控运行时变更（前端控制；落盘+到期自动回落）"))
        self._persist_event({"type": "trading_gate", "gate": gate})
        self._gate_wake.set()
        return gate

    def reset_trading_gate(self) -> Dict[str, Any]:
        """清除运行时覆盖，回落构造默认值并删除状态文件（POST {"reset": true}）。"""
        self._enforce_trading_hours = self._gate_defaults["enforce"]
        self._trading_windows = list(self._gate_defaults["windows"])
        self._trading_weekends_off = self._gate_defaults["weekends_off"]
        self._gate_source = "default"
        self._gate_expires_ts = None
        self._delete_gate_state()
        gate = self.trading_gate_status()
        self._emit(KplEvent(type="trading_gate", ts=time.time(), gate=gate,
                            note="交易时段门控回落默认值（运行时覆盖已清除）"))
        self._persist_event({"type": "trading_gate", "gate": gate, "reset": True})
        self._gate_wake.set()
        return gate

    def _maybe_expire_gate(self) -> None:
        """运行时覆盖到期（TTL）自动回落默认值——防临时改门控后忘恢复整夜空转
        （11-30/12-02/12-03 夜间建连实证）。"""
        if self._gate_source == "default" or not self._gate_expires_ts:
            return
        if time.time() < self._gate_expires_ts:
            return
        expired = self.trading_gate_status()
        self._enforce_trading_hours = self._gate_defaults["enforce"]
        self._trading_windows = list(self._gate_defaults["windows"])
        self._trading_weekends_off = self._gate_defaults["weekends_off"]
        self._gate_source = "default"
        self._gate_expires_ts = None
        self._delete_gate_state()
        gate = self.trading_gate_status()
        self._emit(KplEvent(type="trading_gate", ts=time.time(), gate=gate,
                            note=f"运行时门控覆盖到期自动回落（原 enforce={expired['enforce']} "
                                 f"windows={expired['windows']}）"))
        self._persist_event({"type": "trading_gate", "gate": gate, "expired": True,
                             "expired_gate": expired})

    def _load_gate_state(self) -> None:
        """启动恢复持久化的门控覆盖（存在且未到期才应用；损坏/过期忽略并清除）。"""
        if not self._gate_state_path:
            return
        try:
            with open(self._gate_state_path, "r", encoding="utf-8") as f:
                st = json.load(f)
            expires_ts = float(st.get("expires_ts") or 0)
            if expires_ts and time.time() >= expires_ts:
                self._delete_gate_state()   # 过期残留：直接清除，不应用
                return
            enforce = bool(st.get("enforce"))
            windows = []
            for w in (st.get("windows") or []):
                s, e = _parse_hhmm(w[0]), _parse_hhmm(w[1])
                if s >= e:
                    raise ValueError("窗口起点须早于终点")
                windows.append((s, e))
            windows.sort()
            if not windows:
                raise ValueError("windows 为空")
            self._enforce_trading_hours = enforce
            self._trading_windows = windows
            self._trading_weekends_off = bool(st.get("weekends_off"))
            self._gate_source = "restored"
            self._gate_expires_ts = expires_ts or None
        except FileNotFoundError:
            return
        except Exception as exc:   # noqa: BLE001 — 损坏状态文件不阻断启动，fail-visible
            self._err(f"门控状态文件恢复失败（忽略并清除）: {type(exc).__name__}: {exc}")
            try:
                os.remove(self._gate_state_path)
            except OSError:
                pass

    def _persist_gate_state(self) -> None:
        """运行时覆盖落盘（tmp+replace 原子写；写失败 fail-visible 不阻断）。"""
        if not self._gate_state_path:
            return
        payload = {"enforce": self._enforce_trading_hours,
                   "windows": [[f"{s // 60:02d}:{s % 60:02d}", f"{e // 60:02d}:{e % 60:02d}"]
                               for s, e in self._trading_windows],
                   "weekends_off": self._trading_weekends_off,
                   "set_ts": time.time(),
                   "expires_ts": self._gate_expires_ts}
        try:
            p = Path(self._gate_state_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            os.replace(tmp, p)
        except Exception as exc:   # noqa: BLE001
            self._err(f"门控状态落盘失败: {type(exc).__name__}: {exc}")

    def _delete_gate_state(self) -> None:
        if not self._gate_state_path:
            return
        try:
            os.remove(self._gate_state_path)
        except FileNotFoundError:
            return
        except OSError as exc:
            self._err(f"门控状态文件删除失败: {type(exc).__name__}: {exc}")

    def _persist_event(self, payload: Dict[str, Any]) -> None:
        """会话生命周期事件追加 JSONL（运维事后审计；重启不丢死因历史）。

        低频事件（死亡/重建/门控变更）逐行追加，写失败只计失败数不抛出。
        """
        if not self._event_log_path:
            return
        try:
            row = {"ts": time.time(), **payload}
            p = Path(self._event_log_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        except Exception as exc:   # noqa: BLE001
            self._event_log_fails += 1
            if self._event_log_fails <= 3 or self._event_log_fails % 50 == 0:
                self._err(f"会话事件落盘失败({self._event_log_fails}): "
                          f"{type(exc).__name__}: {exc}")

    def _rehydrate_death_causes(self) -> None:
        """启动时从事件文件回灌当日 death_cause_counts（观测跨重启连续）。"""
        if not self._event_log_path:
            return
        try:
            today = datetime.datetime.now(TZ_SHANGHAI).strftime("%Y-%m-%d")
            with open(self._event_log_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if row.get("type") != "session_death":
                        continue
                    ts = row.get("ts")
                    if not isinstance(ts, (int, float)):
                        continue
                    if datetime.datetime.fromtimestamp(ts, tz=TZ_SHANGHAI).strftime(
                            "%Y-%m-%d") != today:
                        continue
                    cause = str(row.get("cause") or "unknown")
                    self._death_cause_counts[cause] = \
                        self._death_cause_counts.get(cause, 0) + 1
        except FileNotFoundError:
            return
        except Exception as exc:   # noqa: BLE001
            self._err(f"death_cause_counts 回灌失败: {type(exc).__name__}: {exc}")

    def _run_loop(self) -> None:
        while not self._stop.is_set():
            self._maybe_expire_gate()   # 门控运行时覆盖到期自动回落默认值
            # 交易时段门控：非交易时段不建连（idle_offhours，每分钟复查；
            # 状态与事件均 fail-visible，页面/日志可感知挂起与恢复）
            if self._enforce_trading_hours and not self._in_trading_session():
                if self._status != "idle_offhours":
                    self._status = "idle_offhours"
                    self._emit(KplEvent(type="status", ts=time.time(), status="idle_offhours",
                                        note="非交易时段，采集挂起（不建连；时段开始自动恢复）"))
                self._gate_wake.clear()
                self._gate_wake.wait(60.0)   # 每分钟复查；门控切换/stop 立即唤醒
                if self._stop.is_set():
                    break
                continue
            if self._status == "idle_offhours":
                self._emit(KplEvent(type="status", ts=time.time(), status="trading_session_start",
                                    note="进入交易时段，采集恢复"))
            self._session_no += 1
            self._stats["sessions"] += 1
            t_session = time.time()
            backoff = 0.0   # App 梯从 0 起（§15）；signsvc/anticheat 下方设 5s 地板
            death_exc: Optional[BaseException] = None   # 死因观测：捕获会话异常（不改退避）
            try:
                self._session()
            except SessionRebuildRequested as exc:
                # §3.15 (i) 计划内轮转=非故障：独立 except（先于通用 OSError，
                # 否则 OSError 子类落 network 分支被误报红色 error，2026-11-24
                # 漂移修复）。发 session_rebuild 事件供页面 info 级披露；
                # 死因分类/退避语义零变更（rebuild 同 eof_clean 计划内轮转）。
                death_exc = exc
                self._emit(KplEvent(type="session_rebuild", ts=time.time(),
                                    session=self._session_no, msg=str(exc),
                                    union=len(self._push_union),
                                    face=len(self._stock_ids) or 1,
                                    rate=len(self._union_new_ts)))
                self._persist_event({"type": "session_rebuild",
                                     "session": self._session_no, "msg": str(exc)})
            except (ssl.SSLError, OSError, socket.timeout) as exc:
                death_exc = exc
                self._err(f"session#{self._session_no} network: {type(exc).__name__}: {exc}")
            except SignSvcError as exc:
                death_exc = exc
                self._err(f"session#{self._session_no} signsvc: {exc}")
                # signsvc 故障重试间隔拉长
                backoff = 5.0
            except AntiCheatError as exc:
                death_exc = exc
                # 261 无法作答 → 不发假答案，直接断连重建（App 同款行为）；
                # 退避拉长到 5s：若 261 周期性下发，2s 快速重连会刷屏（评审 R1-P2）
                self._err(f"session#{self._session_no} anti_cheat: {exc}")
                backoff = 5.0
            except Exception as exc:  # 未知异常也必须 fail-visible
                death_exc = exc
                self._err(f"session#{self._session_no} unexpected: {type(exc).__name__}: {exc}")
            finally:
                # 会话时长观测（2026-11-09 抖动根因验证）：在重连退避之前记录，否则
                # backoff 会被算进会话时长污染 §3.4 时长档对照（评审 MINOR）
                self._stats["last_session_s"] = round(time.time() - t_session, 1)
                # 死因分类观测（2026-11-17 纯观测，零行为变更）：独立于下方退避计算，
                # 只记录+发事件，不改变重连时机/螺旋阈值（爆发指纹议题实证底座）。
                cause = self._classify_death_cause(death_exc)
                self._last_death_cause = cause
                self._death_cause_counts[cause] = self._death_cause_counts.get(cause, 0) + 1
                self._emit(KplEvent(type="session_death", ts=time.time(),
                                    session=self._session_no, cause=cause,
                                    session_s=self._stats["last_session_s"],
                                    err_code=self._session_err_code,
                                    ))
                self._persist_event({"type": "session_death",
                                     "session": self._session_no, "cause": cause,
                                     "session_s": self._stats["last_session_s"],
                                     "err_code": self._session_err_code})
            # App ReconnectManager 忠实移植（§15，替换 §14 拍脑袋 2·2^n/<60s/120s）：
            # backoff = 梯[min(fail,6)]±20% + server_extra；fail++；健康长会话(>=60s)归零。
            # server_extra：服务端主动断开(rst_10054/errresp_*) +3s；从未 auth(未 streaming)
            #   且服务端断连计数>3 → +60s（App r()/a.d）。干净/网络 → 仅梯（首 retry ~0s）。
            # PC 适配：App auth-success 归零（App auth≈健康）；PC auth 后仍 60s 被杀，故
            #   归零用健康长会话>=60s；「从未 auth」用 per-session _session_streaming。
            # 实证底座：冷却 3min 后单会话 6s→67.6s。App 梯封顶 30s(+3s=33s) < 旧 120s，
            #   首 retry ~0s < 旧 2s——对 PC 不可信指纹防护可能偏弱，须探针验证后加载生产。
            cause = self._last_death_cause
            healthy = self._stats["last_session_s"] >= self._APP_HEALTHY_SESSION_S
            # 2026-11-18 修复：eof_clean=服务端计划内 TTL 轮转（非失败），App 同款
            # 秒级重连——不计 fail、不进退避梯（归零后梯[0]=0 + jitter≤0.3s）。
            # 此前 41s TTL 会话低于 60s 健康阈 → fail 累积爬梯至 35s，会话间
            # ~35s 数据空窗（利用率 ~55%，11-18 盘中实弹观测）。真失败类死因
            # （rst/errresp/网络）退避语义不变。
            if cause in ("eof_clean", "rebuild"):   # §3.15 (i)：主动护栏重建=计划内轮转，同 eof_clean 语义不爬梯
                self._retry_fail_count = 0
                # 权衡注（独立 review note-4）：EOF/拒绝交替序列下 sd_count 每次被
                # EOF 清零，「>3 且从未 auth→+60s」降级永不累积，每次拒绝只拿梯[0]+3s。
                # 与「计划内轮转非失败」语义自洽（App 亦仅在 ErrResp 置 state=20 增 b）。
                self._server_disconnect_count = 0
            if healthy:
                # App u()/j() resetFailCount：健康长会话证明恢复（PC 适配判据）
                self._retry_fail_count = 0
                self._server_disconnect_count = 0
            server_active = self._is_server_reject(cause)
            now = time.time()
            if server_active:
                if now - self._last_server_disconnect_ts > self._APP_SERVER_DISCONNECT_DECAY_S:
                    self._server_disconnect_count = 0   # App i()：>10min 间隔衰减
                self._server_disconnect_count += 1      # App i()：服务端断连计数
                self._last_server_disconnect_ts = now
            base = self._APP_RETRY_LADDER_S[
                min(self._retry_fail_count, len(self._APP_RETRY_LADDER_S) - 1)]
            if base > 0:
                jittered = base * (1.0 + random.uniform(-self._APP_RETRY_JITTER,
                                                        self._APP_RETRY_JITTER))
            else:
                jittered = random.uniform(0.0, 0.3)     # App v()：j3==0 → nextInt(301)ms
            server_extra = 0.0
            if server_active:
                server_extra = self._APP_SERVER_REJECT_BASE_S
                if not self._session_streaming and self._server_disconnect_count > 3:
                    server_extra = self._APP_SERVER_REJECT_DEGRADE_S
            backoff = max(jittered + server_extra, backoff)   # backoff=signsvc/anticheat 5s 地板或 0
            if cause != "eof_clean":                          # eof_clean=计划内轮转，不消耗 fail 计数
                self._retry_fail_count += 1                   # App v()：c++
            self._stats["reconnect_backoff_s"] = round(backoff, 3)
            self._stats["last_backoff_cause"] = cause
            if self._stop.is_set():
                break
            self._status = "reconnecting"
            self._stop.wait(backoff)
        self._status = "stopped"

    def _dbg(self, direction: str, data: bytes) -> None:
        if direction == "C" and len(data) >= 9:
            # 末帧归因环（2026-11-18）：帧头=[pkg 1][len 4][seq 2][cmd 2]，cmd 在 [7:9]
            cmd = int.from_bytes(data[7:9], "big")
            self._sent_cmd_log.append({"cmd": cmd, "ts": time.time()})
            if len(self._sent_cmd_log) > 40:
                del self._sent_cmd_log[:-40]
        if not os.environ.get("KPL_DEBUG"):
            return
        with open(os.environ["KPL_DEBUG"], "a") as f:
            f.write(f"{direction} {int(time.time())} {data.hex()}\n")

    def _session(self) -> None:
        self._status = "connecting"
        t_setup = time.time()
        seq = [0]  # 会话内递增 seq（重复 seq 会被服务器 110/2000 拒绝并断连）

        def next_seq() -> int:
            seq[0] += 1
            if seq[0] >= 32767:   # App t31.c 同款：≥Short.MAX_VALUE 回绕到 1
                seq[0] = 1
            return seq[0]

        sock = self._tls_connect()
        self._rx = bytearray()   # 新会话新流：残帧缓冲必须清零
        self._session_err_code = None   # 死因观测：本会话 ErrResp code 复位
        self._session_streaming = False  # 死因观测：收流标志复位
        # 分波订阅：上会话未释放波次随会话作废（下会话重建；fail-visible 计数）
        if self._staged_waves:
            dropped = sum(len(w.get("frames") or []) for w in self._staged_waves)
            dropped += sum(w.get("remaining") or 0 for w in self._staged_waves
                           if w.get("kind") == "perstock")
            self._stats["staged_dropped_n"] = self._stats.get("staged_dropped_n", 0) + dropped
        self._staged_waves = []
        self._staged_t0 = time.time()
        self._pending_setup_frames = []   # 新会话重建订阅面：上会话残留待发帧作废
        self._sub_registry.clear_session()   # App qn0.f：断线清空注册表（c/d/e）
        self._batch_broken = False   # 熔断会话级复位（新会话重新尝试 211，若 flag 开）
        self._pending_unsub = []     # 退订队随会话重建作废（订阅面本就要全量重建）
        self._unsub_seq_ids = {}
        self._unsub_frames_sent = 0
        self._sub_id_hint_next = self._SUB_ID_HINT_BASE   # 唯一 hint 会话级复位（§12）
        try:
            sock.settimeout(2)
            # 1) 260 challenge
            deadline = time.time() + 15
            challenge = server_time = None
            while time.time() < deadline:
                fr = self._read_frame_tolerant(sock, deadline)
                if fr == "timeout":
                    break   # deadline 到 → 下方 no-challenge 路径接管（会话存活不硬死）
                if fr is None:
                    raise proto.FrameDecodeError("closed before 260")
                if fr.get("cmd") == proto.CMD_CHALLENGE:
                    server_time, challenge, _ = proto.parse_challenge_260(fr["payload"])
                    break
            if not challenge:
                self._err("no 260 challenge in 15s")
                return
            self._status = "authenticating"
            # 2) WBE 签名 → 610 AuthReq
            sig_hex = self._codec.wbe(
                challenge, self._device_id, str(self._conn_type), str(server_time)
            )
            if not sig_hex:
                self._err("WBE returned empty signature")
                return
            auth_pb = proto.build_auth_req_pb(
                device_id=self._device_id,
                version_name=self._version_name,
                channel_id=self._channel_id,
                signature_hex=sig_hex,
                user_id=self._user_id,
                token=self._token,
                conn_type=self._conn_type,
                cur_time=int(server_time),
                api_version=self._api_version,
            )
            enc_body = self._codec.enc(auth_pb)
            if not enc_body:
                self._err("ENC failed for AuthReq")
                return
            auth_frame = proto.build_frame(proto.CMD_AUTH, next_seq(), enc_body, d=2, encrypted=True)
            # 2026-11-18 用户裁决拆 auth_phase_delay：App qn0:375 收 260 challenge
            # 即调 userAuth 零延迟（源码实锤）；旧「auth 耗时与会话时长单调相关」
            # 是证伪建模时代产物（会话死因真凶=3101 错通道+3001 跑步机，§3.7）。
            self._dbg("C", auth_frame)
            sock.sendall(auth_frame)
            # 3) 610 ack（加密 AuthResp）
            deadline = time.time() + 15
            auth_ok = False
            while time.time() < deadline:
                fr = self._read_frame_tolerant(sock, deadline)
                if fr == "timeout":
                    break   # deadline 到 → 下方 no-ack 路径接管
                if fr is None:
                    raise proto.FrameDecodeError("closed awaiting 610 ack")
                if fr.get("fmt") == "echo" and fr.get("cmd") == proto.CMD_AUTH:
                    try:
                        dec = self._codec.dec(fr["payload"].hex())
                    except SignSvcError:
                        # signsvc 在 ack 解密时崩溃：认证本身已成功（服务器已回 echo），
                        # server_ip 只是可降级字段——不杀会话，降级上报后继续订阅链
                        dec = None
                    if not dec:
                        # fail-visible：认证本身成功，但解密失败必须结构化上报，不得仍作完整成功
                        self._err("610 ack decode failed (DEC returned empty)")
                        self._emit(KplEvent(type="auth", ts=time.time(), ok=True,
                                            decode_degraded=True, server_ip="",
                                            session=self._session_no))
                    else:
                        info = proto.parse_auth_resp(dec)
                        self._emit(
                            KplEvent(type="auth", ts=time.time(), ok=True,
                                     server_ip=info.get("server_ip", ""),
                                     session=self._session_no)
                        )
                    auth_ok = True
                    break
                if fr.get("cmd") == proto.CMD_ERROR:
                    err = proto.parse_err_resp(fr["payload"])
                    self._err(f"auth rejected: {err}")
                    self._emit(KplEvent(type="auth", ts=time.time(), ok=False, error=err))
                    return
            if not auth_ok:
                self._err("no 610 ack in 15s")
                return
            # 4) 602 登录态
            ls_pb = proto.build_login_state_pb(self._user_id, self._token, self._device_id)
            enc_ls = self._codec.enc(ls_pb)
            ls_frame = proto.build_frame(proto.CMD_LOGIN_STATE, next_seq(), enc_ls or ls_pb, d=0,
                                         encrypted=bool(enc_ls))
            self._dbg("C", ls_frame)
            sock.sendall(ls_frame)
            self._status = "subscribing"
            # 5) 2301 版本订阅（pkg 0x40 + ext 路由头 02 08fd），与 collector 一致：
            #    发 2301 → 读 ack → 发 2303+2304 → 读 ack → 发 3001 → 读 ack（不乱序）
            vr = proto.build_version_req_pb(0)
            enc_vr = self._codec.enc(vr)
            ext = bytes([0x02]) + struct.pack(">H", proto.CMD_PLATE_LIST)
            vr_frame = proto.build_frame(proto.CMD_PLATE_LIST, next_seq(), enc_vr or vr, d=1,
                                         encrypted=bool(enc_vr), pkg=proto.PKG_ROUTE, ext=ext)
            self._dbg("C", vr_frame)
            sock.sendall(vr_frame)
            deadline = time.time() + 10
            while time.time() < deadline:
                fr = self._read_frame_tolerant(sock, deadline)
                if fr == "timeout":
                    break   # deadline 到 → 3001 链路继续（url 未捕获则 plate-tree 上报待捕获）
                if fr is None:
                    raise proto.FrameDecodeError("closed awaiting 2301 ack")
                if fr["fmt"] == "echo" and fr["cmd"] == proto.CMD_PLATE_LIST:
                    # 2301 echo 载荷含板块清单快照 url（f7，appimgcdn/plate/146_<version>.data）
                    # ——捕获供板块树下载（二级目录映射），解析失败不影响会话
                    try:
                        payload = fr.get("payload", b"")
                        if payload:
                            dec = (self._codec.dec(payload.hex())
                                   if (fr.get("flags", 0) & 1) and payload
                                   else payload)
                            info = proto.parse_version_resp(dec)
                            for u in info.get("urls", []):
                                if u.startswith("http"):
                                    self._plate_url = u
                                    self._plate_version = info.get("version", 0)
                    except Exception as exc:
                        self._err(f"2301 快照 url 捕获失败（不影响会话）: {exc}")
                    break
            # 5b) 2303+2304 订阅（app 的 AttachAppTimerTask 三件套）
            for sub_cmd, ext_bytes in (
                (proto.CMD_STOCK_LIST, bytes([0x02]) + struct.pack(">H", proto.CMD_STOCK_LIST)),
                (proto.CMD_HK_LIST, bytes([0x02]) + struct.pack(">H", proto.CMD_HK_LIST)),
            ):
                enc_sub = self._codec.enc(vr)
                sub_frame = proto.build_frame(sub_cmd, next_seq(), enc_sub or vr, d=0,
                                              encrypted=bool(enc_sub), pkg=proto.PKG_ROUTE,
                                              ext=ext_bytes)
                self._dbg("C", sub_frame)
                sock.sendall(sub_frame)
            deadline = time.time() + 10
            acks_needed = 2
            while acks_needed > 0 and time.time() < deadline:
                fr = self._read_frame_tolerant(sock, deadline)
                if fr == "timeout":
                    continue   # 服务器静默：等满 deadline，ack 计数不变
                if fr is None:
                    raise proto.FrameDecodeError("closed awaiting 2303/2304 ack")
                if fr["fmt"] == "echo" and fr["cmd"] in (proto.CMD_STOCK_LIST, proto.CMD_HK_LIST):
                    acks_needed -= 1
            # 6) 3001 订阅：按块发（优先块→普通块；单请求 ≤200 id，超限 1106）
            # §3.13 三轮回退：列表型 hint 恢复 cmd——二轮唯一 hint 触发服务端 261
            # 反作弊挑战（README 记载 261 从未下发；pc codec 无 EXEC 作答能力→
            # 死循环；adb 兑底轨无设备在线）。多 chunk 共存待用户裁决（§3.13）。
            ext3 = bytes([0x02]) + struct.pack(">H", proto.CMD_GROUP_QUOTAS)
            rest_group_frames: List[Dict[str, Any]] = []   # 裁决 (a)：余 chunk 入队每 tick 续发
            for ci, chunk in enumerate((self._sub_prio + self._sub_rest) or [self._stock_ids]):
                gq = self._gq_req(chunk)
                if ci:   # 裁决 (a)：首 chunk 内联，余 chunk 入队（防同瞬 burst 批内丢）
                    rest_group_frames.append({
                        "cmd": proto.CMD_GROUP_QUOTAS, "req": gq, "ext": ext3,
                        "key": ",".join(chunk), "lane": "dynamic_group"})
                    continue
                enc_gq = self._codec.enc(gq)
                gq_seq = next_seq()
                gq_frame = proto.build_frame(proto.CMD_GROUP_QUOTAS, gq_seq, enc_gq or gq, d=0,
                                             encrypted=bool(enc_gq), pkg=proto.PKG_ROUTE, ext=ext3)
                self._dbg("C", gq_frame)
                sock.sendall(gq_frame)
                # 内联订阅也入注册表（2026-11-17 探针实弹：ack attr3 topic 与推送 ext
                # 逐字节匹配；3001/3006 不登记则 topic 命中率观测永远缺口）
                self._sub_registry.register(SubEntry(
                    cmd=proto.CMD_GROUP_QUOTAS, req=gq, ext=ext3, seq=gq_seq,
                    lane="setup", key=",".join(chunk), sent_at=time.time()))
            # 6b) 3006 个股行情订阅：HQStockIdListReq{f1 repeated stockIds}（个股实时价）。
            #     与 3001 同款分块（单请求 id 超 ~241 会被 1106 拒绝；2026-10-27 实测：
            #     精选板块引导后 id≈500 单帧全发即触发 server error 1106）
            ext6 = bytes([0x02]) + struct.pack(">H", proto.CMD_HQ_ID_LIST)
            # 历史注：曾在此补帧间拟人停顿（归因「瞬时连发=机器指纹」），该归因
            # 已证伪（真凶=3101 错通道+3001 跑步机，README §3.7）；2026-11-19
            # 裁决 A 全拆停顿，App SocketWriterThread 零节流同款。
            face6 = self._effective_stock_ids()   # 浏览器面 ∪ 竞价 lane（窗内）
            for ci, chunk in enumerate(self._chunks(face6)):
                hq = b"".join(proto.pb_bytes(1, sid.encode()) for sid in chunk)
                if ci:   # 裁决 (a)：同 3001，余 chunk 入队每 tick 续发
                    rest_group_frames.append({
                        "cmd": proto.CMD_HQ_ID_LIST, "req": hq, "ext": ext6,
                        "key": ",".join(chunk), "lane": "dynamic_group"})
                    continue
                enc_hq = self._codec.enc(hq)
                hq_seq = next_seq()
                hq_frame = proto.build_frame(proto.CMD_HQ_ID_LIST, hq_seq, enc_hq or hq, d=0,
                                             encrypted=bool(enc_hq), pkg=proto.PKG_ROUTE, ext=ext6)
                self._dbg("C", hq_frame)
                sock.sendall(hq_frame)
                self._sub_registry.register(SubEntry(
                    cmd=proto.CMD_HQ_ID_LIST, req=hq, ext=ext6, seq=hq_seq,
                    lane="setup", key=",".join(chunk), sent_at=time.time()))
            # §3.13：setup 内联即基线面——丢弃 setup 前竞态入队帧（与内联重复），
            # 设签名基线（其后同面 POST 不重发）；基线余 chunk 入队每 tick 续发（裁决 (a)）
            with self._group_q_lock:
                self._pending_group_frames = list(rest_group_frames)
            self._group_face_sig = self._group_face_signature()
            # 分波订阅（KPL_SUB_STAGED=1）：wave2 收集非竞价 2103 页 + lhb 帧
            staged_wave2_frames: List[Dict[str, Any]] = []
            # 6c) 打板/情绪订阅（service_hq_daban.proto，2026-10-27 逆向）：
            #     2114/2115/2118/2119/2116/2126/2120/2121 发 QxMarketEnergyReq{type}；2116/2126 空 Req；
            #     2120/2121 发 QxZtSituationStockReq{bsType}。逐 cmd 一帧，同 0x40 通道与 ext 路由头。
            #     2026-11-10 重排：不再内联发送，入 _pending_setup_frames 由读循环限流续发。
            #     实弹定性（§3.4）：setup 全串行发完 ~32s 才进读循环，而会话在 setup 结束后
            #     ~1s 即被上游 RST（last_setup_s=31.9 / last_session_s=32.8，推送窗口≈0.9s），
            #     3001 推送根本没时间到流（个股列表过期数据的直接原因）。重排后行情订阅
            #     （3001/3006，有 ack 顺序依赖必须内联）最先就绪，daban 家族由读循环以
            #     setup 同款 0.3s 拟人节奏续发；2203/2013 让路（_drain_zt_reason_subs/_drain_theme_subs）。
            if self._daban_subs:
                for sub_cmd in daban.DABAN_SUB_CMDS:
                    if sub_cmd in (daban.CMD_ZD_STAT, daban.CMD_MARKET_OVERVIEW,
                                   daban.CMD_WEIGHT_PERF_V2, daban.CMD_ZT_SITUATION_V2):
                        req_pb = daban.build_market_energy_req_pb(self._daban_market_type)
                    elif sub_cmd in (daban.CMD_ZT_STOCK_LIST, daban.CMD_ZT_STOCK_LIST_PB):
                        # bsType: 1=涨停 2=跌停（app ZhangTingStockListFragment PidType）；
                        # orderType 默认 4（a0() 的 this.q=4 基线），orderType=0 实测无响应
                        bs = 1 if sub_cmd == daban.CMD_ZT_STOCK_LIST else 2
                        req_pb = daban.build_zt_situation_stock_req_pb(bs_type=bs, order_type=4)
                    else:  # 2116/2126 空 Req
                        req_pb = daban.build_empty_req_pb()
                    self._pending_setup_frames.append({
                        "cmd": sub_cmd, "req": req_pb,
                        "ext": bytes([0x02]) + struct.pack(">H", sub_cmd),
                    })
                # 6d) 2103 打板个股列表订阅：每页签按 index 偏移逐页一帧（推送页固定 30 行，
                #     count=200 实测无效——见 __init__ 注释）；Resp.pidType+index 回带区分页归属
                for pid in self._daban_list_pids:
                    # P1 例外（见 __init__ 注）：仅 pid=8 竞价池保页深，其余池 1 页
                    n_pages = self._daban_pid_pages(pid)
                    for page in range(n_pages):
                        req_pb = daban.build_daban_stock_list_req_pb(
                            pid, index=page * self._daban_list_page_size,
                            count=self._daban_list_page_size)
                        frame = {
                            "cmd": daban.CMD_DABAN_STOCK_LIST, "req": req_pb,
                            "ext": bytes([0x02]) + struct.pack(">H", daban.CMD_DABAN_STOCK_LIST),
                            # 2026-11-17 订阅爆发时序修复：竞价池（pid=8）页前插。
                            # 根因：原排序在情绪帧之后（setup 队列第 9-15 位），
                            # drain 速率 8 帧/迭代×4 队列×0.3s 拟人停顿 → 订阅帧
                            # 落地会话 ~15-40s，服务端初始页推送（仅订阅后到达）
                            # 实测 ~40-50s，与 ~50s 会话寿限贴线 → 序列首 tick
                            # 恒晚（11-17 实证 09:15:57）。前插后首迭代即发
                            # （~2-5s），每个短命会话都收到竞价池初始爆发。
                            "priority": pid == 8,
                        }
                        if self._sub_staged and pid != 8:
                            staged_wave2_frames.append(frame)   # 分波：非竞价页入 wave2(+15s)
                        else:
                            self._pending_setup_frames.append(frame)
                if not self._sub_staged:
                    # 稳定前插：pid=8 页保持页序移至 setup 队列最前（其余帧序不变）
                    self._pending_setup_frames.sort(key=lambda f: not f.get("priority"))
            # 6e) 2112 会不会上龙虎榜预测订阅（2026-10-29 逆向）：0x40 通道同 daban 家族，
            #     ForecastLHBReq 基线 count=30/sortType=1/quotaType=0（LhbWillStockModel.k(2112)）；
            #     开关独立于 daban_subs（与打板/情绪订阅解耦）
            if self._daban_lhb:
                lhb_frame = {
                    "cmd": daban.CMD_FORECAST_LHB, "req": daban.build_forecast_lhb_req_pb(),
                    "ext": bytes([0x02]) + struct.pack(">H", daban.CMD_FORECAST_LHB),
                }
                if self._sub_staged:
                    staged_wave2_frames.append(lhb_frame)   # 分波：lhb 非关键延后
                else:
                    self._pending_setup_frames.append(lhb_frame)
            # 6f) 3004 RealtimeLHB 订阅（0x40 通道 ext 路由头）+ 3101 当日区间单发
            #     （2026-11-18 源码定案：App MainIndexQuotationInfoPresenter L288/
            #     RealTimeChartsPresenter L288 发 3101 用 e((byte)3)→pkg=0x30 普通请求帧
            #     （ux0.p()=(f11466a<<4) 反编译实锶），从不走 0x40 订阅通道；我们旧版
            #     把 3101 当 0x40 订阅发→服务器拒收 ErrResp 1002 杀连（每会话必死，
            #     被 rst_10054 跑步机长期掩盖）。3101=一次性查询：不注册表、不 402 退订。
            #     Req 基线见 kpl_lhb_protocol.REALTIME_LHB_BASELINE，App 原 UI count=1，
            #     采集放宽 30）
            if self._lhb_realtime:
                req_sub = lhb.build_realtime_lhb_req_pb(count=self._lhb_realtime_count)
                reqs_lhb = [(lhb.CMD_REALTIME_LHB_SUB, req_sub, False),
                            (lhb.CMD_REALTIME_LHB_RANGE,
                             lhb.build_realtime_lhb_req_pb(
                                 count=self._lhb_realtime_count,
                                 start_time=925, end_time=int(time.strftime("%H%M"))),
                             True)]   # True=plain 0x30 单发（App 同款）
                for lhb_cmd, req_rl, plain in reqs_lhb:
                    lhb_frame = {
                        "cmd": lhb_cmd, "req": req_rl,
                        "ext": bytes([0x02]) + struct.pack(">H", lhb_cmd),
                        "plain": plain,
                    }
                    if self._sub_staged:
                        staged_wave2_frames.append(lhb_frame)   # 分波：lhb 非关键延后
                    else:
                        self._pending_setup_frames.append(lhb_frame)
            # 6f-b) 2501 板块股票池订阅（浏览器可见板块面；面在位才订）：
            # 每会话重建后重发（服务器订阅随上一会话失效，同 2203/2013 会话重置语义）；
            # App 板块详情页进页即订同款（IndexQuotaTLinePresenter D2 实时态 x(2501)）。
            self._plate_face_sent = None
            self._queue_plate_face(force=True)
            if self._sub_staged:
                # wave2（+15s）：非竞价 2103 页 + lhb 帧（「37 帧阈值」模型已证伪，
                # README §3.7；staged1 稳定性观测保留作历史参考）
                self._staged_waves.append({
                    "release_at": self._staged_t0 + self._STAGED_WAVE2_S,
                    "failsafe_at": self._staged_t0 + self._STAGED_FAILSAFE_S,
                    "kind": "pages", "frames": staged_wave2_frames,
                })
            # 6g-pre) 内联模式下（「0x40 只许 setup 窗口内」的 E1-E4 结论已证伪，
            # 真凶=3101 错通道，README §3.7；inline 保留=App 同款）
            # daban 家族先发（池数据+页面优先于语料订阅），再 2203/2013
            if self._setup_inline_subs and self._pending_setup_frames:
                self._flush_pending_inline(sock, next_seq, "setup")
                self._pending_setup_frames = []
                self._stats["queued_setup_subs"] = 0
            else:
                self._stats["queued_setup_subs"] = len(self._pending_setup_frames)
            # 6g) 2203 单股按需取数：会话开始重置订阅面——服务器订阅随上一会话失效，
            # 在订股回队首，涨停池当日成员入待取队列（已到流股不重订）；在订上限由
            # 读循环 drain 每 tick 维持，快照到流即退订；新入池成员由 pid=1 页钩子入队。
            self._reset_zt_reason_session()
            pool_ids = self._pool_stock_ids()
            # 6g-b) 2013 单股按需取数：会话开始重置订阅面（2026-12-03 走 B，同 2203）；
            # 新入池成员由 pid=1 页钩子入队。
            self._reset_theme_session()
            # 6h) 个股详情四通道（2026-11-11 ④，默认关）：每会话重建订阅（同 2203/2013
            # 服务器 TTL 同源；跨会话去重会让第二会话起一帧不发、推送静默停流）
            if self._stock_detail_subs:
                for lane in self._detail_lane_cmds:
                    with self._detail_locks[lane]:
                        self._detail_subscribed[lane].clear()
                        self._pending_detail[lane].clear()
                self._queue_detail_new(pool_ids) if not self._sub_staged else None   # staged: wave3
                if self._setup_inline_subs:
                    # 2026-11-11 评审 major-2：inline 模式下详情订阅同 2203/2013
                    # 改 setup 窗口内内联发送（否则 6h 只入队、循环期永久静默）
                    self._flush_pending_inline(sock, next_seq, "detail")
            if self._sub_staged:
                # wave3 漏斗（方案 A，用户裁决 2026-11-17）：per-stock 2203/2013/
                # detail 池 ids 经持久游标轮转切片，每窗 ≤BATCH ids（~40 帧，
                # 「阈值 65% 边际」模型已证伪，README §3.7），批间隔 ≥35s；全池
                # ~300 ids 约 2 会话轮完。staged1 历史观测：全池一次性释放
                # （714 ids→354 帧→rst@+48s，当年归因超阈，实为跑步机+3101）。
                if pool_ids and (self._zt_reason_subs or self._theme_subs
                                 or self._stock_detail_subs):
                    n_pool = len(pool_ids)
                    remaining = (n_pool - self._staged_pool_cursor % n_pool) % n_pool or n_pool
                    self._staged_waves.append({
                        "kind": "perstock",
                        "next_at": self._staged_t0 + self._STAGED_WAVE3_S,
                        "pool": list(pool_ids), "remaining": remaining,
                        "zt": bool(self._zt_reason_subs), "theme": bool(self._theme_subs),
                        "detail": bool(self._stock_detail_subs),
                    })
            # setup 打点在 6g（2203/2013 订阅入队）之后：口径=「连接到内联订阅链
            # （3001/3006）全部完成」；daban 家族已重排为读循环续发，不占此口径
            # （实弹口径见 _drain_setup_subs 注释）
            self._stats["last_setup_s"] = round(time.time() - t_setup, 1)
            self._session_streaming = True   # 死因观测：进入收流（区分 setup 早退）
            self._reset_push_union()   # §3.15 (i)：union 会话级（重建即清）+ 单飞复位
            # pid8 重请求节拍重置：setup 初始 burst 已发，首次重请求 +3s（App 同款）
            self._daban_last_refresh = time.time()
            self._emit(KplEvent(type="status", ts=time.time(), status="streaming",
                                session=self._session_no))
            # 7) 收流 + 保活：3001 按块轮转（优先块与普通块交替，单请求 ≤200 id）；
            #    服务器 TTL 由重连机制兜底；610 重发每 8 tick 保留
            rot_chunks = []
            for i in range(max(len(self._sub_prio), len(self._sub_rest), 1)):
                rot_chunks.append(self._sub_prio[i % len(self._sub_prio)])
                if i < len(self._sub_rest):
                    rot_chunks.append(self._sub_rest[i])
            rot_idx = [0]
            last_keepalive = time.time()
            auth_frame_cache = [None]
            hb_flip = [0]
            # 2026-11-19 裁决 B：20s 无帧自断重连（App SocketReaderThread 同款）；
            # 旧 2s recv 超时→continue 在服务端静默时挂住连接成死空窗。
            last_rx_ts = time.time()
            while not self._stop.is_set():
                try:
                    fr = self._read_frame(sock)
                except socket.timeout:
                    fr = "timeout"  # 哨兵：本轮无数据，不是断连；保活块仍然执行
                if fr is None:
                    # 服务器断开 → 先于保活/drain 返回触发重连（关死 socket 上多发
                    # 只会撞 10054，2026-11-10 重排后 drain 前置门禁）
                    self._err(f"session#{self._session_no} closed by server")
                    return
                now = time.time()
                if fr != "timeout":
                    last_rx_ts = now   # 任何帧都算活动（App 读超时由任何数据重置）
                elif now - last_rx_ts >= self._APP_READ_SILENCE_TIMEOUT_S:
                    self._err(f"session#{self._session_no} read silence >=20s → 自断重连 "
                              "（App SocketReaderThread 同款）")
                    raise socket.timeout("read silence 20s (App SocketReaderThread 同款)")
                # 2026-11-18 用户裁决拆门控：loop_send_grace 5s 纯读宽限拆除——
                # App qn0.z() 连接/auth 后即发订阅，无宽限期。
                if self._ka_mode != "none" and now - last_keepalive > 1:
                    # 保活交替: 每 8 tick 一次 610 AuthReq 原样重发（签名绑定初始
                    # challenge/curTime）/ 其余 tick 3001 分块轮询（下一块）
                    # ka_mode=none（2026-11-18 用户裁决，rst_10054 根因二）：纯读不发——
                    # 3001 轮转保活在 3 id 小面上无雷（P4 A/B 口径），但动态面长到
                    # 852 id 后每 6s 全量重订阅一轮（1s/chunk×6），21s 会话内 3000+
                    # 订阅单元，构成 rst_10054 主超支。App 从不用重订阅当心跳；
                    # none=会话由服务端 TTL 轮转+重连兜底（App 同款）。
                    # 注：none 下 last_keepalive 不更新（首个 tick 后本分支短路，
                    # 零发送零开销）
                    hb_flip[0] += 1
                    if hb_flip[0] % 8 == 1 and self._ka_mode == "610":
                        if hb_flip[0] == 1:
                            auth2 = proto.build_auth_req_pb(
                                device_id=self._device_id,
                                version_name=self._version_name,
                                channel_id=self._channel_id,
                                signature_hex=sig_hex,
                                user_id=self._user_id,
                                token=self._token,
                                conn_type=self._conn_type,
                                cur_time=int(server_time),
                                api_version=self._api_version,
                            )
                            enc2 = self._codec.enc(auth2)
                            if enc2:
                                auth_frame_cache[0] = proto.build_frame(
                                    proto.CMD_AUTH, next_seq(), enc2, d=2,
                                    encrypted=True, pkg=proto.PKG_AUTH)
                        if auth_frame_cache[0] is not None:
                            # seq 递增但 AuthReq 内容原样（与 kpl_collector 行为一致）
                            frame_bytes = auth_frame_cache[0]
                            frame_bytes = frame_bytes[:5] + next_seq().to_bytes(2, "big") + frame_bytes[7:]
                            self._dbg("C", frame_bytes)
                            sock.sendall(frame_bytes)
                    else:
                        if not rot_chunks:
                            rot_chunks.append(self._stock_ids)
                        chunk = rot_chunks[rot_idx[0] % len(rot_chunks)]
                        rot_idx[0] += 1
                        gq2 = self._gq_req(chunk)
                        enc2 = self._codec.enc(gq2)
                        if enc2:
                            ka_frame = proto.build_frame(proto.CMD_GROUP_QUOTAS, next_seq(), enc2, d=0,
                                                         encrypted=True, pkg=proto.PKG_ROUTE, ext=ext3)
                            self._dbg("C", ka_frame)
                            sock.sendall(ka_frame)
                    last_keepalive = now
                # 211 批 ack 超时熔断（2026-11-17 P3）：超时无 ack → 本会话回退单帧
                self._check_batch_timeouts(now)
                # 2203/2013 待订阅帧 drain（新入池成员数秒内补订，不占保活节奏）。
                # 2026-11-10 时序竞争修复（生产实测：会话 ~50s 被 TTL/风控杀，daban 页
                # 42 帧排前导致 2203/2013 实际发出已是会话 ~35-46s，服务器响应未回会话
                # 即死，语料快照恒 0）：语料订阅排最前，三队列每 tick 各发 8 帧交错——
                # zt(30)=4 tick、theme(22)=3 tick、daban 页(42)=6 tick，全部 ~6 tick 完成
                # 2026-11-11 再修：detail 块（静默期 flush 合同，60 帧×0.375s≈22s）排
                # 首位——排在 zt/theme 后时块尾已是会话 ~55-65s，与 60-67s 会话寿命
                # 贴线竞争（13:10 生产 79.8s 会话才落地）；提前后块尾 ~25-30s，flush
                # 批回落在会话中段。代价：本 tick 内 zt/theme/setup 延后一个块长（
                # 与原顺序下块在会话中段 stall 同量级，无新增风控面）。
                # 历史注：上述块长数学基于旧 0.375s 帧间停顿；2026-11-19 裁决 A
                # 零节流后块长仅帧数/网络耗时，flush 合同不变。
                # 分波订阅到点释放（KPL_SUB_STAGED=1；iso1 体积阈值定案，+150s failsafe）
                self._release_staged_waves(now)
                # 订阅面变更事件驱动 3001/3006 续发（§3.13；面不变零发送）
                self._drain_group_frames(sock, next_seq)
                # 订阅页签 3s 重请求（开关开+会话在位；裁决 C 窗门控已拆；
                # 2026-11-20 泛化全页签=一次性订阅丢包天然重试，§3.13）
                self._drain_daban_refresh(sock, next_seq, now)
                self._drain_detail_subs(sock, next_seq)
                self._drain_zt_reason_subs(sock, next_seq)
                self._drain_theme_subs(sock, next_seq)
                self._drain_plate_refresh(now)
                self._drain_setup_subs(sock, next_seq)
                self._drain_unsub(sock, next_seq)   # 402 退订（flag 门控；防抖已拆，整队分块发）
                # §3.15 (i) 护栏重建：阈值触发（非事件触发）+ 冷却 + 单飞；
                # 复用既有重连路径（raise → _run_loop except → 退避梯）
                if self._rebuild_check(now):
                    self._rebuild_inflight = True
                    self._last_rebuild_ts = now
                    self._stats["session_rebuild_n"] = \
                        self._stats.get("session_rebuild_n", 0) + 1
                    face = len(self._stock_ids) or 1
                    union_n, rate_n = len(self._push_union), len(self._union_new_ts)
                    # 措辞标明实际触发分支（旧 "or rate 0/min" 并列式误导，2026-11-24）
                    if union_n > self._rebuild_union_k * face:
                        why = (f"push union {union_n} > k*face="
                               f"{self._rebuild_union_k}*{face}={self._rebuild_union_k * face}")
                    else:
                        why = (f"new-id rate {rate_n}/min > "
                               f"budget {self._rebuild_rate_budget}")
                    raise SessionRebuildRequested(why)
                if fr == "timeout":
                    continue
                self._dispatch(fr, sender=sock.sendall, next_seq=next_seq)
        finally:
            try:
                sock.close()
            except Exception:
                pass

    def _dec_if_flags(self, payload: bytes, fr: Dict[str, Any]) -> bytes:
        """enc 位 → 先 DEC 再解析（App 读侧 cmd 无关的条件解密；失败回退原密文）。

        服务器主动帧（pkg 0x20）该位叫 status，echo/推送帧叫 flags —— 两名都查。
        """
        enc = (fr.get("flags", 0) or fr.get("status", 0)) & 1
        if enc and payload:
            try:
                dec = self._codec.dec(payload.hex())
                if dec:
                    return dec
            except SignSvcError:
                pass   # 回退原载荷，由下游长度/解析护栏 fail-visible（不吞非 SignSvc 异常）
        return payload

    def _answer_anti_cheat(self, payload: bytes, *, sender: Any = None,
                           next_seq: Any = None) -> None:
        """261 AntiCheatChallenge → 262 应答（白盒 EXEC 注入，2026-11-08）。

        App 口径（qn0.g / GameClient$onChallenge$2，反编译源码逐字对照）：
        data = pb f1（长度<36 → 无效帧，App 丢弃且不断连）；token = data[:32] 原样回填；
        d = BE32(data[32:36])；挑战串 = US_ASCII(data[36:]) → execEncryptedHex(串, d)；
        应答 pb f1 = token + BE int32(结果)，帧 = cmd262 / pkg 0x30 / flags=(0<<3)|enc
        （d=0，与 602 同款；加密失败回退明文，App 同款 fallback）。
        EXEC 不可用 / VM 失败（Long.MIN_VALUE）→ **不发假答案**：qn0.g 对 VM 失败是静默
        丢弃（ChallengeClient 独立 socket 路径才显式断连），但不应答必然被服务器踢；本实现
        取断连——fail-visible 上报后抛 AntiCheatError 走重连链（5s 退避）。
        """
        data = proto.parse_anti_cheat_261(payload)
        if len(data) < 36:
            self._emit(KplEvent(type="anti_cheat_error", ts=time.time(),
                                reason="challenge_payload_too_short", payload_len=len(data)))
            return
        token, d, challenge = proto.anti_cheat_challenge(data)
        if "\ufffd" in challenge:   # US_ASCII 解不出的串不得拿去做白盒执行（不猜）
            self._emit(KplEvent(type="anti_cheat_error", ts=time.time(),
                                reason="challenge_not_ascii", d=d, challenge_len=len(challenge)))
            raise AntiCheatError("261 challenge is not ASCII")
        fn = getattr(self._codec, "exec", None)
        value = None
        if callable(fn):
            try:
                value = fn(challenge, d)
            except SignSvcError as exc:
                self._emit(KplEvent(type="anti_cheat_error", ts=time.time(),
                                    reason=f"signsvc: {exc}", d=d,
                                    challenge_len=len(challenge)))
                raise AntiCheatError(f"EXEC failed: {exc}")
        if value is None or value == -(2 ** 63):
            self._emit(KplEvent(type="anti_cheat_error", ts=time.time(),
                                reason="exec_unavailable" if not callable(fn) else "exec_vm_error",
                                d=d, challenge_len=len(challenge)))
            raise AntiCheatError("EXEC returned no answer (Long.MIN_VALUE/unavailable)")
        if sender is None or next_seq is None:
            self._emit(KplEvent(type="anti_cheat_error", ts=time.time(), reason="no_sender"))
            return
        ans_pb = proto.build_anti_cheat_ans_262(data, int(value))
        enc = None
        try:
            enc = self._codec.enc(ans_pb)
        except SignSvcError:
            enc = None   # 加密失败回退明文（App x() 同款 fallback，flags enc=0）
        body, encrypted = (enc, True) if enc else (ans_pb, False)
        frame = proto.build_frame(proto.CMD_ANTI_CHEAT_ANS, next_seq(), body,
                                  d=0, encrypted=encrypted)
        self._dbg("C", frame)
        sender(frame)
        self._stats["anti_cheat_rounds"] = self._stats.get("anti_cheat_rounds", 0) + 1
        self._emit(KplEvent(type="anti_cheat", ts=time.time(), ok=True,
                            value=int(value), d=d, encrypted=bool(enc),
                            token_len=len(token)))

    def _handle_resub_nt(self, payload: bytes, *, dec_payload: bytes) -> None:
        """cmd 220 ResubNt：服务端订阅注册表失效通知（App qn0.j 同款语义）。

        2026-11-17 注册表化 P1：topics 非空 → 按 ack attr3 topic 选择性重发；
        无任何匹配 → 降级全量（fallback_all，fail-visible 计数）；
        sub_registry_enabled=False → 全量（旧行为过渡开关）。重发条目置 stale
        移出活跃注册表（App j 同款），drain 重发后重新 register；重发帧重建 seq
        （App x() 每次 write 生成新帧同款）。pid=8 priority 前插保持。"""
        topics = proto.parse_resub_topics(dec_payload or payload)
        entries, mode = self._sub_registry.on_resub(
            topics if self._sub_registry_enabled else [])
        if not self._sub_registry_enabled:
            mode = "all_legacy"   # n3：过渡全量仅重发 ACKED 条目（略窄于旧 _resub_cache
                                  # 含 pending；220 生产从未观测，影响可忽略）
        if not entries:
            self._stats["resub_events"] = self._stats.get("resub_events", 0) + 1
            self._emit(KplEvent(type="resub_nt", ts=time.time(), ok=False,
                                reason="no_cached_subs", topics=topics, mode=mode))
            return
        requeued = [{"cmd": e.cmd, "req": e.req, "ext": e.ext,
                     "key": e.key, "lane": e.lane,   # m4：保留 key/lane，重发后 unsub diff 不漏项
                     **({"priority": True} if e.priority else {})} for e in entries]
        self._pending_setup_frames[0:0] = requeued
        self._stats["resub_events"] = self._stats.get("resub_events", 0) + 1
        self._stats["resub_requeued"] = self._stats.get("resub_requeued", 0) + len(requeued)
        self._emit(KplEvent(type="resub_nt", ts=time.time(), ok=True,
                            requeued=len(requeued), topics=topics, mode=mode))

    def _check_batch_timeouts(self, now: float) -> None:
        """211 批 ack 超时检查（读循环每 tick 调用；单独成方法供 mock 测试）。"""
        if not self._sub_batch_active():
            return
        timed_out = self._sub_registry.timed_out_batches(
            now, self._sub_batch_ack_timeout_s)
        if timed_out:
            self._batch_fallback(f"batch_ack_timeout:{timed_out[:3]}")

    def _capture_sub_ack(self, fr: Dict[str, Any]) -> None:
        """echo/unsub_ack → 注册表（2026-11-17 P1，App qn0.o/q 同款）。

        权威 sub_id=ack ext attr2（服务端分配）、topic=attr3 原始字节；
        非订阅 ack（auth/行情等无登记 seq）跳过不计 orphan；ext 解析失败
        fail-visible 计数不吞。211 批 ack 逐项展开（qn0.o）；402 退订 ack
        按 subIds 清注册表（qn0.q）。"""
        cmd = fr["cmd"]
        seq = fr.get("seq")
        payload = fr.get("payload", b"")
        attrs: Dict[int, Any] = {}
        ext = fr.get("ext") or b""
        if ext:
            try:
                attrs = proto.parse_ext_attrs(ext)
            except proto.FrameDecodeError:
                self._sub_registry.mark_ext_parse_error()
        sub_id = attrs.get(2)
        topic = attrs.get(3)
        if cmd == proto.CMD_SUB_BATCH:
            dec = self._dec_if_flags(payload, fr)
            try:
                items = proto.parse_sub_reqs_pb(dec)
            except Exception as exc:
                self._err(f"211 batch ack parse error: {exc}")
                self._emit(KplEvent(type="sub_batch_error", ts=time.time(),
                                    seq=seq, reason=f"parse error: {exc}"))
                self._batch_fallback("batch_ack_parse_error")
                return
            res = self._sub_registry.on_ack(seq, sub_id=sub_id, topic=topic,
                                            sub_reqs=items, now=time.time())
            self._emit(KplEvent(type="sub_batch_ack", ts=time.time(), **res))
            return
        if cmd == proto.CMD_UNSUB and fr.get("fmt") == "unsub_ack":
            # m5：seq 映射优先（裁决：payload 恒为 28B 不透明状态块，宽容 parse_pb
            # 可能从 blob 提取垃圾 f1 varint 误清条目）；无映射再试 payload 解析。
            sub_ids = self._unsub_seq_ids.pop(seq, []) if seq is not None else []
            if not sub_ids:
                dec = self._dec_if_flags(payload, fr)
                try:
                    sub_ids = proto.parse_unsub_id_req_pb(dec)
                except Exception:
                    sub_ids = []
            if not sub_ids:
                self._stats["unsub_ack_unmatched_n"] = \
                    self._stats.get("unsub_ack_unmatched_n", 0) + 1
            removed = self._sub_registry.on_unsub_ack(sub_ids)
            self._emit(KplEvent(type="sub_unsub_ack", ts=time.time(),
                                sub_ids=sub_ids, removed=removed))
            return
        if seq is None or not self._sub_registry.has_pending_seq(seq):
            return   # 非订阅 ack（610/602/3001 等）：无登记条目，不入 orphan
        res = self._sub_registry.on_ack(seq, sub_id=sub_id, topic=topic,
                                        now=time.time())
        if res.get("kind") == "ack":
            self._emit(KplEvent(type="sub_ack", ts=time.time(), **res))

    # ---- 402 退订（2026-11-17 P2，flag 门控默认关；探针 P3 钉死前不启用）----

    _UNSUB_MAX_IDS = 1        # 单帧单 subId（App mn0.j(int) 同款逐帧；多 id 合帧
                              # 实弹服务端不缩面，2026-11-20 §3.14 探针钉死）
    _UNSUB_MAX_FRAMES = 64    # 会话级 402 帧预算上限（§3.14 (d) 可见页架构翻页频
                              # → 20→64 上调披露；红线 10 预登记预算，非门控）

    def _shrink_list_face(self, keep: List[str]) -> None:
        """§3.14 裁决 (d)：面变更 → 402 整族退旧列表型面（App 翻页面替换同款，
        mn0.j/qn0.q；subId=cmd 回声共享→族退订+新面重订）。跨批累加语义
        （§3.13 四轮实弹）下不缩面=面无限累加违红线 10 面预算。仅
        unsub_enabled 时生效（生产=1）；pending 无 sub_id 条目留待会话重建。"""
        if not self._unsub_enabled:
            return
        ids = self._sub_registry.list_face_shrink_candidates(
            (proto.CMD_GROUP_QUOTAS, proto.CMD_HQ_ID_LIST), set(keep))
        for sid in ids:
            if sid not in self._pending_unsub:
                self._pending_unsub.append(sid)
        if ids:
            self._stats["list_face_shrink_n"] = \
                self._stats.get("list_face_shrink_n", 0) + 1

    def _sync_unsub_surface(self) -> None:
        """池成员收缩 → 402 退订计划（2103 pid=1 页更新后调用）。

        只处理 per-stock 通道（2203/2013/detail 四 lane）；列表型订阅
        （3001/3006）不参与 diff（新帧覆盖语义）。只取 sub_id 已回填条目
        （服务端未分配 subId 无法按 id 退订，留待会话重建自然失效）。
        空帧抑制保旧页 → keep 面保守偏大，不误退（fail-visible 由 stats 承载）。"""
        if not self._unsub_enabled:
            return
        keep = set(self._pool_stock_ids())
        lanes: List[Tuple[str, int]] = [
            ("zt_reason", proto.CMD_HQ_REASONS),
            ("theme", proto.CMD_STOCK_RELATED_THEME),
        ] + [(f"detail:{dl}", c) for dl, c in self._detail_lane_cmds.items()]
        for lane_prefix, cmd in lanes:
            cands = self._sub_registry.unsub_candidates(lane_prefix, cmd, keep)
            for e in cands:
                if e.sub_id not in self._pending_unsub:
                    self._pending_unsub.append(e.sub_id)
            self._sub_registry.mark_unsub_sent(cands)

    # 分波订阅波次参数（历史件；KPL_SUB_STAGED 默认关）
    # 阈值窗模型已证伪（真凶=3101 错通道+3001 跑步机，README §3.7）：当年认为
    # rst_10054 由 ~110-130 帧/爆发窗触发；波次时刻表压进会话寿命内的约束保留。
    _STAGED_WAVE2_S = 15.0          # wave2：非竞价 2103 页 + lhb 帧（~37 帧阈值内）
    _STAGED_WAVE3_S = 45.0          # wave3 漏斗首批（+45s，与 wave2 错开半窗）
    _STAGED_WAVE3_BATCH_IDS = 50    # 每窗 ids（staged2 实测 ~1.5 帧/id → ~75 帧；窗内总量 ≤~135）
    _STAGED_WAVE3_SPACING_S = 45.0  # 批间隔（锚定实际释放时刻，防停顿后连发并窗）
    _STAGED_FAILSAFE_S = 150.0      # pages 波到点强制清空（防漏，fail-visible）

    def _release_staged_waves(self, now: float) -> None:
        """分波订阅到点释放（KPL_SUB_STAGED=1 时读循环每 tick 调用）。

        阈值窗模型已证伪（真凶=3101 错通道+3001 跑步机，README §3.7）：当年认为
        rst_10054 由爆发窗体积触发（~110-130 帧/窗）。pages 波到点整体释放；per-stock 波为漏斗：
        每窗最多 _STAGED_WAVE3_BATCH_IDS 个 ids 经持久游标 _staged_pool_cursor
        轮转取片（zt/theme/detail 同片同步），批间隔 ≥35s（锚定实际释放时刻，
        防停顿后多批连发并窗超阈），全池轮完即收（staged_cycle_done 事件）。
        会话死亡未完成轮转计 staged_dropped_n（fail-visible，下会话续游标）。"""
        if not self._staged_waves:
            return
        released = 0
        for wave in list(self._staged_waves):
            if wave.get("kind") == "perstock":
                if now < wave["next_at"] or wave["remaining"] <= 0:
                    continue
                pool = wave["pool"]
                n_pool = len(pool)
                batch = min(self._STAGED_WAVE3_BATCH_IDS, wave["remaining"])
                start = self._staged_pool_cursor % n_pool
                ids = pool[start:start + batch]
                if len(ids) < batch:   # 尾部回绕接片首
                    ids = ids + pool[:batch - len(ids)]
                self._staged_pool_cursor = (self._staged_pool_cursor + batch) % n_pool
                ids_n = 0
                for flag, fn in ((wave["zt"], self._queue_zt_reason_new),
                                 (wave["theme"], self._queue_theme_new),
                                 (wave["detail"], self._queue_detail_new)):
                    if flag and ids:
                        fn(list(ids))
                        ids_n += len(ids)
                wave["remaining"] -= batch
                wave["next_at"] = now + self._STAGED_WAVE3_SPACING_S
                released += ids_n
                self._stats["staged_funnel_batches"] = self._stats.get(
                    "staged_funnel_batches", 0) + 1
                self._emit(KplEvent(type="staged_release", ts=time.time(),
                                    kind="perstock", ids=ids_n, batch=batch,
                                    at_s=round(now - self._staged_t0, 1)))
                if wave["remaining"] <= 0:
                    self._staged_waves.remove(wave)
                    self._emit(KplEvent(type="staged_cycle_done", ts=time.time(),
                                        cursor=self._staged_pool_cursor,
                                        at_s=round(now - self._staged_t0, 1)))
                continue
            # pages 波：到点整体释放（release_at）或 failsafe 强制清空
            if now < wave["release_at"] and now < wave["failsafe_at"]:
                continue
            frames = wave.get("frames") or []
            if frames:
                self._pending_setup_frames.extend(frames)
            self._staged_waves.remove(wave)
            released += len(frames)
            self._emit(KplEvent(type="staged_release", ts=time.time(),
                                kind=wave.get("kind"), frames=len(frames), ids=0,
                                at_s=round(now - self._staged_t0, 1)))
        if released:
            self._stats["staged_released_n"] = self._stats.get("staged_released_n", 0) + released

    def _drain_unsub(self, sock: Any, next_seq: Any) -> None:
        """发送 402/pkg 0x50 UnsubIdReq 退订帧。2026-11-18 用户裁决拆防抖：
        整队按单帧协议上限（_UNSUB_MAX_IDS）分块一次发完，无 ≥5s 间隔/≤1 帧/tick
        限制（App 屏 onPause 即发 402，无防抖）；会话级帧预算（红线 10 频控预算）
        保留。send 失败 fail-fast 结束会话重连。"""
        if not self._unsub_enabled or not self._pending_unsub:
            return
        while self._pending_unsub:
            if self._unsub_frames_sent >= self._UNSUB_MAX_FRAMES:
                dropped = len(self._pending_unsub)
                self._pending_unsub = []
                self._stats["unsub_budget_exhausted_n"] = \
                    self._stats.get("unsub_budget_exhausted_n", 0) + 1
                self._stats["unsub_budget_dropped_n"] = \
                    self._stats.get("unsub_budget_dropped_n", 0) + dropped
                self._emit(KplEvent(type="sub_unsub_budget_exhausted", ts=time.time(),
                                    dropped=dropped, sent=self._unsub_frames_sent,
                                    session=self._session_no))
                return   # 会话级帧预算耗尽（m6，频控预算非门控）：放弃本会话剩余退订
                         # （在订面残留随会话重建归零），清队放行订阅面背压——积队会让
                         # zt_reason 车道停发至会话结束
            ids = self._pending_unsub[:self._UNSUB_MAX_IDS]
            self._pending_unsub = self._pending_unsub[self._UNSUB_MAX_IDS:]
            req = proto.build_unsub_id_req_pb(ids)
            enc = self._codec.enc(req)
            unsub_seq = next_seq()
            frame = proto.build_frame(proto.CMD_UNSUB, unsub_seq, enc or req, d=0,
                                      encrypted=bool(enc), pkg=proto.PKG_UNSUB)
            self._dbg("C", frame)
            try:
                sock.sendall(frame)
            except OSError as exc:
                self._pending_unsub[:0] = ids   # 回队头留痕（会话即将结束重建）
                self._err(f"402 unsub send failed: {exc}")
                self._emit(KplEvent(type="sub_unsub_dropped", ts=time.time(),
                                    sub_ids=ids, session=self._session_no, error=str(exc)))
                raise   # 2026-11-18 拆 _sock_dead：fail-fast 重连
            self._unsub_frames_sent += 1
            self._unsub_seq_ids[unsub_seq] = list(ids)   # kind5 ack 按 seq 回填 subIds
            self._stats["unsub_sent_n"] = self._stats.get("unsub_sent_n", 0) + 1
            self._emit(KplEvent(type="sub_unsub", ts=time.time(), sub_ids=ids,
                                session=self._session_no))

    def _dispatch(self, fr: Dict[str, Any], *, sender: Any = None, next_seq: Any = None) -> None:
        if fr.get("fmt") == "heartbeat":
            # kind1 心跳（pkg 0x10）：App SocketReaderThread msg22 同款 skip，
            # 无 cmd 键，计数不路由（review M1：避免 fr["cmd"] KeyError 杀会话）
            self._stats["heartbeat_n"] = self._stats.get("heartbeat_n", 0) + 1
            return
        cmd = fr["cmd"]
        payload = fr.get("payload", b"")
        # 订阅注册表观测（2026-11-17 P1）：echo/unsub_ack 捕获 attr2/attr3；
        # 推送 topic 命中率只记录不改路由（dispatch 仍按 cmd，方案 §4 P1）
        if fr.get("fmt") in ("echo", "unsub_ack"):
            self._capture_sub_ack(fr)
        elif fr.get("fmt") == "push":
            self._sub_registry.on_push_topic(fr.get("ext_raw") or b"")
        if cmd == proto.CMD_RESUB_NT:
            self._handle_resub_nt(payload, dec_payload=self._dec_if_flags(payload, fr))
            return
        if cmd == proto.CMD_ERROR:
            err = proto.parse_err_resp(payload)
            self._session_err_code = err.get("code")   # 死因观测（纯记录，不改路由）
            # 2026-11-18 根因定位：ErrResp msg 全文透出 status.last_err_resp
            # （独立字段：close 消息会覆盖 last_error）
            self._stats["last_err_resp"] = f"code={err.get('code')} msg={err.get('msg')!r}"
            self._err(f"server error: {err}")
            self._emit(KplEvent(type="error", ts=time.time(), server=err))
            # 211 熔断：未决批期间收 ErrResp → 本会话回退单帧（保守归因，
            # 探针未钉死前不拿生产会话赌批信封语义）
            if self._sub_batch_active() and self._sub_registry.unacked_batches():
                self._batch_fallback(f"server_error:{err}")
            return
        if cmd == proto.CMD_ERROR_NT:
            # 110 错误通知通道（2026-11-17 211 探针实弹定案）：payload=ErrResp
            # {code,msg} GCM 加密；批量被拒项逐项下发 2000（非致命，会话存活）。
            # fail-visible 解析上报，不静默当 raw；无 seq 无法归因到项，只计数。
            dec = self._dec_if_flags(payload, fr)
            err = proto.parse_err_resp(dec)
            self._session_err_code = err.get("code")   # 死因观测（纯记录）
            self._stats["err_nt_n"] = self._stats.get("err_nt_n", 0) + 1
            self._err(f"server error nt(110): {err}")
            self._emit(KplEvent(type="error", ts=time.time(), server=err, channel=110))
            return
        if cmd == proto.CMD_ANTI_CHEAT:
            # 261 反作弊轮：读侧解密与 cmd 无关（App SocketReaderThread：flags enc=1 → DEC），
            # 解密失败回退原载荷由长度护栏 fail-visible；EXEC 注入作答（2026-11-08）
            self._answer_anti_cheat(self._dec_if_flags(payload, fr),
                                    sender=sender, next_seq=next_seq)
            return
        if cmd == proto.CMD_HQ_ID_LIST:
            dec = self._codec.dec(payload.hex()) if payload else None
            if not dec:
                self._err(f"3006 push decode failed ({len(payload)}B)")
                return
            quotes = proto.parse_index_simple_quotes(dec)
            self._note_push_ids(quotes)   # §3.15 (i)：3006 union 观测
            self._stats["pushes"] += 1
            self._emit(KplEvent(type="stock_quotes", ts=time.time(),
                                source="push" if fr.get("fmt") == "push" else "resp",
                                **quotes))
            return
        if cmd == proto.CMD_HQ_REASONS:
            # 2203 涨停原因推送（试点）：dec/解析 fail-visible，不静默丢弃
            dec = self._codec.dec(payload.hex()) if payload else None
            if not dec:
                self._err(f"2203 push decode failed ({len(payload)}B)")
                self._emit(KplEvent(type="zt_reasons_error", ts=time.time(), cmd=cmd,
                                    reason="push decode failed", payload_len=len(payload)))
                return
            try:
                data = proto.parse_hq_reasons_resp(dec)
            except Exception as exc:
                self._err(f"2203 parse error: {exc}")
                self._emit(KplEvent(type="zt_reasons_error", ts=time.time(), cmd=cmd,
                                    reason=f"parse error: {exc}", payload_len=len(payload)))
                return
            self._stats["pushes"] += 1
            sid = str(data.get("stock_id") or "").strip()
            if sid:
                self._zt_reason_snap[sid] = {**data, "ts": time.time()}
                # 推送即落库（AGENTS §1.2-8/2026-11-10 用户裁决）：不再等盘后轮询
                self._persist_corpus("reason", {"reasons": {
                    sid: {**data, "ts": time.time()}}})
                self._on_zt_reason_arrived(sid)   # 在订股快照到流：释放槽位并退订
            self._emit(KplEvent(type="zt_reasons", ts=time.time(), cmd=cmd,
                                source="push" if fr.get("fmt") == "push" else "resp", **data))
            return
        if cmd == proto.CMD_STOCK_RELATED_THEME:
            # 2013 题材库热度推送（2026-11-08 题材龙头语料）：与 2203 分支同款
            # dec/解析 fail-visible，不静默丢弃
            dec = self._codec.dec(payload.hex()) if payload else None
            if not dec:
                self._err(f"2013 push decode failed ({len(payload)}B)")
                self._emit(KplEvent(type="theme_heat_error", ts=time.time(), cmd=cmd,
                                    reason="push decode failed", payload_len=len(payload)))
                return
            try:
                data = proto.parse_stock_related_theme_resp(dec)
            except Exception as exc:
                self._err(f"2013 parse error: {exc}")
                self._emit(KplEvent(type="theme_heat_error", ts=time.time(), cmd=cmd,
                                    reason=f"parse error: {exc}", payload_len=len(payload)))
                return
            self._stats["pushes"] += 1
            sid = str(data.get("stock_id") or "").strip()
            if sid:
                self._theme_snap[sid] = {**data, "ts": time.time()}
                self._on_theme_arrived(sid)   # 2026-12-03 走 B：释放在订位并退订补位
                # 推送即落库（2026-11-10 用户裁决）：不再等盘后轮询
                self._persist_corpus("theme", {"items": [
                    {**data, "ts": time.time()}]})
            self._emit(KplEvent(type="theme_heat", ts=time.time(), cmd=cmd,
                                source="push" if fr.get("fmt") == "push" else "resp",
                                stock_id=sid, themes=data.get("themes") or []))
            return
        if cmd in DETAIL_EVENT_NAMES:
            # 个股详情四通道推送（2026-11-11 ④）：dec/解析 fail-visible，不静默丢弃；
            # 解析成功 → snap 更新 + 即时落库（单写者=采集线程，失败不阻断收流）
            dec = self._codec.dec(payload.hex()) if payload else None
            if not dec:
                self._err(f"{cmd} detail push decode failed ({len(payload)}B)")
                self._emit(KplEvent(type="stock_detail_error", ts=time.time(), cmd=cmd,
                                    reason="push decode failed", payload_len=len(payload)))
                return
            parser = DETAIL_PARSERS[cmd]
            try:
                data = parser(dec)
            except Exception as exc:
                self._err(f"{cmd} detail parse error: {exc}")
                self._emit(KplEvent(type="stock_detail_error", ts=time.time(), cmd=cmd,
                                    reason=f"parse error: {exc}", payload_len=len(payload)))
                return
            self._stats["pushes"] += 1
            lane = DETAIL_LANE_BY_CMD[cmd]
            sid = str(data.get("stock_id") or "").strip()
            if lane == "bdo" and sid:
                # 2014 单股聚合（原始值 sum 仅审计保留，合同向后兼容；2026-11-11 实弹值裁决追加
                # 尾条派生聚合 *_yuan：zt_tur=封单额级值、buy/sell=当日累计——sum 无意义，
                # 展示口径取尾条最新态；换算单一出口=协议层 bdo_aggregate_last（复用
                # BDO_TUR_DIVISOR）。2026-11-11 评审 major-1：异形帧字段可能透传 bytes，
                # 无守卫算术会抛 TypeError 杀收流会话（重连螺旋形态，§1.2-9）——聚合失败
                # fail-visible 并按无聚合值落库；bdo_aggregate_last 防御式实现，异形帧返回
                # {} → *_yuan 缺位，叙事整股缺席（不补 0）。
                try:
                    agg = {k: sum((it.get(k) or 0) for it in (data.get("items") or [])
                                  if isinstance(it, dict))
                           for k in ("zt_tur", "buy_tur", "sell_tur")}
                    agg.update(proto.bdo_aggregate_last(data))
                except Exception as exc:
                    self._err(f"2014 aggregate failed: {exc}")
                    self._emit(KplEvent(type="stock_detail_error", ts=time.time(), cmd=cmd,
                                        reason=f"aggregate failed: {exc}"))
                    agg = {}
                data = {**data, **agg}
            if sid:
                self._detail_snaps[lane][sid] = {**data, "ts": time.time()}
                # 推送即落库（合同同 2203/2013；bdo_/bf_/abn_/rplate_ 前缀日档）
                self._persist_corpus(lane, {"items": [{**data, "ts": time.time()}]})
            else:
                # 2026-11-11 评审 minor-5：sid 缺位与 decode/parse 失败同款 fail-visible
                self._emit(KplEvent(type="stock_detail_error", ts=time.time(), cmd=cmd,
                                    reason="missing_stock_id", payload_len=len(dec)))
            self._emit(KplEvent(type=DETAIL_EVENT_NAMES[cmd], ts=time.time(), cmd=cmd,
                                source="push" if fr.get("fmt") == "push" else "resp",
                                **{k: v for k, v in data.items()
                                   if k not in ("type", "ts", "cmd")}))
            return
        if cmd == proto.CMD_PLATE_STOCK_QUOTAS:
            # 2501 板块股票池实时名单（App 板块详情页实时态源）：dec/解析 fail-visible，
            # 不静默丢弃；快照按 plate_id 保留最近帧 + 事件广播（读口/WS 消费）
            dec = self._codec.dec(payload.hex()) if payload else None
            if not dec:
                self._err(f"2501 push decode failed ({len(payload)}B)")
                self._emit(KplEvent(type="plate_stocks_error", ts=time.time(), cmd=cmd,
                                    reason="push decode failed", payload_len=len(payload)))
                return
            try:
                data = proto.parse_plate_stock_quotas_list(dec)
            except Exception as exc:  # fail-visible：解析异常不静默丢弃
                self._err(f"2501 parse error: {exc}")
                self._emit(KplEvent(type="plate_stocks_error", ts=time.time(), cmd=cmd,
                                    reason=f"parse error: {exc}", payload_len=len(payload)))
                return
            self._stats["pushes"] += 1
            pid = str(data.get("plate_id") or "").strip()
            if pid:
                # 页合并快照（start → items；读口按 start 升序拼接，扫页覆盖状态透出）
                snap = self._plate_stocks_snap.setdefault(
                    pid, {"pages": {}, "indexes": {}, "total": 0, "days": [],
                          "state": None, "ts": 0.0})
                # 页快照分帧形态（items 打包序=实测显示序；f21 位次实测恒等 0..n-1）：
                # - 重请求应答帧=整页覆盖（成员与池序的权威同步；按位次跨代累积
                #   会因池序漂移残留幽灵行，故不累积）
                # - 稀疏增量推送帧=按 stock_id 原位更新页内行 quotas，不增删行、
                #   不动页序（推送帧只含变更行子集，整页覆盖会把首页砸成残缺
                #   子集，页满度逐帧抖动）；新成员/池序漂移由下一次应答帧整页纠正
                st = int(data.get("start") or 0)
                if fr.get("fmt") == "push" and snap["pages"] and data.get("items"):
                    upd = {str(it.get("stock_id") or "").strip(): it
                           for it in data["items"]}
                    upd.pop("", None)
                    for pst, page in snap["pages"].items():
                        snap["pages"][pst] = [
                            upd.get(str(it.get("stock_id") or "").strip(), it)
                            for it in page]
                    snap.pop("last_empty_seen", None)
                elif data.get("items"):
                    snap["pages"][st] = data["items"]
                    snap["indexes"][st] = data.get("indexes") or []
                    snap.pop("last_empty_seen", None)
                elif st in snap["pages"]:
                    # 空帧抑制（2103 同款）：保留最后非空页，空帧时刻留痕
                    snap["last_empty_seen"] = time.time()
                elif not snap["pages"]:
                    snap["pages"][st] = []
                    snap["indexes"][st] = []
                snap["top_stock_ids"] = data.get("top_stock_ids") or snap.get("top_stock_ids") or []
                snap["index_names"] = data.get("index_names") or snap.get("index_names") or []
                snap["extra_fields"] = data.get("extra_fields")
                snap["total"] = int(data.get("total") or snap["total"])
                snap["days"] = data.get("days") or snap["days"]
                snap["state"] = data.get("state")
                snap["ts"] = time.time()
                total = snap["total"]
                if total:
                    # 池收缩：越界旧页丢弃（不伪装仍在册）；有效 start 上限= ceil(total/页)×页
                    bound = max(1, math.ceil(total / self._plate_page_size)) * self._plate_page_size
                    for st in [s for s in list(snap["pages"]) if s >= bound]:
                        del snap["pages"][st]
            else:
                # plate_id 缺位与 decode/parse 失败同款 fail-visible（不伪装、不丢弃 items）
                self._emit(KplEvent(type="plate_stocks_error", ts=time.time(), cmd=cmd,
                                    reason="missing_plate_id",
                                    items_n=len(data.get("items") or [])))
            _mv = self._plate_stocks_merged(str(data.get("plate_id") or "")) or {}
            self._emit(KplEvent(type="plate_stocks", ts=time.time(),
                                source="push" if fr.get("fmt") == "push" else "resp",
                                zt_map=self.zt_stock_map(),
                                zt_rank=_mv.get("zt_rank") or {},
                                merged_items=_mv.get("items") or [],
                                **data))
            return
        if cmd == proto.CMD_GROUP_QUOTAS:
            dec = self._codec.dec(payload.hex()) if payload else None
            if not dec:
                self._err(f"3001 push decode failed ({len(payload)}B)")
                return
            quotes = proto.parse_group_quotas(dec)
            self._note_push_ids(quotes)   # §3.15 (i)：3001 union 观测
            self._stats["pushes"] += 1
            self._emit(KplEvent(type="quotes", ts=time.time(),
                                source="push" if fr.get("fmt") == "push" else "poll",
                                **quotes))
            return
        if cmd in (proto.CMD_PLATE_LIST, proto.CMD_STOCK_LIST, proto.CMD_HK_LIST):
            dec = self._codec.dec(payload.hex()) if payload else None
            if not dec:
                self._err(f"{cmd} version frame decode failed ({len(payload)}B)")
                return
            info = proto.parse_version_resp(dec)
            self._emit(KplEvent(type="version", ts=time.time(), cmd=cmd, **info))
            return
        if cmd in daban.DABAN_RESP_PARSERS or cmd in lhb.LHB_RESP_PARSERS:
            parser = daban.DABAN_RESP_PARSERS.get(cmd) or lhb.LHB_RESP_PARSERS[cmd]
            dec = self._codec.dec(payload.hex()) if payload else None
            if not dec:
                self._err(f"{cmd} daban push decode failed ({len(payload)}B)")
                self._emit(KplEvent(type="daban_error", ts=time.time(), cmd=cmd,
                                    reason="push decode failed", payload_len=len(payload)))
                return
            try:
                data = parser(dec)
            except Exception as exc:  # fail-visible：解析异常不静默丢弃
                self._err(f"{cmd} daban parse error: {exc}")
                self._emit(KplEvent(type="daban_error", ts=time.time(), cmd=cmd,
                                    reason=f"parse error: {exc}", payload_len=len(payload)))
                return
            self._stats["pushes"] += 1
            if cmd == daban.CMD_DABAN_STOCK_LIST:
                # 2103 按页缓存（pidType→index→页快照）：推送页固定 30 行，读口按 index 合并。
                # 空帧抑制（2026-10-28 盘中实测）：风向标页上游在列表重建窗口高频回空帧
                # （35s 内 14 帧 Resp，12 空/2 满 25 项），无条件覆盖会让读口绝大多数时间为空；
                # 故空帧不覆盖非空页缓存（仅刷 ts + 记 last_empty_seen），真清空（盘后）随
                # 日期切换/采集重启自然重置。
                # 空帧判据（观测与缓存抑制同源）：items 无任何带非空 stock_id 的条目
                valid = any(isinstance(it, dict)
                            and str(it.get("stock_id") or "").strip()
                            for it in (data.get("items") or []))
                if self._daban_refresh:
                    # 应答观测：页应答计入本周期；空帧单独计数
                    self._daban_refresh_stats["cycle_pages"] += 1
                    if not valid:
                        self._daban_refresh_stats["empty_frames"] += 1
                try:
                    pid = int(data.get("pid_type", 0))
                    idx = int(data.get("index", 0))
                    if pid == 8:
                        # 链通道帧到达时刻（断流跃迁观测原料，_check_chain_stale 消费）
                        self._chain_last_frame_at = time.time()
                    # 越界页淘汰：池收缩（新帧 maxSize 变小）时，旧代高序页留在缓存
                    # 会与当前代页拼成假完整 burst，把已掉出成员当在池（空帧抑制
                    # 在淘汰之后判定，不阻断淘汰）。
                    ms = data.get("max_size")
                    if isinstance(ms, (int, float)) and ms > 0:
                        page_size = max(self._daban_list_page_size, 1)
                        evict_from = (-(-int(ms) // page_size)) * page_size
                        pages_pid = self._daban_lists.get(pid) or {}
                        for stale_idx in [i for i in pages_pid
                                          if isinstance(i, int) and i >= evict_from]:
                            pages_pid.pop(stale_idx, None)
                    new_items = data.get("items") or []
                    prev = self._daban_lists.get(pid, {}).get(idx)
                    if not valid and prev and (prev.get("items") or []):
                        kept = dict(prev)
                        kept["ts"] = time.time()
                        kept["last_empty_seen"] = time.time()
                        # content_ts 不动：空帧回包无新内容，页内容时刻保持最后一次非空回包
                        self._daban_lists.setdefault(pid, {})[idx] = kept
                    else:
                        self._daban_lists.setdefault(pid, {})[idx] = {
                            **data, "ts": time.time(),
                            "content_ts": time.time()}   # 非抑制回包=内容时刻推进
                    # 板块涨停家数源（2026-12-17 用户裁决：左侧板块列表涨停列弃
                    # 2120 窗口帧聚合——帧为排序窗口切片非全量，计数欠数且抖动；
                    # 改当日曾封口径=涨停池 pid1 ∪ 炸板池 pid2 按 plate_id 并集）
                    if pid in (1, 2):
                        self._emit(KplEvent(type="zt_counts", ts=time.time(),
                                            **self.zt_counts_by_plate()))
                except (TypeError, ValueError):
                    pass
                if int(data.get("pid_type", 0) or 0) == 1:
                    # 当日曾封归属留存（成员并集内存版）：炸板股掉入 pid=2 后
                    # quotas[21] 上游清空，板块涨停家数（曾封口径）用它兑底
                    today = self._today_cn()
                    if self._pool_seen_plate.get("date") != today:
                        self._pool_seen_plate = {"date": today, "map": {}}
                    for it in new_items:
                        sid = str((it or {}).get("stock_id") or "").strip()
                        pl = str((it or {}).get("plate_id") or "").strip()
                        if sid and pl:
                            self._pool_seen_plate["map"][sid] = pl
                if int(data.get("pid_type", 0) or 0) == 8 and new_items:
                    # 竞价过程事实序列（2026-11-16 事实采集裁决；2026-11-18 拆窗门控
                    # → **2026-11-23 用户裁决反转：仅竞价时段落库**——连续竞价时段
                    # pid=8 推送无派生价值（11-20 实测全天 tick 97% 在窗外纯占库），
                    # 落库窗 [09:15,09:27) 门在 archive_bidding_series（窗外推送
                    # 照收零节流 + out_window_n 计数留痕）。失败不阻断收流。
                    try:
                        self._persist_corpus("bid_series", self.get_daban_list(8))
                    except Exception as exc:   # noqa: BLE001 — 落库失败不阻断收流
                        self._corpus_persist_stats["bid_series_fail"] = \
                            self._corpus_persist_stats.get("bid_series_fail", 0) + 1
                        self._err(f"bid_series persist failed: {exc}")
                if self._zt_reason_subs:
                    # 2203 单股按需钩子：涨停池（pid=1）页成员入待取队列；页日期早于
                    # 当日=上一交易日成员（快照回旧日详情），不入队只计数
                    try:
                        if int(data.get("pid_type", 0)) == 1:
                            pool_items = data.get("items") or []
                            if pool_items:
                                page_date = str(data.get("date") or "").strip()
                                if page_date and page_date != self._today_cn():
                                    self._stats["zt_reason_stale_page_skips"] = \
                                        self._stats.get("zt_reason_stale_page_skips", 0) + 1
                                else:
                                    self._queue_zt_reason_new(
                                        [str(it.get("stock_id") or "").strip() for it in pool_items])
                    except (TypeError, ValueError):
                        pass
                if self._theme_subs:
                    # 2013 同款钩子：涨停池当日页成员入待取队列；页日期早于当日=
                    # 上一交易日成员（热度快照回旧日），不入队只计数（同 2203）
                    try:
                        if int(data.get("pid_type", 0)) == 1:
                            pool_items = data.get("items") or []
                            if pool_items:
                                page_date = str(data.get("date") or "").strip()
                                if page_date and page_date != self._today_cn():
                                    self._stats["theme_stale_page_skips"] = \
                                        self._stats.get("theme_stale_page_skips", 0) + 1
                                else:
                                    self._queue_theme_new(
                                        [str(it.get("stock_id") or "").strip() for it in pool_items])
                    except (TypeError, ValueError):
                        pass
                if self._stock_detail_subs:
                    # 详情四通道同款钩子：涨停池新入池成员自动补订（2014/2202/2030/2010）
                    try:
                        if int(data.get("pid_type", 0)) == 1:
                            pool_items = data.get("items") or []
                            if pool_items:
                                self._queue_detail_new(
                                    [str(it.get("stock_id") or "").strip() for it in pool_items])
                    except (TypeError, ValueError):
                        pass
                # 402 退订 diff（2026-11-17 P2，flag 门控）：pid=1 页更新后
                # 池成员收缩 → 已 ack 且 key 不在保留面的 per-stock 订阅入退订队
                try:
                    if int(data.get("pid_type", 0)) == 1:
                        self._sync_unsub_surface()
                except (TypeError, ValueError):
                    pass
            event_type = DABAN_EVENT_NAMES.get(cmd) or LHB_EVENT_NAMES.get(cmd, "daban")
            if cmd == daban.CMD_FORECAST_LHB:
                # 2112 空帧抑制（同 2103/3004 规；2026-10-29 午间实测：休市推流
                # total=96/items=[]，直覆盖会冲掉盘中非空快照）：items 空 && total>0
                # 视为空推流不覆盖；total=0 才是服务端语义清空，正常覆盖
                new_fc_items = data.get("items") or []
                prev_fc = self._lhb_forecast_snap
                if (not new_fc_items and (data.get("total") or 0) > 0
                        and prev_fc and (prev_fc.get("items") or [])):
                    kept_fc = dict(prev_fc)
                    kept_fc["ts"] = time.time()
                    kept_fc["last_empty_seen"] = time.time()
                    self._lhb_forecast_snap = kept_fc
                else:
                    self._lhb_forecast_snap = {**data, "ts": time.time()}
                if new_fc_items:
                    # 推送即落库（2026-11-11 ③）：2112 非空帧即时写 fc_ 日档（单写者，
                    # 失败不阻断收流）；空帧已抑制不落库（空帧写也只是浪费一次写）
                    self._persist_corpus("fc", {"items": [
                        {**it, "ts": time.time()} for it in new_fc_items
                        if isinstance(it, dict)]})
            elif cmd in (lhb.CMD_REALTIME_LHB_SUB, lhb.CMD_REALTIME_LHB_RANGE):
                # 3004/3101 空帧抑制（同 2103 规）：空 items 不覆盖非空快照
                new_items = data.get("items") or []
                prev = self._lhb_realtime_snap
                if not new_items and prev and (prev.get("items") or []):
                    kept = dict(prev)
                    kept["ts"] = time.time()
                    kept["last_empty_seen"] = time.time()
                    self._lhb_realtime_snap = kept
                else:
                    self._lhb_realtime_snap = {**data, "ts": time.time()}
                if new_items:
                    # 推送即落库（2026-11-11 ③）：3004/3101 非空帧即时写 rt_ 日档
                    self._persist_corpus("rt", {"items": [
                        {**it, "ts": time.time()} for it in new_items
                        if isinstance(it, dict)]})
            self._emit(KplEvent(type=event_type, ts=time.time(), cmd=cmd,
                                source="push" if fr.get("fmt") == "push" else "resp", **data))
            return
        # 其他 cmd：fail-visible 记录原始帧（截断）
        self._emit(KplEvent(type="raw", ts=time.time(), cmd=cmd,
                            payload_hex=payload[:64].hex(), payload_len=len(payload)))
