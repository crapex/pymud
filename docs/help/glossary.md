# 术语表

> 文档与会话中出现的关键概念、缩写与默认值速查。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖

| 分类 | 内容 |
|---|---|
| 基础 | 会话、后端 / 前端、启动目录、会话名 |
| 事件与协议 | Trace、seq、补发、点键、事件类型 |
| 脚本 | 对象、装饰器、IConfig、插件、命令对象 |
| 变量与条件 | 会话变量、全局变量、历史样本、条件族、触发策略、latch |
| 界面 | 状态面板、概览、方向 Pad、补全、按键绑定、右侧面板 |
| 配置与数据 | 基线 / 用户配置、深合并、会话库、持久化、回放 |
| 网络与安全 | 鉴权令牌、默认账号、MUD 协议缩写 |

## 2. 基础术语

| 术语 | 英文 | 含义 |
|---|---|---|
| 会话 | Session | 后端一个 `Session` 实例，持有一个 MUD 服务器连接与其对象、变量、事件历史 |
| 会话名 | Session name / session_id | 创建会话时的 `name`；预设路径下即角色名；用于订阅、接口路径与会话库目录 |
| 后端 | Backend | 长期运行的 FastAPI 服务进程；承载会话、脚本、持久化与 REST / WS 接口 |
| 前端 | Frontend | 浏览器中的 Web 界面；仅作为会话的窗口，不持有会话状态 |
| 启动目录 | Startup dir | PyMUD 运行时的基准目录（`-s` 指定或当前目录），配置与脚本以此为基准；`app.db`、`save/` 位于 `fastapi.files_root_dir`（启动目录命中用户配置时即启动目录，否则为 `userscripts_dir()`） |
| ApiResponse | — | 统一响应信封 `{code, message, data}`；`code = 0` 成功，其余为业务错误码 |
| 错误码 | Error code | 5 位 `LAMSS` 业务码，见 [错误码速查](reference/error-codes.md) |
| 嵌入命令 | Embedded command | 输入框中以 `#` 开头的命令，由后端执行而非发给 MUD 服务器，见 [命令参考](commands/index.md) |

## 3. 事件、Trace 与同步

| 术语 | 英文 | 含义 |
|---|---|---|
| 事件 | Event | 会话或应用产生的消息单元；会话事件见 `EventType` |
| 事件类型 | `EventType` | `session_data` / `session_text` / `session_view` / `session_image` / `app_message` / `app_control` |
| `MudEvent` | — | 统一事件封装：`type`、`raw_data`（JSON）、`timestamp`、`seq` |
| Trace | — | 会话历史事件记录；`server_text`、`client_input`、`watcher_fired` 等 kind 见下 |
| TraceHistory | — | 服务端会话内的环形缓冲（容量 `terminal.buffer_lines`），供重连补发与回放 |
| `seq` | Sequence | 会话内单调递增的 Trace 序号；`SESSION_TEXT` 事件携带；`SESSION_DATA` / `SESSION_VIEW` 不占 `seq` |
| 补发 | Backfill / `since_seq` | 订阅时按 `since_seq` 增量补发错过的事件；状态面板 / 概览另有快照补发 |
| 点键 | Dot key | `session_data` 载荷 `{"点键": 值}` 的键，如 `session.status`、`session.overview`、`session.directions`、`session.connected` |
| Trace kind | — | `server_text` / `server_gmcp` / `server_msdp` / `server_mssp` / `client_input` / `info` / `telnet_command` / `watcher_fired` / `connection_opened` / `connection_closed`；`display` 默认不入库 |
| 事件总线 | EventBus | 进程内异步事件总线；`session.application.event_bus`；支持 `publish` / `publish_nowait` / `subscribe` |
| 订阅 | Subscription | WS 连接对某会话事件流的订阅；或 EventBus 的 handler 句柄；退订用 `unsubscribe()` |

## 4. 脚本与对象

| 术语 | 英文 | 含义 |
|---|---|---|
| 会话对象 | Session object | 运行期由脚本创建的 Trigger / Alias / Timer / Command / GMCPTrigger / Watcher 等，随会话结束清理 |
| 触发器 | Trigger | 匹配服务器输出行（正则 / 子串 / 多行）的对象，见 [对象与装饰器速查](reference/objects-api.md) |
| 别名 | Alias | 匹配本地输入并改写 / 触发动作的对象 |
| 定时器 | Timer | 周期（或一次）到期调用回调的对象 |
| 命令 | Command | 归纳「发送命令 + 等待响应 + 处理结果」的对象；`SimpleCommand` 为开箱用法，见 [命令对象（Command）](scripting/command.md) |
| GMCP 触发器 | GMCPTrigger | 按 GMCP 名称触发；以 name 作为 `id` |
| 正则触发器模式 | `patterns` | 单行（字符串）或多行（列表 / 元组）；`isRegExp=True` 时使用 `re.match` 语义 |
| 装饰器 | Decorator | `@trigger` / `@alias` / `@timer` / `@gmcp` / `@watcher` / `@exception` |
| IConfig | — | 模块配置基类；`__init__` 中调 `super().__init__` 托管装饰器对象，`__unload__` 清理 |
| ModuleInfo | — | 已加载模块的信息对象：`.name` / `.module` / `.config` / `.filename` / `.relativeFilename` / `.ismainmodule` |
| 插件 | Plugin | 含 `PLUGIN_NAME` / `PLUGIN_DESC` 与 `PLUGIN_*` 钩子的模块，见 [插件](scripting/plugins.md) |
| 托管对象 | — | 通过装饰器在 `IConfig` 类上创建、随 `IConfig` 自动注册 / 清理的对象（`self.objs` / `self.obj(id)`） |

