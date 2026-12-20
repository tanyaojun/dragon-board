# jev 通道 TLS 握手中断取证与两项韧性修复（2026-12-15）

> 用户报障：题材龙头打标链 12-15 大连热电（600719）`degraded / http_error`，错误码
> `network: URLError: <urlopen error [SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred
> in violation of protocol (_ssl.c:1032)>`。
> 结论先行：**根因在代码之外**——本地代理出口去往 Cloudflare 前置域名的链路在傍晚按
> 连接随机中断，失败全部落在 TLS 握手（请求未发出、零 token，与模型/语料/题目无关）；
> 代码侧另有两处韧性缺口（握手失败无档内重连、调度把「部分 degraded」记成终态），
> 已修。全程取证与验证零 jev 模型调用（红线 7）。

## 1. 现象与库内分布

- 题材龙头链 12-15 时间线（`hotlist_jev_theme_leader_labels.computedAt`）：

  | 时刻 | 档 | 结果 |
  | --- | --- | --- |
  | 17:30:00 | 首跑 14 档 | 12 ok / 2 degraded（run 状态档 `degraded=2`，`attempts=1 / lastOk=True`） |
  | 17:31:50→17:32:43 | 固态电池板块档 | 5 次尝试（退避 2/5/15/30s）全败 |
  | 17:32:43.8 | 下一档 | **成功**（距上档失败 0.8s） |
  | 17:41:05→17:42:51 | 定向重跑大连热电（页面【重跑】或 CLI `--codes`，按设计连带电力板块档） | 两档共 10 次尝试全败 → 连续 2 次零 usage 中止 |

  即故障不是随机单次抖动，而是 **秒级到 2 分钟级的整段故障窗**，窗内成功率≈0。
- 近 30 天四个 jev 集合的 degraded 档错误归类：SSL EOF 34 条（炸板 16 / 驱动 9 /
  竞价龙头 6 / 题材龙头 3）+ `WinError 10061`（代理未启动）2 条；SSL EOF 按小时：
  **17 点 28 条**、09 点 6 条，其余时段 0。12-07 起炸板链多数交易日 1~6 条。
- 题材龙头链 run 状态档（`hotlist_jev_label_run_state`）：12-10（degraded=3）、
  12-15（degraded=2）首跑后均记终态，当晚无重试； degraded 档靠 00:30/07:10 龙虎榜
  补齐链次日重标（08:xx 时段链路干净，重标全 ok）。

## 2. 取证（全部零 token：仅握手 / 不带鉴权的请求）

通道：`_dispatch_jev` → 官方直连 `api.typesafe.ai`，经 `JEV_TYPESAFE_PROXY`
（本地 `iKuuuVPNCore.exe`，mihomo 内核，:7890）。

| 探针 | 时段 | 结果 | 推论 |
| --- | --- | --- | --- |
| 分跳探测（TCP→代理 / CONNECT / TLS 握手 / 未鉴权 GET）×25 | 17:56 | 14 败，**全部断在 TLS 握手**；CONNECT 秒回 200 | 隧道建立后对端在握手期关闭；请求体从未写出 |
| 同代理交错对照目标域名 ×12 | 17:58 | `www.google.com` **12/12**；`api.typesafe.ai` 5/12、`api.cloudflare.com` 5/12、`chatgpt.com` 4/12 | 本机→节点通；坏的是「去往 Cloudflare 前置域名」这一跳 |
| 系统 curl（Schannel）经同代理 ×16 | 18:02 | 6/16（exit 35） | 与 Python/OpenSSL 无关 |
| 固定目标 IP 握手（104.18.24.46 / 104.18.25.46）×10 | 18:04 | 5/10、4/10 | 非单 IP 故障，按连接随机 |
| 本机回环实验（自签 TLS，先读再 FIN） | — | 握手期 FIN → `URLError(SSLEOFError)`（文案含 `_ssl.c:1032`，与线上逐字一致）；请求发出后断 → `RemoteDisconnected` 原样抛出；握手后对端 FIN 再写 → 写成功 | `URLError(SSLEOFError)` **只可能来自握手**，此时请求未发出 |

根因判定：代理节点出口 → Cloudflare 边缘（`api.typesafe.ai` → 104.18.24.46/25.46）
的链路按连接随机中断，傍晚加重并伴有分钟级故障窗。本机只能定位到「经该代理去往
Cloudflare 前置域名」这一跳；节点内部（入口→出口→CF）哪一段、以及 google 是否走了
不同出口节点，因代理无对外控制端口无法从本机进一步区分。排除项：非模型（请求未到达）、
非语料/题目（红线 6 归因序第一位即不成立）、非请求形态（红线 9：请求未发出）、
非客户端频控（红线 10：握手失败不产生任何 HTTP 请求）。

## 3. 代码侧缺口与修复

