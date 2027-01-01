# 从旧版（0.22.x）迁移

> 旧版终端客户端用户迁到新版 Web 架构的对照清单：架构差异、脚本改法、存档与命令变化。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖

| 类别 | 内容 |
|---|---|
| 架构变化 | 终端客户端 → 后端服务 + 浏览器前端 |
| 首次上手 | 安装、登录、会话创建、界面入口 |
| 脚本迁移 | 旧类名 / 旧 API / 旧配置写法 → 新写法 |
| 嵌入命令 | `#message`、`#clear`、`#echo`、`#session/#connect` 地址语法等变化 |
| 变量存档 | 旧 `save/*.mud` 不再自动加载；新持久化统一在 SQLite 会话库 |
| 能力对照 | 旧功能在新版的位置 |
| 检查清单 | 迁移步骤 |

## 2. 架构变化

| 维度 | 旧版（0.22.x） | 新版（Web 架构） |
|---|---|---|
| 运行形态 | 单进程终端客户端（本地终端界面） | 后端 FastAPI 服务 + 浏览器前端 |
| 界面 | 终端内渲染 | 浏览器页面（终端、侧栏、状态面板、配置页等） |
| 脚本运行位置 | 客户端进程内 | 后端服务进程内，仍直接持有 `session` 引用 |
| 连接生命周期 | 关闭程序即断开 | 会话留在后端；关闭浏览器不中断会话 |
| 多端 | 单终端 | 多个浏览器 / 设备可同时连接同一后端并同步显示 |
| 配置 | 配置文件 | 启动目录配置文件 `pymud.yaml` + Web 配置页 `/config` |
| 鉴权 | 无（本地程序） | 账号登录（首次启动自动创建默认账号） |
| 变量存档 | 仅 SQLite 会话库（Trace / 变量快照 / 变更日志）；旧 `.mud` 不再写入或自动加载 |

## 3. 首次上手

1. 安装并启动后端服务：见 [安装与启动](../getting-started/install-and-run.md)（`pymud` 命令，默认监听 `0.0.0.0:8000`）。
2. 用默认管理员登录：用户 `admin`、密码 `admin123`（首次启动自动创建），登录后立即改密，见 [首次登录](../getting-started/first-login.md)。
3. 在页面里创建会话、输入命令、打开配置页，见 [基本使用](../getting-started/basic-usage.md) 与 [界面与操作](../ui/workspace.md)。

> 旧版的「保存技能 / 变量后重开程序仍在」体验在新版由**服务端会话 + 会话库**承接：关闭浏览器不是断线，重启后端后可恢复变量快照。

## 4. 脚本迁移对照

### 4.1 类名与常用 API

| 旧写法 | 新写法 | 说明 |
|---|---|---|
| `Session` | `Session` | 不变 |
| `PyMudApp` | `PyMudApp` | 不变 |
| `session.writeline(...)` / `session.exec(...)`  | `session.writeline(...)` / `session.exec(...)` | 不变 |
| `Settings.client["xxx"] = yyy` | `session.application.settings.client.xxx = yyy` | 设置改为 pydantic 模型；旧 `client_settings_view` 兼容视图已删除 |
| `Settings.server["default_encoding"]` | `session.application.settings.default.encoding` | 旧顶层 `server` 段已取消（会话服务器配置在 `sessions`，新建会话默认参数在只读 `default` 段） |
| `session.application.get_globals("hp")` | 仍可用；或 `session.application.globals["hp"]` | 不变 |
| `session.load_module("xxx")` | 不变 | 兼容 |
| `session.application.sessions["xiao"]` | 不变 | 键即会话名 / 角色名 |
| `session.info(msg)` / `session.warning(msg)` / `session.error(msg)` | 不变 | 兼容 |
| 模块内 `self._objs` | `self.objs`（或 `self.obj(id)`） | 当前只存放**装饰器创建**的对象 |

### 4.2 装饰器与异常处理

| 旧写法 | 新写法 | 说明 |
|---|---|---|
| `@exception` | `@exception` | 同步与异步方法统一用 `@exception`（不变） |
| `@async_exception` | `@exception` | 原异步异常装饰器已并入 `@exception`，异步方法也改用它 |
| `@alias` / `@trigger` / `@timer` / `@gmcp` | 保持兼容 | 参数见 [对象与装饰器速查](../reference/objects-api.md) |
| 状态窗口 `status_maker` | `session.setStatusLayout(fn)` + `session.setStatusData(fn)` | 布局与数据分离，协议见 [状态面板 schema](../reference/status-panel-schema.md) |

### 4.3 对象与等待写法

| 项 | 新写法 |
|---|---|
| 触发器等待 | `await tri` 或 `await tri.triggered()`（等价），返回 `State` |
| 对象删除时等待中协程 | 抛 `ObjectCancelled` 子类（`TriggerCancelled` / `WatcherCancelled`），不再静默挂死 |
| `Watcher` 等待 | `await watcher` 或 `await watcher.wait(timeout=...)`，返回 `ConditionMatchedEvent` |
| `GMCPTrigger` 等待 | 仅 `await gmcp.triggered()`（无 `__await__`） |
| `Command` / `SimpleCommand` 回调 | 见 [事件与回调速查](../reference/events-and-callbacks.md) |
| `Command` 的用法与示例 | 见 [命令对象（Command）](../scripting/command.md)（旧版 `_objs` 托管写法改为自建容器 + `delObjects`） |

> 完整公开 API 见 [Session API 速查](../reference/session-api.md)、[对象与装饰器速查](../reference/objects-api.md)、[条件速查](../reference/conditions.md)。

