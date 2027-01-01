# 日志与回放

> 面向使用者和脚本作者：说明系统日志、会话 trace、默认会话日志开关、自定义 Logger 日志、`#log` 命令与回放页的完整关系。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 日志体系概览

PyMUD 里同时存在四类容易混淆的“日志”，它们的目的、存储位置和查看入口都不同：

| 类型 | 记录什么 | 存储位置 | 查看入口 | 控制方式 |
|---|---|---|---|---|
| 系统日志 | FastAPI / 后端框架运行日志（请求、错误、警告等） | `app.db` 的 `app_logs` 表（或 `fastapi.log_db_url` 指定的独立库） | `/replay?src=logs` 服务端日志来源、`GET /api/v1/logs` | `fastapi.log_db_enabled` / `fastapi.log_enabled` |
| 广播历史 | 全局 `APP_MESSAGE` 广播消息（面板消息 / 图片 / 载荷） | `app.db` 的 `broadcast_messages` 表（内存 pending/recent 缓存不入此表） | `/replay?src=broadcast` 广播历史来源、`GET /api/v1/pymud/broadcast/history` | `broadcast.history_retention_days`（保留天数） |
| 会话 trace | 终端收发内容、客户端输入、提示、GMCP/MSDP/MSSP、连接事件、watcher 命中等 | 本会话库 `save/{slug}.db` 的 `traces` 表 | 回放页「事件回放」 | `persistence.trace_enabled`（初始值） + 默认会话日志开关 |
| 默认会话日志 | 不是普通文本日志，仅作为本会话运行时 `trace_enabled` 开关 | 不写独立表；trace 仍进 `traces` 表 | 回放页「事件回放」 | `#log start` / `#log stop`（不带名称） |
| 自定义 Logger 日志 | 脚本显式 `logger.log(msg)` 写入的内容 | 本会话库 `save/{slug}.db` 的 `logger_logs` 表 | 回放页「Logger 日志」 | `session.getLogger(name)` + `#log start/stop <name>` 或 `logger.enabled` |

另外还有 `fastapi.log_*` 与 `pymud/self`（Python 标准 `logging.getLogger`）产生的**进程级 stderr / 控制台日志**，不在本页重点内；写入数据库并可从界面查询的是表中的“系统日志”。

## 2. 系统日志

- 系统日志由框架的日志落库机制写入 `app_logs` 表，默认与主库 `app.db` 同库；配置 `fastapi.log_db_url` 后可指向独立数据库。
- 开关（见 [配置页](ui/config-page.md) 与 [配置说明](getting-started/settings.md)）：
  - `fastapi.log_db_enabled`：是否异步写日志库；关闭时日志页没有新数据；
  - `fastapi.log_enabled`：是否挂载日志管理端点；关闭时日志接口 404；
  - `fastapi.log_retention_days`：保留天数，`0` 表示不清理。
- 在界面中打开「系统 → 服务 → 服务端日志」会在新标签页打开 `/replay?src=logs`（统一日志中心的服务端日志来源），可按级别、logger 名、关键词、request_id 与时间范围筛选，支持自动刷新、按条件删除、清空与导出；空间回收统一走页头「回收全部数据库空间」。详见 [服务端日志](ui/server-logs.md)。
- 用户脚本的 `Logger` 与系统日志**互不混库、互不影响清理**：清空系统日志不会删除 `logger_logs` 或 trace。

## 3. 会话 trace 与默认会话日志

### 3.1 trace 持久化

- 每个会话拥有独立 SQLite 库：`{fastapi.files_root_dir}/{persistence.dir}/{slug}.db`，默认即 `save/{slug}.db`（`slug` 是会话名清洗结果，重名 slug 冲突时追加会话名哈希）。
- 库中主要表：
  - `traces`：Trace 事件（`seq` / `ts_ns` / `kind` / `payload`）；
  - `variables` / `var_changes`：变量快照与可选变更日志；
  - `logger_logs`：命名 Logger 日志（见第 4 节）。
- 旧版本 `save/{slug}/session.db` 目录布局会在首次解析或列表扫描时自动迁移为 `save/{slug}.db`（连同 `-wal` / `-shm` 副文件）。
- `persistence.trace_enabled` 是**新建会话时的初始开关**（默认 `false`）。会话运行期间的开启/关闭由默认会话日志控制，不写回配置文件：
  - `#log start`（不带名称）：开启当前会话的运行时 trace 落库；
  - `#log stop`（不带名称）：关闭当前会话的运行时 trace 落库。
- 默认会话日志（`session.log`，名称等于会话名）**只作为 trace 开关**：
  - 不支持 `-a/-w/-n/-r` 等参数；写了参数会提示用法错误；
  - 对默认日志调用 `session.log.log(msg)` 不会写入 `logger_logs`；
  - 不再在 `log/` 下生成文件；
  - 命令行输入内容已经作为 `client_input` 等 trace 保存，不再额外写入默认 Logger。
