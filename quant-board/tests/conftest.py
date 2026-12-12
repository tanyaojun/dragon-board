from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_MONGODB_DATABASE = "dragon_board_test"

# ── pytest 环境强制：必须先于任何 backend import（settings._load_env_file 只补缺
#    不覆盖，此处先写死 os.environ 即可压过 .env.local 的生产配置）。
#    硬约束：pytest 所有读写删库动作只允许落在 dragon_board_test 测试库。──
os.environ["QUANT_BOARD_STORAGE_BACKEND"] = "mongodb"
os.environ["QUANT_BOARD_MONGODB_URI"] = "mongodb://127.0.0.1:27017"
os.environ["QUANT_BOARD_MONGODB_DATABASE"] = TEST_MONGODB_DATABASE
os.environ["QUANT_BOARD_MONGODB_CONNECT_TIMEOUT_MS"] = "2000"
os.environ["QUANT_BOARD_MONGODB_SERVER_SELECTION_TIMEOUT_MS"] = "2000"
os.environ["QUANT_BOARD_MONGODB_SOCKET_TIMEOUT_MS"] = "30000"
# 测试专属 Redis 前缀，避免污染生产读口缓存键
os.environ["QUANT_BOARD_REDIS_KEY_PREFIX"] = "hellobiga:dragon-board:pytest"
# 2026-09-29 sqlite 链退役：不再注入任何 sqlite URL（pytest 全量不创建/触碰 sqlite 文件）

# 2026-10-10 jev 真实通道隔离（红线 §1.2.7）：pytest 进程禁带任何真实 jev 凭据。
# settings._load_env_file 只补缺不覆盖，此处先写死空值即可压过 .env.local 的生产 key；
# 否则 _dispatch_jev 检测到 JEV_TYPESAFE_KEY 会绕过测试 monkeypatch 直连真实模型。
os.environ["JEV_TYPESAFE_KEY"] = ""
os.environ["JEV_CF_TOKEN"] = ""
os.environ.pop("JEV_TYPESAFE_PROXY", None)
os.environ.pop("JEV_CF_ACCOUNT", None)

# 2026-11-18 试盘昨涨幅采集通道隔离：pytest 禁真 TDX 日线外呼（archiver 挂载的
# prevPct 通道在宇宙非空时会真 fetch_daily_bars；collect_prev_day_pct 由单测
# monkeypatch 覆盖，红线 §1.2.7 同款零外呼纪律）。
os.environ["KPL_PREV_PCT_ENABLED"] = "0"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

# 目录（模块/方案专项维度）→ marker 映射；类型维度（unit/integration）按文件
# 是否 import fastapi.testclient 自动判定
_DIR_MARKERS = {
    "ranktrend": "ranktrend",
    "theme": "theme",
    "snapshot": "snapshot",
    "snapshot_collector": "collector",
    "hotlist": "hotlist",
    "market": "market",
    "backtest": "backtest",
    "optimization": "optimization",
    "storage": "storage",
    "platform": "platform",
    "research": "research",
}

_import_scan_cache: dict[Path, bool] = {}


def _uses_testclient(path: Path) -> bool:
    if path in _import_scan_cache:
        return _import_scan_cache[path]
    uses = False
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        tree = None
    for node in ast.walk(tree) if tree else []:
        if isinstance(node, ast.Import):
            if any(alias.name == "fastapi.testclient" for alias in node.names):
                uses = True
                break
        elif isinstance(node, ast.ImportFrom) and node.module == "fastapi.testclient":
            uses = True
            break
    _import_scan_cache[path] = uses
    return uses


def pytest_collection_modifyitems(config, items):
    tests_root = ROOT / "tests"
    for item in items:
        path = Path(str(item.fspath))
        try:
            rel = path.relative_to(tests_root)
        except ValueError:
            continue
        parts = rel.parts
        if len(parts) > 1 and parts[0] in _DIR_MARKERS:
            item.add_marker(_DIR_MARKERS[parts[0]])
        item.add_marker("integration" if _uses_testclient(tests_root / rel) else "unit")


