# Session API 速查

> `Session` 对象常用属性与方法速查（脚本作者向），只列稳定、常用的公开接口。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖

| 类别 | 内容 |
|---|---|
| 输出 | `info` / `warning` / `error` / `broadcast` |
| 发送 | `writeline` / `exec*` / `waitfor` / `wait_triggers` / `write` |
| 变量 | 会话变量与全局变量 |
| 对象 | `tris/alis/cmds/timers/gmcp/wris`、增删、分组启停 |
| 连接与任务 | `connect/reconnect/disconnect`、连接状态、`create_task` 等 |
| 面板与补全 | `setOverview` / `setStatusLayout` / `setStatusData` / `setCompletionPredictor` |
| 模块与调试 | `modules/plugins/load_module`、`getLogger`、`getHttpClient`、`watch`、`commandHistory` |
| 易混 | 明确列出**不存在**的名字 |

## 2. 输出与消息

| 方法 | 签名 | 说明 |
|---|---|---|
| `info` | `info(msg, title=None, style=None)` | 输出信息行；`title` 缺省为 `PYMUD INFO`；样式取全局 `terminal.info_style`（`style` 参数当前未参与渲染） |
| `warning` | `warning(msg, title=None, style=None)` | 警告行；`title` 缺省 `PYMUD WARNING`；样式取 `terminal.warn_style` |
| `error` | `error(msg, title=None, style=None)` | 错误行；`title` 缺省 `PYMUD ERROR`；样式取 `terminal.err_style` |
| `broadcast` | `broadcast(panel, text_message, img_data="")` | 向右侧面板广播消息（`panel` 为面板 id，后端不校验；`img_data` 为 base64 data URL 字符串或列表）；不进终端、不进历史 |

## 3. 向服务器发送

| 方法 | 签名 | 说明 |
|---|---|---|
| `writeline` | `writeline(line)` | 直接写一行（自动加换行；按 `client.seperator` 拆成多行逐条写入）；**不经**别名 / 命令解析 |
| `exec` | `exec(cmd, name=None)` | 在指定会话（`name` 缺省为当前会话）执行命令；会先经 `Command` / `Alias` 解析 |
| `exec_command` | `exec_command(line)` | 同 `exec`，但不能指定会话名；含 `#` / `@` / `%` 时按代码块展开执行 |
| `exec_async` | `await exec_async(cmd, name=None)` | `exec` 的异步形式，等待命令执行完毕 |
| `exec_command_async` | `await exec_command_async(line)` | 异步逐条发送，每条之间按 `client.interval`（毫秒）间隔 |
| `exec_command_after` | `exec_command_after(wait, line)` | 延时 `wait` 秒后执行 `exec_command(line)` |
| `waitfor` | `await waitfor(line, awaitable, wait_time=0.05)` | 先等 `wait_time` 秒 → `writeline(line)` → 等待 `awaitable` 并返回其结果 |
| `wait_triggers` | `await wait_triggers(line, group=None, inc_subgroup=False, tri_list=None, tri_id_list=None, timeout=10, return_when="FIRST_COMPLETED", wait_time=0.05)` | 发送一行并等待指定触发器；返回 `(命中数量, id 列表, State 列表)` |
| `write` | `write(data)` | **原始字节**写入（`bytes` / `bytearray` / `memoryview`）；绕过协议层处理（如 MCCP3 压缩），**脚本勿用** |

> `exec_code` / `exec_code_async` / `exec_text` / `exec_text_async` 是命令执行的底层实现，脚本应使用上表接口。`write_eof` 为内部断开实现。

## 4. 会话变量

| 成员 | 签名 / 类型 | 说明 |
|---|---|---|
| `vars` | `ObservableDict`（只读属性） | 点访问变量：`session.vars.hp`、`session.vars.hp = 100`；只有真实变化才产出变量事件 |
| `getVariable` | `getVariable(name, default=None)` | 取变量；支持下标路径（如 `bag[0]`、`bag[hp]`，下标 key 直接取方括号内文本、不剥引号）；不存在返回 `default` |
| `setVariable` | `setVariable(name, value)` | 设变量（名称必须为 `str`） |
| `delVariable` | `delVariable(name)` | 删除变量（不是设为 `None`） |
| `getVariables` | `getVariables(names) -> tuple` | 批量取；`names` 为 list 或 tuple，返回同序元组 |
| `setVariables` | `setVariables(names, values)` | 批量设；`names` 与 `values` 均为 list/tuple 且长度必须相等 |
| `updateVariables` | `updateVariables(kvdict)` | 用字典批量写入（不存在则新增） |

> 变量容器历史 / 订阅相关方法（`watch` / `unwatch` / `history` / `previous` / `delta` / `quiet` / `touch` / `reset_history`）见 [事件与回调速查](events-and-callbacks.md)。

## 5. 全局变量（跨会话）