- `#persist on` / `#persist off` 是会话持久化的总闸：关闭时 trace、变量、命名 Logger 日志的写入全部被拦截（包括已开启的 Logger）。`#persist on` 后按各 Logger / trace 的开启状态恢复。

### 3.2 `session.log`

- `session.log` 是一个对象而不是方法，名称就是当前会话名，作为默认 trace 开关使用。
- 脚本里若需要记录自己的文本日志，请用 `session.getLogger("...")` 创建命名记录器，或使用 `session.info()` / `warning()` / `error()` 输出提示；默认 Logger 的 `.log()` 不产生 `logger_logs` 记录。

## 4. 自定义 Logger

### 4.1 命名 Logger 写入哪里

- `session.getLogger(name, ...)` 创建的记录器**属于当前会话**：不同会话中的同名 Logger 互相独立，不再跨会话共享，也不再有“其它会话中的记录器”提示。
- 日志写入**当前会话库**的 `logger_logs` 表；不再写入 `log/*.log` 文件，也不再有文件编码参数。
- 表结构主要字段：`id`（序号，供回放分页与跳转）、`ts_ns`（UTC 时间戳）、`logger`（记录器名）、`run`（批次标签）、`content`（文本）、`raw`（是否保留 ANSI）。
- 写入复用会话持久化队列与批量落库机制：`logger.log()` 同步入队不阻塞 MUD 循环；会话关闭时会冲刷队列。

### 4.2 在脚本中使用

```python
# 获取本会话的命名记录器（默认 enabled=False）
logger = session.getLogger("combat", mode="a", raw=False)
logger.enabled = True          # 启用；若持久化关闭会警告并保持关闭
logger.log("战斗中：气血低于阈值")

# 之后可随时关闭
logger.enabled = False
```

- `raw=False`（默认）写入前剥离 ANSI 转义；`raw=True` 保留带颜色的原始文本。
- `encoding` / `encoding_errors` 参数仅为兼容旧脚本保留，SQLite 固定 UTF-8，不再生效。
- `mode` 参数（仅命名 Logger 生效）：
  - `a`（追加，默认）：向该 Logger 的默认流继续追加；
  - `w`（覆写）：下次启动该 Logger 时先清空默认流旧记录，再写新记录；不会删除 `n` 模式产生的历史批次；
  - `n`（新建）：每次启动生成新的时间标签批次（写入 `run` 列），历史批次保留。
- `session.closeLoggers()` 停用并移除当前会话的全部记录器，不影响其它会话；会话销毁后日志仍留在会话库中可回放。

### 4.3 开关、总闸与持久化关闭

- 命名 Logger 需要同时满足：`persistence.enabled=true`、会话持久化总开关开启（未被 `#persist off` 拦截）、`logger.enabled=true`，才会真正写入。
- 持久化关闭（`persistence.enabled=false`）时记录器不可用，`#log start` 或 `logger.enabled = True` 会给提示并保持禁用；不会回退写 `.log` 文件。
- 可用 `#persist off` 临时拦截全部写入；此时 `#log` 状态会标注“持久化总开关已关闭，写入被拦截”。
- 日志保留与空间：
  - `persistence.retention_days` 同时清理 `traces`、`var_changes`、`logger_logs` 超期行；
  - `persistence.max_bytes` 超限时按最旧记录清理并回收空间（含 `logger_logs`）；
  - `persistence.max_rows` 仍只限制 `traces`；
  - 回放页页头「回收全部数据库空间」会先 flush 写入器，再对 app.db、独立日志库与全部会话库逐库执行 checkpoint + VACUUM（单库失败不影响其他库）。

### 4.4 `#log` 命令

| 写法 | 作用 |
|---|---|
| `#log` | 查看本会话默认 trace 开关状态与命名记录器状态（不再列出其它会话的记录器） |
| `#log start` | 开启当前会话运行时 trace 落库（默认会话日志，不接受 `-a/-w/-n/-r`） |
| `#log stop` | 关闭当前会话运行时 trace 落库 |
| `#log start <name> [-a\|-w\|-n] [-r]` | 启动命名记录器并写入本会话库 `logger_logs`；`-r` 保留 ANSI |
| `#log stop <name>` | 停止命名记录器 |
| `#log show [name]` | 查看本会话库中已有 Logger 日志的条数与时间范围摘要，并提示到回放页查看；不再打开本地日志文件 |