| 缺口 | 修复 | 位置 |
| --- | --- | --- |
| ① 每档重试窗（2/5/15/30s 共 52s）短于故障窗；握手失败虽零成本却每次都要等下一个退避档 | **握手期 EOF 档内重连**：`URLError(SSLEOFError)` 判为建连失败（`_is_connect_eof`），至多 `JEV_CONNECT_TRIES=4` 次建连、间隔 `JEV_CONNECT_RETRY_DELAY=0.5s`，不占退避档次数；读响应阶段异常（`RemoteDisconnected`/超时/读期 EOF）与其它建连异常**不重连**（请求可能已发出，重发裁决仍归 `_with_retry`）。CF 网关通道同语义 | `backend/services/jev/jev_client.py`（`_open_with_connect_retry`，两条通道共用） |
| ② 调度门控：`run()` 返回的 `ok` 是**成功档数**，调度按 `bool(ok)` 记终态 → 部分 degraded、乃至中止后已有成功档，当晚都不重试 | 结果透出 `degradedZeroUsage` / `aborted` / `remaining`；终态判据改 `_theme_leader_run_satisfied`（子进程成功 ∧ 未中止 ∧ 无零 usage degraded 档）；未收口按既有 3 次/≥10 分钟限次重试，非强制重跑只重投零 usage 的 degraded 档与未投喂档；有 usage 与 usage 未知（CF 通道成功 envelope 缺 usage，`usageUnknown`）的 degraded 档不当晚重投（防二次计费），仍归次晨龙虎榜补齐链。决策逻辑抽到 `_theme_leader_slot_tick` | `theme_leader_label.py` / `operations/schedule.py` / `snapshot_collector/scheduler.py` |

两项互补：① 消掉故障窗之外的零散握手失败；② 跨过分钟级故障窗（重试间隔 10 分钟）。
更长 outage 仍由「连续 2 次零 usage 中止」+ 龙虎榜补齐链 + fail-visible degraded 档兜底。

## 4. 验证

- 测试（全 mock，零真实调用）：握手 EOF 档内重连/耗尽回落退避档/请求期异常不重连/
  CF 通道同语义（`tests/hotlist/test_jev_client_retry.py`）；调度槽门控 6 例
  （`tests/operations/test_theme_leader_scheduler_retry.py`）；结果透出与
  `degradedZeroUsage` 计数（`test_theme_leader_schedule_parse.py`、
  `test_theme_leader_label.py`）。`tests/hotlist tests/operations
  tests/snapshot_collector tests/api`：3526 passed / 7 skipped。
- 真实故障链路（18:2x，不带鉴权 GET，服务端 405，不触发模型）：原始 `opener.open`
  到达 20/30（10 次握手 EOF）；`_open_with_connect_retry` 到达 **28/30**，其中 9 次
  靠档内重连挽回。余 2 次按设计回落退避档：一次 4 连败落在故障窗内；一次握手成功后
  响应前断开（`RemoteDisconnected`，请求已发出，正确地未被原地重发）。

## 5. 运维

- **代理侧（根因处置）**：在代理客户端为 `api.typesafe.ai` 换用去往 Cloudflare 稳定的
  节点/线路，或避开傍晚时段；换节点后用下方探针复测，`api.typesafe.ai` 成功率应与
  `www.google.com` 同级。
- **零 token 探针**（仅握手，不带鉴权；`quant-board` 目录下运行）：

  ```python
  import socket, ssl, time
  PHOST, PPORT, HOST = "127.0.0.1", 7890, "api.typesafe.ai"
  ok = 0
  for i in range(1, 21):
      s, t0 = None, time.perf_counter()
      try:
          s = socket.create_connection((PHOST, PPORT), timeout=20)
          s.sendall(f"CONNECT {HOST}:443 HTTP/1.1\r\nHost: {HOST}:443\r\n\r\n".encode())
          buf = b""
          while b"\r\n\r\n" not in buf:
              chunk = s.recv(4096)
              if not chunk:
                  raise OSError("proxy closed during CONNECT")
              buf += chunk
          ssl.create_default_context().wrap_socket(s, server_hostname=HOST).close()
          ok += 1
          print(i, "OK", round((time.perf_counter() - t0) * 1000), "ms")
      except (ssl.SSLError, OSError) as e:
          print(i, "FAIL", type(e).__name__, str(e)[:80])
      finally:
          if s is not None:
              s.close()
      time.sleep(1)
  print("OK", ok, "/ 20")
  ```

- **生效**：调度门控改动在 8001 采集进程内，需重启 8001；jev 客户端改动随子进程
  即时生效。页面【重跑】与调度重试可能同时投喂同一档（各烧一次 token），17:40/17:50
  重试窗内慎用手动重跑。
- **本次 12-15 三档**：状态档已记终态（旧判据），由 00:30/07:10 龙虎榜补齐链自动重标；
  需即时补标可在链路恢复后页面手动重跑（3 次调用，走预算确认路径）。

## 6. 边界

- `JEV_RETRY_DELAYS` 未动：其尾部时长是多链（含竞价龙头 09:45 窗上界）的既有折中，
  延长会放大通道整体不可用时的串行空转（见
  auction-leader-label-latency-optimization-20261124.md §1）。
- 档内重连在握手失败后各多等 0.5s：通道全挂时每个退避档内至多 `JEV_CONNECT_TRIES=4`
  次建连、3 次间隔 ≈ +1.5s；首试 + 4 段退避共 5 段建连，整链约 +7.5s
  （sleep 序列断言见 `tests/hotlist/test_jev_client_retry.py`
  `test_connect_eof_exhausted_keeps_backoff_ladder`）。
- 竞价龙头链 / 炸板链 / 驱动链的调度门控未在本次范围内（各自有独立收口逻辑），
  仅共享 ① 的握手重连收益。