@pytest.fixture(autouse=True)
def _forbid_real_jev_calls(monkeypatch):
    """硬护栏（AGENTS §1.2-7）：任何测试触发真实 jev 端点立即显式失败，
    而不是默默烧 token。漏 mock 的测试在此拦下（fail-visible）。
    拦两处传输：模块级 urlopen 与 jev_client._CF_OPENER（CF 通道自持系统代理链
    opener，不经模块级 urlopen）。"""
    import urllib.request as _urllib_request

    real_urlopen = _urllib_request.urlopen

    def _reject_jev_url(url):
        if any(host in url for host in ("api.cloudflare.com", "gateway.ai.cloudflare.com")):
            raise AssertionError(
                f"测试禁止真实 jev 调用（AGENTS §1.2-7）：必须 monkeypatch call_jev。url={url[:120]}")

    def _guarded_urlopen(req, *args, **kwargs):
        _reject_jev_url(req.full_url if isinstance(req, _urllib_request.Request) else str(req))
        return real_urlopen(req, *args, **kwargs)

    monkeypatch.setattr(_urllib_request, "urlopen", _guarded_urlopen)

    from backend.services.jev import jev_client as _jev_client
    real_opener_open = _jev_client._CF_OPENER.open

    def _guarded_opener_open(req, *args, **kwargs):
        _reject_jev_url(req.full_url if isinstance(req, _urllib_request.Request) else str(req))
        return real_opener_open(req, *args, **kwargs)

    monkeypatch.setattr(_jev_client._CF_OPENER, "open", _guarded_opener_open)
    yield


@pytest.fixture(autouse=True)
def _forbid_real_tencent_calls(monkeypatch):
    """硬护栏（AGENTS §1.2-9 频控红线，2026-11-15 评审 P1 根治）：测试禁真连
    腾讯行情（qt/ifzq.gtimg.cn）。竞价补源/竞昨比原料漏 mock 时显式失败，
    而非静默烧外部源预算（东财封 IP 既判案例同款纪律）。需要模拟行情的用例
    自行 monkeypatch get_auction_snapshot_tencent / get_daban_prev_day_basis。"""
    import urllib.request as _urllib_request

    real_urlopen = _urllib_request.urlopen

    def _guarded_urlopen(req, *args, **kwargs):
        url = req.full_url if isinstance(req, _urllib_request.Request) else str(req)
        if any(host in url for host in ("qt.gtimg.cn", "ifzq.gtimg.cn")):
            raise AssertionError(
                f"测试禁止真连腾讯行情（AGENTS §1.2-9）：必须 monkeypatch 补源/原料。url={url[:120]}")
        return real_urlopen(req, *args, **kwargs)

    monkeypatch.setattr(_urllib_request, "urlopen", _guarded_urlopen)
    yield


@pytest.fixture(autouse=True)
def _slot_true_ladder_offline_guard(monkeypatch):
    """硬护栏（AGENTS §1.2-7 延伸，2026-10-22 语料口径修复）：默认把槽位真连板现查打成空。

    compute_and_upsert_for_slot/day 的真连板供给解析器在「历史日回放」路径会按日查
    THS 连板层（_fetch_true_ladder）——不设护栏的话，任何历史日期夹具的槽位计算用例
    都会静默连真实 10jqka。需要模拟现查的用例在自己的 body 里 monkeypatch 覆盖
    （后应用的补丁胜出，见 test_jev_sentiment_compute.test_slot_current_today_uses_live_fetch）。
    同批打 backfill_true_ladder.fetch_many（2026-10-22 review P2-4：回填工具 main 直连
    get_limitup_service，无护栏时未来用例调 fetch_many/main 会静默真连 10jqka）。
    """
    from backend.operations import backfill_true_ladder as _backfill
    from backend.services.jev import jev_sentiment_compute as _v2

    monkeypatch.setattr(_v2, "_fetch_true_ladder", lambda date8: None)
    monkeypatch.setattr(_backfill, "fetch_many", lambda date8_list: {})
    yield


@pytest.fixture(autouse=True)
def _tdx_daily_bars_offline_guard(monkeypatch):
    """硬护栏（AGENTS §1.2-7 延伸）：默认把 TDX 日线/日内棒取数打成空。

    2026-10-16 停牌分辨起，封板链回溯（jiuyan_consecutive_streaks）开始读 TDX 日线
    （区分停牌/断板、补证炸板池缺失日）——不设护栏的话，任何走 N>M 回溯路径的用例都会
    静默连真实通达信节点，单测变慢且结论随上游数据漂移。需要日线的用例在自己的 body 里
    monkeypatch 覆盖（后应用的补丁胜出，见 test_jev_streak_map._suspension_db）。

    **两个模块都要打**：jev_relay_index 是 `from ... import _daily_bars`，在自己模块命名
    空间里持有独立绑定，只补 runner 的那个对它无效（2026-10-16 review 实测：
    test_run_relay_index_day_writes_doc 仍在探真实节点池，5 次外呼）。
    `_intraday_bars` 同族（stock_board_shape_line 的板型行读 5 分钟棒），打 runner 那个。
    """
    from backend.operations import jev_label_jiuyan as _runner
    from backend.operations import jev_relay_index as _relay

    # 真实现在此存档：护栏把模块属性打成空棒，需要测「_daily_bars 自身缓存语义」的用例
    # 从这两个名字取回（见 test_jev_streak_map.test_daily_bars_transient_failure_not_cached）
    _runner._REAL_DAILY_BARS = _runner._daily_bars
    _runner._REAL_INTRADAY_BARS = _runner._intraday_bars
    monkeypatch.setattr(_runner, "_daily_bars", lambda code: [])
    monkeypatch.setattr(_runner, "_intraday_bars", lambda code: [])
    monkeypatch.setattr(_relay, "_daily_bars", lambda code: [])
    _runner._DAILY_BARS_CACHE.clear()
    _runner._INTRA_CACHE.clear()
    yield
    _runner._DAILY_BARS_CACHE.clear()
    _runner._INTRA_CACHE.clear()
    del _runner._REAL_DAILY_BARS
    del _runner._REAL_INTRADAY_BARS