- `#log show` 不再支持文件路径/文件名；对默认会话日志的 `#log show` 会提示到回放页「事件回放」查看 trace。
- 完整命令用法与参数规则见 [高级与调试](commands/advanced.md#6-log-记录器)。

## 5. 回放页 (/replay)

入口：「系统 → 服务 → 日志回放」或「系统 → 服务 → 服务端日志」（新标签页打开 `/replay`，需登录）。`/replay` 是统一日志中心，包含四类来源：events 事件回放、logger 会话 Logger、logs 服务端日志、broadcast 广播历史；详见 [日志回放](ui/replay.md)。

### 5.1 数据来源切换

- **事件回放**（默认）：读取当前会话库的 `traces` 表，按 kind、时间范围、搜索等条件筛选；支持连接/断开事件行、触发标记显示等原有能力。
- **Logger 日志**：读取当前会话库的 `logger_logs` 表，按 logger 名称、批次（`run`）与时间范围筛选；每行显示 `[logger@run]` 标签（无批次时只显示 `[logger]`）与原始文本，`raw=True` 的内容保留 ANSI 颜色；「原始视图」可把 ESC 等控制字符显形。
- 切换来源不会影响另一数据源的内容；URL 中会保存来源、logger 与批次选择，刷新或分享链接可复现。
- **服务端日志**：表格筛选/分页/自动刷新/按条件删除/清空/导出（见 [服务端日志](ui/server-logs.md)）。
- **广播历史**：会话/面板下拉来自数据库 `SELECT DISTINCT`，另可按正文/时间筛选；游标「加载更早」、按条件删除、清空与导出；正文保留换行并折行长 Base64，附带图片（含 Base64 data URL）内联显示且可点击原尺寸预览；只管理 `app.db` 历史，不影响内存广播缓存与新连接补发。

### 5.2 查询、搜索、导出与清理

- Logger 模式下：
  - 搜索支持“已载入窗口内”与“全库”两种范围，全库检索由后端按 logger/内容匹配；
  - 导出支持 `.ansi`（保留转义）、`.txt`（去 ANSI）、`.json`（结构化条目）；
  - 「删除筛选结果」至少需要一个条件（时间、logger、批次或搜索词）；「清空当前库」只清空 `logger_logs`，不会删除 `traces`；
  - 「回收空间」作用于整个会话库（VACUUM），会影响所有表占用的磁盘空间。

```{warning}
删除与清空会直接改动对应的数据库（会话库 / 日志库 / 广播历史表）且不可恢复；清理前建议先导出需要保留的内容。清空广播历史不会清理内存广播缓存；回收空间只做 VACUUM，不删除数据。
```

## 6. 相关配置速查

| 配置 | 默认 | 说明 |
|---|---|---|
| `persistence.enabled` | `true` | 会话持久化总开关；关 = 不建库、不写库、Logger 不可用 |
| `persistence.dir` | `save` | 会话库根目录（相对 `fastapi.files_root_dir` 或绝对路径） |
| `persistence.trace_enabled` | `false` | 新建会话时运行时 trace 开关初始值 |
| `persistence.retention_days` | `30` | `traces` / `var_changes` / `logger_logs` 保留天数（`0` 不清理） |
| `persistence.max_bytes` | `268435456` | 会话库体积上限（`0` 不限制） |
| `persistence.max_rows` | `200000` | `traces` 行数上限 |
| `fastapi.log_db_enabled` | `true`（基线） | 系统日志异步落库开关 |
| `fastapi.log_enabled` | `true`（基线） | 服务端日志管理端点开关 |
| `fastapi.log_retention_days` | `7` | 系统日志保留天数 |
| `fastapi.log_db_url` | `""` | 系统日志独立库地址（留空 = 与 `app.db` 同库） |

## 7. 从旧版本迁移

- 旧的 `log/{name}.log` 文件**不再由 PyMUD 创建或追加**；升级前的历史 `.log` 文件仍保留在原目录，但回放页不会读取它们。
- 默认会话日志不再把屏幕输出/命令输入写入独立日志文件；这些内容改由 trace 体系保存（`#log start/stop` 控制 `trace_enabled`）。
- 自定义 Logger 从应用级共享改为**会话级独立**，并存入会话库 `logger_logs` 表；旧脚本里的 `session.getLogger(...)` / `logger.log(...)` / `logger.enabled` API 形式仍然可用，但不再生成文件，也不跨会话共享。
- `save/{slug}/session.db` 目录布局会自动迁移为 `save/{slug}.db`；已有会话库会在后续建会话时自动补齐 `logger_logs` 表（schema 版本升级为 2）。

## 8. 常见问题

- **`#log start` 提示持久化总开关已关闭**：先执行 `#persist on`，或检查配置 `persistence.enabled` 与 `fastapi.files_root_dir` 权限。
- **默认 `#log start` 写不出 `logger_logs`**：这是设计行为；默认日志只切换 `trace_enabled`，trace 在回放页「事件回放」中查看。要写自定义日志请使用命名 Logger。
- **`#log stop chat` 后默认 trace 也被关闭了吗**：不会；`#log stop <name>` 只停止指定命名记录器，`#log stop` 不带名称才关闭默认 trace 开关。
- **`logger.log()` 没有记录**：检查记录器 `enabled` 是否为 `True`、是否被 `#persist off` 拦截、当前会话是否处于持久化启用状态。
- **同名 Logger 在不同会话里内容不共享**：符合新设计——Logger 为会话级，每个会话各自维护自己的 `logger_logs`。