## 5. 变量、条件与历史

| 术语 | 英文 | 含义 |
|---|---|---|
| 会话变量 | Session vars | `session.vars`（`ObservableDict`）；支持点访问、事件与历史 |
| 全局变量 | Globals | `session.application.globals`（跨会话、纯内存、不持久化） |
| 可观察字典 | `ObservableDict` | 变量容器：键仅 `str`，真实变化才发 `VarChangedEvent` |
| 变量变化事件 | `VarChangedEvent` | 字段：`scope / key / old_value / new_value / change / direction / delta / seq / at` |
| 触发策略 | `TriggerPolicy` | `EDGE` / `RISING` / `FALLING` / `ANY`；缺省随条件族自动选 |
| latch | — | `RISING` / `FALLING` 记忆的上次求值结果，用于去抖；注册时静默求值一次建立基线 |
| 变化型条件 | Edge condition | 只看本次变化（`is_edge=True`）：`AnyOf` 可任意组合；`AllOf` 至多一个（其余为状态型）；`Not` 禁止。含变化型的组合默认 `EDGE`：`Changed` / `Increased` / `Decreased` / `Deleted` / `Created` / `SetTo` |
| 状态型条件 | Level condition | 看当前值，可组合：`Equals` / `Below` / `Above` / `Between` / `Truthy` |
| 历史型条件 | History condition | 依赖历史样本，可组合：`ConsecutiveRise` / `ConsecutiveFall` / `StableFor` / `ChangedRecently` |
| 历史样本 | `VarSample` | `(at, value)`；`at` 为单调时刻；每变量最多 32 个样本，按需保留 |
| 条件命中事件 | `ConditionMatchedEvent` | 字段：`scope / watcher_id / condition / trigger / values / history / matched_at` |
| 合成快照事件 | Snapshot event | `Watcher.wait()` 在条件已成立时立即返回的事件（`trigger.change == "snapshot"`、`seq = 0`） |
| 等待者 | Waiter | 通过 `await` 等待条件成立的协程；反注册时抛 `WatcherCancelled` |

## 6. 界面与交互

| 术语 | 英文 | 含义 |
|---|---|---|
| 状态面板 | Status Panel | 终端下方的结构化状态区，协议 v2；布局与数据分离，见 [状态面板 schema](reference/status-panel-schema.md) |
| 布局 | Layout | widget 数组，结构变化时才推送 |
| 数据 | Data | 扁平表 `{slot_key: value}`，每次刷新按需推送 |
| Slot | — | Layout 中指向 Data key 的引用 |
| 绑定 | Bind | `{"$bind": "key"}`；子项作用域先查当前元素再回落顶层 Data |
| Widget | — | 8 种：`text` / `progress` / `link` / `button` / `break` / `spacer` / `list` / `panel` |
| 分栏容器 | Panel | 协议 v2 的块级容器：`direction` + `children`（每栏独立 layout），可嵌套 4 层、可设背景 token |
| 背景 token | BackgroundToken | `transparent` / `window` / `panel` / 16 个 `term-*`；span 与 panel 两级背景，不含自由色值 |
| 语义色 | `tone` | `default` / `muted` / `success` / `warning` / `danger` / `accent` |
| 档位 | Band | `progress` 按 `current / max` 划分的区间 |
| 叠层色 | Underlay | `progress` 未填充区透出的下一档颜色 |
| 阈值 | `thresholds` | `progress` 在 `ratio ∈ [0,1]` 内的选色分段 |
| 列锚点 | `col` | widget 的 1-based 起始字符列位（每个 layout 作用域独立起算：顶层或各 panel 子栏） |
| 占位态 | Placeholder | 绑定缺失 / 非法时该 widget 的降级显示 |
| 概览 | Overview | 会话列表表格数据源（`setOverview`），默认 `{"ID", "CONNECTED"}` |
| `CONNECTED` | — | 概览中的连接状态字段，前端渲染为整行底色 |
| 方向 Pad | Direction Pad | 悬浮方向罗盘；数据来自 `session.directions` 点键；配置 `client.frontend.pad` |
| 命令补全 | Completion | 输入预测函数 `setCompletionPredictor`；`CompletionResult` 可覆盖 `auto_show` / `digit_select` |
| 按键绑定 | Key bindings | `client.frontend.keys.bindings` 静态绑定 + `pad_numpad` 小键盘→方向 Pad 映射 |
| 右侧面板 | Right panel | 由 `session.broadcast` 推送消息 / 图片的侧栏区域（`client.frontend.right_panels`） |
| 触发标记 | Trigger mark | 终端与回放页**行尾**最后一列的 ⚡（渲染层装饰，不占正文列），悬停看触发器详情；回放页有独立局部开关（默认开） |
| 条件命中调试行 | Watcher debug | 前端把 `watcher_fired` 渲染为调试行；受 `terminal.watcher_debug` 控制 |