# jev_label_jiuyan 的模块级 IO/叙述缓存（键多为 (dataset, date) 或 code）：pytest 会话内
# 多文件共用进程，同日期不同夹具会互相污染 → 每个用例前后一律清空。
# 2026-10-20 v3.2 审查 P1-1：新增的五个叙事缓存（市场坐标/交易日轴/解析表/昨日板块/THS 池态）
# 必须同批清，否则只有自带 autouse 清理的 test_jev_label_v32_corpus 是隔离的，
# 其余调用 build_pilot_narrative 的文件会串读前一个夹具算出的文本（同日期）。
_JEV_RUNNER_CACHES = (
    "_STREAK_CACHE", "_FACTS_CACHE", "_ADVDEC_CACHE", "_THS_CACHE",
    "_DAILY_BARS_CACHE", "_INTRA_CACHE", "_MKT_COORD_CACHE", "_DATE_AXIS_CACHE", "_JIYAN_EXPOUND_CACHE",
    "_BOARD_PREV_CACHE", "_THS_STATE_CACHE",
    # v3.2b（2026-10-21）：解析首现回溯/板块 T-2 回看的多日轴记忆化
    # （旧单日 `_PREV_TRADING_DATE_CACHE` 已随 D8 回看扩展退役删除）
    "_PREV_TRADING_DATES_CACHE",
)


def _clear_jev_runner_caches(runner) -> None:
    for name in _JEV_RUNNER_CACHES:
        cache = getattr(runner, name, None)
        if cache is not None:
            cache.clear()


@pytest.fixture(autouse=True)
def _clear_io_caches():
    """清 operations/jev_label_jiuyan 的模块级 IO 缓存（_STREAK_CACHE/_FACTS_CACHE/
    _ADVDEC_CACHE/_THS_CACHE/_DAILY_BARS_CACHE/_INTRA_CACHE）——这些缓存按 (dataset, date)
    或 code 键服务于盘后批量，但 pytest 会话内多测试文件共用同一进程，同日期不同夹具会互相污染
    （2026-10-16 streak_map 落地时实测复现：test_jev_streak_map 与
    test_jev_label_raw_material 同用 2026-09-30 夹具串读）。

    _DAILY_BARS_CACHE/_INTRA_CACHE 同批清：2026-10-16 停牌分辨（_traded_dates）开始读
    TDX 日线，漏清会让停牌判定跨用例残留。

    同批清 market_dieban_pool 的东财节流/冷却状态（_em_state）：跨用例残留会让
    后续用例撞上「冷却期内不外呼」而假失败。
    """
    from backend.operations import jev_label_jiuyan as _runner
    from backend.operations import market_dieban_pool as _dieban
    from backend.analysis.hotlist import weak_to_strong as _wzs

    _clear_jev_runner_caches(_runner)
    # 弱转强基线/涨停序列缓存（analysis 层，非 runner 属性，单独清；2026-10-22a）
    _wzs._BASELINE_CACHE.clear()
    _dieban.reset_em_throttle_state()
    yield
    _clear_jev_runner_caches(_runner)
    _wzs._BASELINE_CACHE.clear()
    _dieban.reset_em_throttle_state()


@pytest.fixture(autouse=True)
def _collector_instance_lock_offline(monkeypatch):
    """路由级实例锁离线护栏（2026-11-19 xdist 提速）：run-once/backfill-slots 路由
    会抢真实 Redis 实例锁（key 固定 run-once/backfill-slots，TTL 600s，落在 pytest
    共享前缀）。xdist 多 worker 并发 POST 这两个端点时互相推 409，导致只断言
    200 路径 captured[0] 的用例随机 IndexError（flake 率 2/3 以上）。

    这里把 _acquire_collection_lock 打成 RedisInstanceLock(None, ...) —— 该类本身
    的 None-client 语义就是 fail-open（acquire 恒 True、release 安全），路由代码路径
    完整保留，只是不再跨 worker 抢真锁。锁类自身语义（可抢/不可抢/过期回收/续期）
    仍由 test_snapshot_collector_instance_lock.py 用 fake redis 全覆盖，不受影响。
    """
    from backend.api import snapshot_collector_routes as _routes
    from backend.snapshot_collector.instance_lock import RedisInstanceLock

    monkeypatch.setattr(
        _routes,
        "_acquire_collection_lock",
        lambda lock_name: RedisInstanceLock(None, lock_name),
    )
    yield


