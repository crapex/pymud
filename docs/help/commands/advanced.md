# 高级与调试

> 延时、重复、多会话广播、执行 Python、日志器与内存监控，以及使用风险。
> 适用版本：api_version 0.44.0 · 自 0.27 起

## 1. 本页覆盖

- `#wait` / `#num` / `#all`
- `#py`：执行上下文与风险
- `#task`：查看异步任务
- `#log`：会话记录器
- `#memory`：内存监控
- 典型组合与注意事项

## 2. 延时与重复

### 2.1 `#wait`（别名 `#wa`）

- `#wa {ms}`：异步等待指定毫秒数，用于命令之间的延时。
- 典型用法：`eat liang;#wa 300;drink jiudai`。
- 它只推迟当前这条输入里的后续命令，不会阻塞整个会话或后端事件循环。

### 2.2 `#{num} {code}`（重复执行）

- 语法是 `#` 后直接写次数：`#3 get m1b from nang` 连续执行 3 次 `get m1b from nang`。
- 代码含空格或 `;` 时用 `{}` 包起来；可嵌套：`#3 {#3 get m1b from nang;#wa 500;combine gem}`。
- 次数需 >= 1。**不是** `#num 3 ...`。

## 3. `#all`

- `#all {code}`：向**所有会话**统一发送 `code`，包括后台挂机会话。
- 常见用法：`#all quit`、`#all #cls`。
- 注意：后台会话收到命令可能触发其脚本连锁动作，慎用。

## 4. `#py`

- `#py {py_code}`：在后端进程内执行 Python 语句。
- 执行上下文：`self` 是当前 `session` 对象，因此可写 `#py self.info("hello")`、`#py self.setVariable("x", 1)`。
- 单行语句为主；需要多行逻辑请写成脚本模块并用 `#load` 加载。
- 异常会被 `handle_py` 捕获并输出 `Python执行错误：...`，不会向上抛出或中断后续命令链；但代码拥有后端进程权限，调试用，不要把日常逻辑长期写在 `#py` 里。

## 5. `#task`

- 列出当前会话管理的所有异步任务（调试用）。
- 任务较多时输出较长、可能影响响应；排查“任务泄漏”（忘了取消的任务）时有用。
- 脚本侧对应的管理接口是 `session.create_task` / `remove_task` / `clean_finished_tasks`，见 [异步与任务](../scripting/async-and-tasks.md)。

## 6. `#log` 记录器

| 写法 | 说明 |
|---|---|
| `#log` | 查看本会话默认 trace 开关与命名记录器状态（只列本会话记录器） |
| `#log start` | 开启当前会话运行时 trace 落库（默认会话日志，不接受 `-a/-w/-n/-r`） |
| `#log stop` | 关闭当前会话运行时 trace 落库 |
| `#log start <name> [-a\|-w\|-n] [-r]` | 启动命名记录器并写入本会话库 `logger_logs` 表；`-a` 追加（默认）、`-w` 覆写默认流、`-n` 新建时间批次；`-r` 保留 ANSI |
| `#log stop <name>` | 停止命名记录器 |
| `#log show [name]` | 汇总本会话库中 Logger 日志的条数与时间范围，并提示到回放页查看 |

- 记录器改为**会话级**：不同会话的同名记录器互不共享；不再写 `log/*.log` 文件。
- 名称等于会话名的默认记录器只作为 `trace_enabled` 运行时开关，不写入 `logger_logs`，其 trace 数据仍在回放页「事件回放」查看。
- 命名记录器写入本会话库 `save/{slug}.db` 的 `logger_logs` 表；`encoding/encoding_errors` 参数保留但不生效，不再有文件编码概念。
- 持久化关闭（`persistence.enabled=false`）时记录器不可用；`#persist off` 作为总闸会拦截全部记录器与 trace 写入。
- 脚本内可用 `logger = session.getLogger(name, mode="a")` 取得记录器；完整说明见 [日志与回放](../logging.md)。

## 7. `#memory`（别名 `#mem`）

| 写法 | 说明 |
|---|---|
| `#mem` / `#mem top [N]` | 显示当前占用最大的 N 个位置（默认 5） |
| `#mem on` / `#mem start [nframe]` | 启动内存监控（tracemalloc）并建立基线，默认 10 层栈帧 |
| `#mem off` / `#mem stop` | 关闭内存监控 |
| `#mem diff [N]` | 显示与基线对比增长最大的 N 个位置（默认 5） |
| `#mem reset` | 把当前快照设为新基线 |
| `#mem filename\|lineno\|traceback` | 切换统计维度 |
| `#mem status` | 查看运行状态、模式、栈帧深度、当前/峰值内存与基线时间 |
| `#mem gc` / `#mem objects [N]` | 执行 GC 并统计对象类型数量（排查对象未释放） |
| `#mem rss` | 查看进程 RSS（辅助判断未追踪内存） |
| `#mem sample <command>` | 同步执行一条命令，对比执行前后的内存变化 |

- 内存监控是**进程级**的（所有会话共享）；默认关闭，也可通过配置 `memory.enabled=true` 或启动参数 `-m` 在进程启动时开启。
- `#mem` 的结果通过 `session_view` 一次性视图推送到前端按终端宽度渲染：**不进 TraceHistory、不占 seq、不进回放页/会话库**，刷新或重连后不保留。
- 监控有一定性能开销；运行期 `#mem on` 之前已分配的内存不会显示。完整的排查流程与输出说明见 [内存监控调试](../memory-monitor.md)。

## 8. 典型组合与注意事项

- **连招 / 采集循环**：`#3 {look;#wa 500;kill rat}` + 触发器判断是否完成。
- **批量切屏**：`#all #cls` 清空所有会话屏幕（调试用）。
- **`#reset`**：清空触发器、命令、别名、变量并取消任务，只在确实要“回到干净会话”时使用。
- **`#message`**：向所有在线前端弹出模态提示框（非阻塞；`#mess 文本`，支持变量展开与换行，不写终端 / 历史 / 持久化）。可回看的面板消息用 `session.broadcast(...)`。
- 在脚本里优先用 Python API（`await session.waitfor(...)`、`session.wait_triggers(...)`）而不是拼接 `#wa` 字符串；见 [发送与执行 API](../scripting/execution-api.md)。

## 9. 待补充（需实测 / 核对）

- `#task` 输出格式。

## 10. 相关链接

- [命令总表](index.md)
- [内存监控调试](../memory-monitor.md)
- [发送与执行 API（脚本）](../scripting/execution-api.md)
- [异步与任务（脚本）](../scripting/async-and-tasks.md)