## 7. 配置与数据

| 术语 | 英文 | 含义 |
|---|---|---|
| 基线配置 | Baseline | 内核自带的 `default.yaml` 兜底配置 |
| 用户配置 | User config | 启动目录下的 `pymud.yaml` / `.yml` / `.cfg` / `.json` |
| 深合并 | Deep merge | 基线 + 用户配置递归合并（dict 递归，list / 标量整体替换） |
| 来源徽标 | Source badge | 配置页显示的值的来源：用户配置 / 默认（基线）/ 默认值 / 环境变量 |
| 只读 / 隐藏段 | Read-only / hidden | `default`、`appinfo` 只读且在配置页隐藏；`fastapi.db_url` / `fastapi.files_root_dir` 只读 |
| 需重启 | Requires restart | `fastapi.*` 字段修改后须重启后端 |
| 密钥字段 | Secret | `fastapi.jwt_secret` / `fastapi.service_tokens` / 角色密码：只写不读 |
| 持久化 | Persistence | 会话 Trace 与变量写入 SQLite 的能力（`persistence.*`） |
| 会话库 | `{slug}.db` | 每会话一个库：`{files_root_dir}/{persistence.dir}/{slug}.db`，含 `meta` / `traces` / `variables` / `var_changes` / `logger_logs` 表（旧 `{slug}/session.db` 自动迁移） |
| slug | — | 会话名清洗后的目录名；冲突时追加会话名的哈希后缀 |
| 变量快照 | Variables snapshot | 会话变量的持久化副本；加载时替换当前变量 |
| 变更日志 | `var_changes` | 可选的变量变化记录表（`persistence.variables_changelog`） |
| 回放 | Replay | `/replay` 页面：按会话库回查、搜索、导出与清理历史，见 [日志回放](ui/replay.md) |
| 导出 | Export | 回放事件导出为 `.ansi` / `.txt` / `.json` |

## 8. 鉴权与网络

| 术语 | 英文 | 含义 |
|---|---|---|
| 访问令牌 | Access token | 短期 JWT，仅存浏览器内存，随请求 / WS 鉴权使用 |
| 刷新令牌 | Refresh token | 较长有效期的令牌，存浏览器 `localStorage`，用于续期 |
| 默认账号 | Default admin | 首次启动创建的 `admin` / `admin123`；可改名改密，受 `fastapi.create_default_admin` 控制 |
| 自助注册 | Self registration | `fastapi.register_enabled` 控制的注册端点 |
| 心跳 | Heartbeat | `fastapi.ws_heartbeat_interval` 控制的 WS 心跳广播（默认 30 秒） |
| 订阅补发 | Backfill | 订阅成功时单独向该连接补发 `status` / `overview` 快照 |
| 出口地址 | Local address | 建立 MUD 连接时使用的本机出口；`network.local_addr` 决定自动探测或预设 |
| 代理预设 | Proxy preset | `network.proxies`：显示名 → 代理地址 |
| TELNET | — | 基础协议；处理 IAC 命令、编码、NAWS、Telnet 指令记录 |
| GMCP | Generic MUD Communication Protocol | 结构化数据协议；`sessions.<名>.GMCP` 开关，可显示与触发 |
| MSDP | MUD Server Data Protocol | 服务器状态数据；`sessions.<名>.MSDP` 开关，接入 Trace 与前端显示 |
| MSSP | MUD Server Status Protocol | 服务器状态协商；`sessions.<名>.MSSP` 开关 |
| MCCP2 / MCCP3 | — | 服务端 / 客户端压缩；默认关闭，可在会话配置开启 |
| MXP | MUD eXtension Protocol | 扩展协议；仅握手与链接子集，默认关闭 |
| MSP | MUD Sound Protocol | 音频协议；**暂未实现**，默认关闭 |

## 9. 相关页面

- API 速查：[Session](reference/session-api.md) · [对象与装饰器](reference/objects-api.md) · [条件](reference/conditions.md) · [事件与回调](reference/events-and-callbacks.md) · [状态面板 schema](reference/status-panel-schema.md) · [配置字段](reference/settings-schema.md) · [错误码](reference/error-codes.md)
- 界面：[工作区](ui/workspace.md) · [终端](ui/terminal.md) · [回放](ui/replay.md) · [配置页](ui/config-page.md)
- 迁移与问答：[从旧版迁移](migration/from-0.22.md) · [破坏性变更](migration/breaking-changes.md) · [常见问题](faq.md)

## 10. 待补充（需实测 / 核对）

- 旧版术语（如 prompt_toolkit 界面元素名）与新术语的对照需按用户旧文档补充。
- 状态面板协议后续版本新增的 widget / 字段需同步更新本表。