| 成员 | 签名 / 类型 | 说明 |
|---|---|---|
| `application.globals` | `DotDict` | 应用级全局变量字典（`session.globals` 是同一对象的别名）；纯内存，不持久化 |
| `application.get_globals` | `get_globals(name, default=None)` | 取全局变量 |
| `application.set_globals` | `set_globals(name, value)` | 设全局变量（任意类型） |
| `application.del_globals` | `del_globals(name)` | 删除全局变量 |
| `session.getGlobal` / `setGlobal` / `delGlobal` | 同签名 | 转发到 `application.*` 的会话侧快捷方法 |

## 6. 对象访问器与增删

| 成员 | 签名 / 类型 | 说明 |
|---|---|---|
| `tris` / `alis` / `cmds` / `timers` / `gmcp` / `wris` | 只读点访问器 | 分别按 `id` 访问触发器 / 别名 / 命令 / 定时器 / GMCP 触发器 / 条件订阅：`session.tris.mytri.enabled = False` |
| `addObject` / `addObjects` | `addObject(obj)` / `addObjects(objs)` | 对象构造时已自动加入会话，通常无需调用；`objs` 支持 list / tuple / dict |
| `addAlias` / `addAliases` | 单个 / 多个 | 别名专用加入方法（同上，通常无需调用） |
| `addTrigger` / `addTriggers` | 单个 / 多个 | 触发器专用加入方法 |
| `addTimer` / `addTimers` | 单个 / 多个 | 定时器专用加入方法 |
| `addGMCP` / `addGMCPs` | 单个 / 多个 | GMCP 触发器专用加入方法 |
| `addCommand` / `addCommands` | 单个 / 多个 | 命令专用加入方法 |
| `delObject` / `delObjects` | 对象、list、tuple、dict 均可 | 移除一个或一组对象（内部按类型分派并做卸载清理） |
| `delAlias` / `delAliases` | 对象或 `id` | 移除别名 |
| `delTrigger` / `delTriggers` | 对象或 `id` | 移除触发器 |
| `delTimer` / `delTimers` | 对象或 `id` | 移除定时器 |
| `delGMCP` / `delGMCPs` | 对象或 `id` | 移除 GMCP 触发器 |
| `delCommand` / `delCommands` | 对象或 `id` | 移除命令（会调用 `unload()` / `__unload__()`） |
| `delWatcher` / `delWatchers` | 对象或 `id` | 移除条件订阅（反注册条件 + 退订总线） |
| `enableGroup` | `enableGroup(group, enabled=True, subgroup=True, types=(Alias, Trigger, Command, Timer, GMCPTrigger, Watcher))` | 成组启用 / 禁用；`subgroup=True` 时连同 `group.*` 子组；返回 6 元计数 `[别名, 触发器, 命令, 定时器, GMCP, 条件订阅]` |
| `deleteGroup` | `deleteGroup(group, subgroup=True, types=(...))` | 成组删除；返回同结构 6 元计数 |

## 7. 连接

| 成员 | 签名 / 类型 | 说明 |
|---|---|---|
| `connect` | `await connect(local_addr=None, proxy=None)` | 建立到 MUD 服务器的 TCP 连接（可指定本地出口地址或 socks5 代理） |
| `open` | `open(local_addr=None, proxy=None)` | 同步入口：内部 `create_task(connect(...))` |
| `reconnect` | `await reconnect(timeout=15)` | 等待 `timeout` 秒后重连（`client.auto_reconnect=True` 时自动调用） |
| `disconnect` | `disconnect()` | 断开连接（已连接时发送 EOF / 关闭传输） |
| `connected` | `bool`（只读） | 当前是否已连接 |
| `duration` | `float`（只读） | 已连接时长（秒）；未连接为 `0` |
| `idletime` | `float`（只读） | 空闲秒数（距最后一次写入）；未连接为 `-1` |
| `event_connected` | 可读写属性 | 赋值 `fn(session)`，连接成功后调用 |
| `event_disconnected` | 可读写属性 | 赋值 `fn(session)`，断开连接后调用 |
| `host` / `port` | `str` / `int` | 会话目标服务器与端口 |
| `local_address` / `proxy` | `str \| None` | 会话网络出口配置（`#connect >>...` 可覆盖并持久到重连使用） |

## 8. 任务

| 方法 | 签名 | 说明 |
|---|---|---|
| `create_task` | `create_task(coro, *args, name=None) -> asyncio.Task` | 创建并纳入会话管理的任务；接受协程或其它可等待对象（如 Trigger / Watcher）；任务完成后自动移出清单 |
| `remove_task` | `remove_task(task, msg=None) -> bool` | 取消并从清单移除任务（`msg` 保留兼容、未使用） |
| `clean_finished_tasks` | `clean_finished_tasks()` | 兼容遗留接口；任务完成后已自动清理，通常无需调用 |

## 9. 面板与命令补全