@pytest.fixture(scope="session", autouse=True)
def _guard_mongodb_test_database():
    """硬护栏：pytest 会话内配置必须指向 dragon_board_test 的 mongodb 后端，
    Redis 前缀必须是 pytest 专属前缀（2026-09-29 隔离裁决，防生产缓存串写）。"""
    from backend.core.settings import get_settings

    settings = get_settings()
    problems = []
    if settings.storage_backend != "mongodb":
        problems.append(f"storage_backend={settings.storage_backend}")
    if settings.mongodb_database != TEST_MONGODB_DATABASE:
        problems.append(f"mongodb_database={settings.mongodb_database}")
    if not settings.redis_key_prefix.startswith("hellobiga:dragon-board:pytest"):
        problems.append(f"redis_key_prefix={settings.redis_key_prefix}")
    if not settings.mongodb_uri.startswith("mongodb://127.0.0.1"):
        problems.append(f"mongodb_uri={settings.mongodb_uri}")
    if problems:
        pytest.fail(
            "pytest 环境被破坏：" + "；".join(problems)
            + f"（必须 mongodb/{TEST_MONGODB_DATABASE}/pytest 前缀/本机 URI）",
            pytrace=False,
        )
    yield


@pytest.fixture(autouse=True)
def _em_offline_guard(monkeypatch):
    """硬护栏（AGENTS §1.2-7 延伸）：任何测试路径触到真实东财一律离线失败。

    market_dieban_pool.fetch_limit_down_em 走项目直连的 push2ex 客户端（有节流/冷却），
    但测试忘注入假客户端时会静默打真实上游（2026-10-16 实测复现：backfill 健康检查
    用例真连了 push2ex 并拿到 11 家）。此处把客户端单例换成必失败函数，漏 mock 的
    用例在此显式炸掉；需要模拟东财的用例自行 monkeypatch `_em_http_client` 覆盖。
    """
    from backend.operations import market_dieban_pool as _dieban

    def _boom():
        raise AssertionError("测试禁止真实东财请求：必须 monkeypatch mdp._em_http_client")

    monkeypatch.setattr(_dieban, "_em_http_client", _boom)
    yield


@pytest.fixture(autouse=True)
def _akshare_offline_stub(monkeypatch):
    """P1-1 review（2026-10-11）：任何测试路径触到 akshare 一律改为离线失败。

    akshare 已永久作废（AGENTS 红线 10）且百度除权日程源退役：任何测试路径触到
    akshare 一律离线失败（tripwire 防复活）；确需 fake akshare 的用例自行
    monkeypatch.setitem(sys.modules, "akshare", fake) 覆盖本 stub（LIFO 还原）。
    """
    import types

    fake = types.ModuleType("akshare")

    def _offline(*_a, **_k):
        raise RuntimeError("akshare offline stub（测试禁网）")

    for name in ("news_trade_notify_dividend_baidu", "stock_zh_a_hist",
                 "stock_zh_a_hist_tx", "stock_zh_a_daily"):
        setattr(fake, name, _offline)
    monkeypatch.setitem(sys.modules, "akshare", fake)


@pytest.fixture(autouse=True)
def _forbid_real_kpl_http_calls(monkeypatch):
    """硬护栏（AGENTS §1.2-7 延伸，2026-12-12 评审 P1）：测试禁真连 KPL App 接口
    （longhuvip.com）。_post_form 换 httpx 传输后 urllib 护栏不再覆盖该层，漏
    mock 的测试在此显式失败，而非静默真连。注入 MockTransport 的测试放行（假
    传输无外呼）；TestClient（ASGITransport，testserver 域）不在黑名单域。"""
    try:
        import httpx as _httpx
    except ImportError:   # httpx 缺席时无该传输面可拦
        return
    real_send = _httpx.Client.send

    def _guarded_send(self, request, **kwargs):
        if not isinstance(getattr(self, "_transport", None), _httpx.MockTransport) \
                and "longhuvip.com" in str(request.url):
            raise AssertionError(
                "测试禁止真连 KPL 接口（AGENTS §1.2-7）：必须 monkeypatch _post_form"
                f" 或注入 MockTransport。url={str(request.url)[:120]}")
        return real_send(self, request, **kwargs)

    monkeypatch.setattr(_httpx.Client, "send", _guarded_send)
    yield