## 5. 嵌入命令行为变化

| 命令 | 新版行为 |
|---|---|
| `#message` | 已恢复为全局模态提示框：向所有在线前端广播（非阻塞，不写终端 / TraceHistory / 持久化；多端独立关闭，无离线补发）；正文支持变量展开与换行 |
| `#clear` / `#cls` | 清空当前会话终端显示缓冲（并发送清屏控制事件），已生效 |
| `#echo` | 模拟收到文本，按正常使能状态触发触发器并输出回显模式报告（不含命中明细） |
| `#save` | 写入会话库（SQLite）变量快照（不再生成 `.mud`） |
| `#session` / `#connect` 地址选择 | `>>#N` 为 **1 基**（`#1` = 第一个本地 IP 预设，`#0` = 不指定出口）；`>>@代理预设` 按显示名取代理；裸 IP / `scheme://` 直写；选择串非法时报错并放弃建会话 |
| `#ignore` | 全局触发器开关（行为保留） |

更多命令见 [命令参考](../commands/index.md)。

## 6. 变量存档迁移

| 场景 | 新版行为 |
|---|---|
| 旧版 `save/<会话名>.mud` | **不再自动加载**：所有持久化已统一到 SQLite；旧文件不写入也不读取，需要旧数据请自行转换 / 导入 |
| 旧版存档放在启动目录根下 | 不再自动移动；可自行归档到备份目录 |
| 会话库变量快照 | 由会话库 `{slug}.db` 的 `variables` 表加载（`client.var_autoload=true`；旧 `session.db` 自动迁移） |
| `#save` 过滤规则 | 排除 `_` 开头变量与 `%line` / `%raw` / `%copy`，并受 `persistence.variables_exclude` 通配黑名单约束 |
| 不可 pickle 的变量 | `#save` / 自动保存逐个跳过并记 warning，不影响其它变量 |
| 不持久化的内容 | 变量历史、运行期对象（触发器 / 别名 / 定时器 / 命令等）、`globals` 均不落库、不恢复 |
| 进程重启 | 不自动重建会话 / 重连；需在界面重新创建会话（或由脚本自动加载逻辑触发） |

## 7. 旧功能 → 新版位置对照

| 旧版能力 | 新版位置 |
|---|---|
| 终端窗口 | 浏览器终端面板，见 [终端](../ui/terminal.md) |
| 多会话 / 角色切换 | 会话列表与世界菜单，见 [世界菜单与会话](../ui/world-menu-and-sessions.md) |
| 命令输入 | 左下命令行输入框 + 补全，见 [输入与补全](../ui/input-and-completion.md) |
| 状态窗口 / 状态栏 | 状态面板（`setStatusLayout` + `setStatusData`）与概览面板，见 [状态面板](../scripting/status-panel.md) / [会话概览与右侧面板](../scripting/overview-and-broadcast.md) |
| 别名 / 触发器 / 定时器 / 命令 | 脚本仍用装饰器或对象创建；页面用 `#ali` / `#tri` / `#ti` / `#cmd` 等查看，见 [对象命令](../commands/objects.md) |
| 变量 | `session.vars` / `#var`；条件订阅用 `Watcher`，见 [条件订阅](../scripting/watcher.md) |
| 日志记录 | `session.getLogger` / `#log`；服务端日志页，见 [服务端日志](../ui/server-logs.md) |
| 配置 | 配置页 `/config` 或 `pymud.yaml`，见 [配置页](../ui/config-page.md) / [配置（pymud.yaml）](../getting-started/settings.md) |
| 变量存档 | 仅 SQLite 会话库；回放与库管理见 [回放](../ui/replay.md) |
| 方向移动输入 | 方向 Pad 与按键绑定，见 [方向 Pad](../ui/direction-pad.md) / [按键绑定](../ui/key-bindings.md) |
| 调试脚本 | 编辑器 / SQLite 查看器，见 [编辑器与 SQLite](../ui/editor-and-sqlite.md)、[回放](../ui/replay.md) |

## 8. 迁移检查清单

1. **备份旧启动目录**：至少保留 `save/*.mud` 与旧配置 / 脚本。
2. **安装新版并启动**，用 `admin` / `admin123` 登录后改密。
3. **迁移脚本**：先按第 4 节替换类名、设置写法、`@async_exception`、`status_maker`、`self._objs`。
4. **迁移配置**：把旧配置改写到启动目录的 `pymud.yaml`（或直接在配置页填写）；`fastapi.*` 修改后需重启。
5. **确认旧存档**：如需保留旧版 `save/*.mud` 变量，请先自行备份并按需转换到 SQLite；新版本不再自动读取 `.mud`。
6. **回归验证**：重点检查触发器 / 别名 / 定时器 / 命令回调签名、`#message` 弹窗行为（现为跨端全局模态提示）、`#session` 地址语法（`>>#N` 改为 1 基）。
7. **确认持久化开关**：`persistence.enabled`、`client.var_autosave`、`client.var_autoload` 按需调整。

## 9. 待补充（需实测 / 核对）

- 旧版配置文件（若使用）到 `pymud.yaml` 的逐字段自动转换 / 手工对照表需补充。
- 旧版 `status_maker` 常见写法到新 `setStatusLayout` / `setStatusData` 的逐例改写需补充。
- 旧版 `save/*.mud` 存档如需继续使用，需要自行转换为 SQLite 变量快照（新版本不再自动读取）。
- 旧版 `#message` 已恢复为跨端模态提示；如需可回看消息仍推荐 `session.broadcast(...)` 推送右侧面板。