| 成员 | 签名 / 类型 | 说明 |
|---|---|---|
| `setOverview` | `setOverview(fn)` | 会话概览生成器：`fn()` 返回扁平 `dict`，会合并到默认 `{"ID", "CONNECTED"}` 上；非 callable 被忽略 |
| `overview_maker` | 只读属性 | 当前概览生成器；未设置时返回 `lambda: {}` |
| `setStatusLayout` | `setStatusLayout(fn)` | 状态面板布局生成器：`fn()` 返回 `list[dict]`（widget 数组） |
| `setStatusData` | `setStatusData(fn)` | 状态面板数据生成器：`fn()` 返回扁平 `dict` |
| `setCompletionPredictor` | `setCompletionPredictor(fn)` | 命令补全预测函数：`fn(prefix)` 返回 `CompletionResult` 或候选简写（同步纯函数） |
| `completion_predictor` | 只读属性 | 当前补全预测函数；未设置时返回空结果函数 |

布局 / 数据 schema 见 [状态面板 schema 速查](status-panel-schema.md)。

## 10. 模块、插件与记录器

| 成员 | 签名 / 类型 | 说明 |
|---|---|---|
| `modules` | `OrderedDict[str, ModuleInfo]`（只读） | 本会话已加载模块；每项有 `.module`（模块对象）、`.config`（`IConfig` 实例映射）、`.name`、`.filename`、`.relativeFilename`、`.ismainmodule` |
| `plugins` | `DotDict`（只读） | 全部已加载插件的点访问器（等同 `session.application.plugins`） |
| `load_module` | `load_module(module_names)` | 加载字符串或字符串列表/元组对应的模块；名称是插件名时触发该插件的会话创建钩子 |
| `unload_module` | `unload_module(module_names)` | 卸载模块（调用 `IConfig.__unload__`）；插件名触发会话销毁钩子 |
| `reload_module` | `reload_module(module_names=None)` | 重载指定模块；不传参时重载本会话全部模块 |
| `getLogger` | `getLogger(name, mode="a", encoding="utf-8", encoding_errors="ignore", raw=False)` | 获取 / 创建**本会话**记录器（命名 Logger 写入本会话库 `logger_logs`；`mode` 支持 `a` 追加、`w` 覆写、`n` 新建批次） |
| `closeLoggers` | `closeLoggers()` | 停用并移除本会话的全部记录器（不影响其它会话） |
| `getHttpClient` | `getHttpClient() -> HttpClient` | 返回异步 HTTP 客户端包装：`await start()`、`await retrieveWebpage(url)`、`await retrieveWebImage(url)`、`imageToBase64(image_bytes, image_name)`、`await close()` |
| `watch` | `watch(condition, handler=None, *, id=None, group="", enabled=True, policy=None, code=None, oneShot=False) -> Watcher` | 程序化订阅条件；`handler` 与 `code` **互斥**（同时给出抛 `ValueError`）；`handler` 可省略 |
| `watcher_registry` | `WatcherRegistry`（只读） | 本会话的条件注册表 |
| `commandHistory` | `RingBuffer[str]`（只读） | 发送过的命令历史；正序=旧→新；容量 `max(9, client.history_records)`（满则覆盖最旧；无 `__setitem__`） |

## 11. 其它常用属性

| 属性 | 说明 |
|---|---|
| `name` | 会话名（创建会话时传入的 `name`；预设路径下即角色名） |
| `application` | 所属 `PyMudApp`（MUD 核心对象，经它访问 `sessions` / `globals` / `event_bus` / `settings`） |
| `context` | 会话上下文（`server` / `client` / `address` 等配置） |
| `loop` | 会话绑定的 asyncio 事件循环 |
| `last_command` | 最近一次人工输入的命令文本 |

## 12. 不存在的名字（避免误用）

| 名字 | 实际情况 |
|---|---|
| `wait` | **不存在**；`#wait` / `#wa` 是嵌入命令。异步等待用 `asyncio.sleep`，或等待触发器 / 条件订阅 |
| `wait_for` | **不存在**；触发器用 `await tri`（可配 `asyncio.wait_for`），条件用 `await watcher` 或 `await watcher.wait(timeout=...)`，触发器组等待用 `wait_triggers(...)` |
| `send` | **不存在**；发送用 `writeline` / `exec_command` / `exec` 或对应的异步形式 |
| `log` | 是**实例字段**（默认会话日志，由 `getLogger(session.name)` 创建），**不是方法**；只作 trace_enabled 开关，不写 `logger_logs`，详见 [日志与回放](../logging.md) |
| `echo` | **不是** `Session` 方法；`#echo` 是嵌入命令（等价 `#test`，模拟收到文本以触发触发器） |
| `clear` | **不是** `Session` 方法；`#clear` / `#cls` 是嵌入命令（清空当前会话的终端显示缓冲） |

## 13. 待补充（需实测 / 核对）

- `info` / `warning` / `error` 的 `style` 参数目前传入后不参与渲染，确认是否计划生效。
- `session.context` 各字段作为脚本公开 API 的稳定范围待确认。
- `getHttpClient()` 返回对象各级方法的异常行为（网络失败 / 非 200）需实测。
- `exec_async` 与 `exec_command_async` 的返回值在纯文本命令与含 `#` 代码块两种路径下不一致，需核对并按需记为已知行为。
