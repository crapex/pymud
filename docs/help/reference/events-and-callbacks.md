# 事件与回调速查

> 会话对象回调签名、变量/条件事件、应用事件总线与会话事件类型速查。
> 适用版本：api_version 0.44.0 · 自 0.27 起

## 1. 本页覆盖

| 类别 | 内容 |
|---|---|
| 对象回调 | Trigger / Alias / Timer / GMCPTrigger / Watcher / Command 的回调签名 |
| 等待与取消 | `await` 等待对象、返回值 `State`、取消异常 |
| 变量事件 | `VarChangedEvent` 字段、`ObservableDict` 监听接口 |
| 条件事件 | `ConditionMatchedEvent` 字段 |
| 事件总线 | `EventBus` 订阅 / 发布 / 退订与 `Subscription` |
| 会话事件 | `EventType`、`MudEvent`、连接事件回调 |
| 异常处理 | 回调和 `@exception` / `print_exception` |

## 2. 对象回调签名

普通对象通过构造函数 kwargs（`onSuccess=` / `onFailure=` / `onTimeout=`）或子类覆盖同名方法提供回调；装饰器创建的对象把被装饰方法作为回调。

| 对象 | 回调 | 回调签名 | 说明 |
|---|---|---|---|
| `Trigger` | `onSuccess` | `(id, line, wildcards)` | `line` 为匹配行（多行匹配时为按 `\n` 拼接的整段）；`wildcards` 为正则捕获组元组 |
| `Trigger` / `SimpleTrigger` | `onFailure` / `onTimeout` | `(id, line, wildcards)` | 匹配路径目前只产出 `SUCCESS` / `NOTSET`，不会触发这两个回调 |
| `Alias` / `SimpleAlias` | `onSuccess` | `(id, line, wildcards)` | 参数同 `Trigger`（本地输入行） |
| `Timer` / `SimpleTimer` | `onSuccess` | `(id)` | `oneShot=False` 时按 `timeout` 周期重复调用 |
| `GMCPTrigger` | `onSuccess` | `(id, value, value_exp)` | `value` 为 GMCP 原始字符串；`value_exp` 为 JSON 解析结果，解析失败时为原字符串 |
| `Watcher` / `SimpleWatcher` | `onSuccess` | `(id, event)` | `event` 为 `ConditionMatchedEvent` |
| `Command` 子类 | `execute(cmd, *args, **kwargs)` | `async def` | 子类必须覆盖；由 `session.exec*` 调用 |
| `SimpleCommand` | `onSuccess` / `onFailure` / `onTimeout` | 见下 | **关键字参数**，不是位置参数 |

`SimpleCommand` 的回调参数：

| 回调 | 调用形式 |
|---|---|
| `onSuccess` | `onSuccess(name=self.id, cmd=cmd, line="", wildcards=[])` |
| `onFailure` | `onFailure(name=self.id, cmd=cmd, line="", wildcards=[])` |
| `onTimeout` | `onTimeout(name=self.id, cmd=cmd, timeout=self.timeout)` |

| 要点 | 说明 |
|---|---|
| 回调可以是协程函数 | 协程回调经对象/会话的 `create_task` 异步调度；同步回调就地执行 |
| 回调异常 | 对象回调的异常会被捕获并经 `print_exception(session, e, 回调)` 打印，不影响其它对象；`Command.execute` 子类异常按普通任务异常处理 |
| `BaseObject` 默认 `onFailure` / `onTimeout` | 存在但默认为空实现（`SimpleCommand` 才会实际调用） |
| 装饰器回调所在方法 | 第一个参数是 `self`（`IConfig` 实例），其后参数与上表一致 |

## 3. 等待对象与 `State`

| 写法 | 适用对象 | 返回 | 说明 |
|---|---|---|---|
| `await tri` / `await tri.triggered()` | `Trigger` | `State` | 两者等价；等待期间对象被删除抛 `TriggerCancelled` |
| `await alias.matched()` | `Alias` | `State` | `Alias` 没有 `triggered()` |
| `await gmcp_trigger.triggered()` | `GMCPTrigger` | `State` | **不支持 `await gmcp_trigger`**（无 `__await__`）；`result` 固定为 `True` 而非 `SUCCESS` 常量 |
| `await watcher` | `Watcher` | `ConditionMatchedEvent` | 等价于 `await watcher.wait()` |
| `await watcher.wait(timeout=None)` | `Watcher` | `ConditionMatchedEvent` | 超时抛 `asyncio.TimeoutError`；等待的是「条件成立」，不受 `policy`/latch 抑制 |

**`State` 命名元组字段**：`(result, id, line, wildcards)`。`result` 取值常量定义在 `BaseObject`：`NOTSET = -1`、`FAILURE = 0`、`SUCCESS = 1`、`TIMEOUT = 2`、`ABORT = 3`。

| 要点 | 说明 |
|---|---|
| `Watcher` 已成立时 | 立即返回一个**合成快照事件**（`event.trigger.change == "snapshot"`、`seq == 0`），不等待下一次变化 |
| 同一 `Watcher` 重复 `await` | 每次等待独立；等待返回后订阅**保持注册**，用完自行 `reset()` |
| `Watcher.reset()` | 注销条件 + 退订总线 + 移出会话订阅清单（对象彻底失效，与 `Trigger.reset()` 不同） |
| `Watcher` 等待超时后 | 订阅仍保留，可继续等待 |

## 4. 取消异常

| 异常 | 抛出时机 | 继承 |
|---|---|---|
| `ObjectCancelled` | 公共基类，脚本可统一捕获 | `Exception` |
| `TriggerCancelled` | 等待中的 `Trigger` / `Alias` 被删除（`unload()`）；对已删除对象再等待立即抛出 | `ObjectCancelled` |
| `WatcherCancelled` | 等待中的 `Watcher` 被反注册（`reset()` / `unload()`）；对已反注册对象 `wait()` 立即抛出 | `ObjectCancelled` |

- 三个异常均从 `pymud` 顶层导出。
- `SimpleCommand` 等待的触发器若被删除（`ObjectCancelled`），该命令按 `TIMEOUT` 处理，不会把异常抛给调用方。

## 5. 变量变化事件 `VarChangedEvent`

导入位置：`from pymud.extras.observable import VarChangedEvent`（**不在顶层导出**）。它是 `Event` 子类。

| 字段 | 类型 | 说明 |
|---|---|---|
| `scope` | `str` | 作用域：会话名；全局变量为 `"global"` |
| `key` | `str` | 变量名 |
| `old_value` | 任意 | 旧值；原先不存在时为 `MISSING` |
| `new_value` | 任意 | 新值；删除时同样为 `MISSING` |
| `change` | `str` | `"set"`（写入）/ `"delete"`（删除）/ `"nested"`（嵌套值变化冒泡或 `touch`） |
| `direction` | `str` | `"up"` / `"down"` / `"none"`（数值可比较时才有方向） |
| `delta` | `number \| None` | 变化量 `new - old`；不可比较时为 `None` |
| `seq` | `int` | 会话内单调递增序号 |
| `at` | `float` | 变化时刻（墙钟秒） |

产生与派发时机：

- 只有**真实变化**（类型或值不同）才发事件；重复赋同值不发。
- 写入同步瞬间：先更新容器与历史，再触发条件求值，并通过 `publish_nowait` 把事件入队异步派发。
- `session.vars.quiet()` 上下文内不产生事件、不记历史；`session.vars.touch(key)` 产生 `change="nested"` 且不记历史样本。
- 变量变化**不写入 Trace**（只有条件命中才写）。

## 6. 可观察变量容器 `ObservableDict`

`session.vars` 是 `ObservableDict`（继承 `DotDict`，键只允许 `str`）。

| 成员 | 签名 | 说明 |
|---|---|---|
| `watch(key)` | 返回 `None` | 开始为该 key 保留历史（条件依赖的 key 由注册表自动调用） |
| `unwatch(key)` | 返回 `None` | 停止保留并清空样本 |
| `history(key)` | `tuple[VarSample, ...]` | 历史样本（旧 → 新）；未 watch 时为空元组 |
| `previous(key)` | 任意 | 上一个值；无历史返回 `MISSING` |
| `delta(key)` | `number \| None` | 最近一次变化量；不可比较或无历史为 `None` |
| `reset_history()` | — | 清空全部历史 |
| `quiet()` | 上下文管理器 | 块内写入不产事件、不记历史 |
| `touch(key)` | — | 对已有键产生 `nested` 事件（值不变） |
| `bind(bus=, scope=, registry=)` | — | 重新绑定总线 / 作用域 / 注册表（反序列化后使用） |
| `bus` / `scope` / `registry` | 只读属性 | 不要把这些名字用作变量名（属性被占用） |

## 7. 条件命中事件 `ConditionMatchedEvent`

导入位置：`from pymud.extras.observable import ConditionMatchedEvent`（**不在顶层导出**）。它是 `Event` 子类。

| 字段 | 类型 | 说明 |
|---|---|---|
| `scope` | `str` | 会话名 |
| `watcher_id` | `str` | 命中的 watcher id |
| `condition` | `Condition` | 命中的条件对象 |
| `trigger` | `VarChangedEvent` | 引发本次求值的变化事件；「已成立立即返回」时为合成快照（`change="snapshot"`、`seq=0`） |
| `values` | `dict[str, Any]` | 条件涉及的变量当前值快照 |
| `history` | `dict[str, tuple[VarSample, ...]]` | 条件涉及的变量历史序列快照 |
| `matched_at` | `float` | 命中时刻（墙钟秒） |

**条件命中写入 Trace**（`watcher_fired`）：由 `client.trace_watchers`（默认 `True`）控制，占用 Trace `seq`、进环形缓冲、可补发重放；字段为 `watcher_id / group / condition(repr) / policy / key / change / direction / delta / old_value / new_value / values`；不可序列化的值降级为 `repr`，原样记录敏感值。前端渲染调试行由 `terminal.watcher_debug`（默认 `True`）单独控制，两个开关互相独立。

## 8. 应用事件总线 `EventBus`

`session.application.event_bus` 是应用级单例（`EventBus`）。导入 `from pymud.extras.eventbus import Event, Subscription`。

| 方法 / 属性 | 签名 | 说明 |
|---|---|---|
| `subscribe` | `subscribe(event_type, handler) -> Subscription` | `event_type` 必须是 `Event` 子类；`handler` 为同步或异步可调用；订阅基类可收到子类事件 |
| `publish` | `await publish(event)` | 直接按订阅顺序派发，等待全部处理完 |
| `publish_nowait` | `publish_nowait(event) -> bool` | 同步入队，由内部 dispatcher 按 FIFO 串行派发；总线关闭或无运行事件循环时记 warning 并返回 `False` |
| `drain` | `await drain()` | 等待队列中已入队事件派发完毕 |
| `has_subscribers` | `has_subscribers(event_type) -> bool` | 是否有该类型订阅者 |
| `Subscription.unsubscribe()` | — | 退订 |
| `Subscription.is_active` | 只读 | 订阅是否仍有效 |
| `Subscription` 上下文管理 | `with sub:` / `async with sub:` | 退出时自动退订 |

| 要点 | 说明 |
|---|---|
| 处理顺序 | 按订阅先后顺序执行 |
| 处理函数异常 | 捕获并记日志，**不影响其它处理函数** |
| 退订生效 | 只影响之后的派发选择；已选中的处理函数仍可能执行 |
| 线程模型 | 设计用于单事件循环，非线程安全 |

## 9. 会话事件类型 `EventType` 与 `MudEvent`

`EventType` 与 `MudEvent` 可从 `pymud` 顶层导入。

| `EventType` 成员 | 值 | 说明 |
|---|---|---|
| `SESSION_DATA` | `"session_data"` | 会话数据点键（状态面板 / 概览 / 连接状态等） |
| `SESSION_TEXT` | `"session_text"` | 会话文本（Trace 行；`seq` 为 Trace 序号） |
| `SESSION_VIEW` | `"session_view"` | 一次性视图内容：进终端，不进 Trace、不占 `seq`、不补发重放 |
| `SESSION_IMAGE` | `"session_image"` | 会话图片（base64） |
| `APP_MESSAGE` | `"app_message"` | 应用层发往客户端的消息（如右侧面板广播） |
| `APP_CONTROL` | `"app_control"` | 应用层发往客户端的控制指令（如清屏） |

`MudEvent` 字段：`type`（`EventType`）、`raw_data`（`str`，JSON 字符串）、`timestamp`（UTC `datetime`）、`seq`（`SESSION_TEXT` 为 Trace 序号，其它为 `-1`）。

## 10. 连接事件回调

| 属性 | 赋值形式 | 说明 |
|---|---|---|
| `session.event_connected` | `session.event_connected = fn` | 连接成功后调用 `fn(session)` |
| `session.event_disconnected` | `session.event_disconnected = fn` | 断开连接后调用 `fn(session)` |

- 与对象回调不同，这两个回调只以 `session` 一个参数调用；通常在 `IConfig.__init__` 中设置，并在 `__unload__` 中清理。

## 11. 异常处理：`@exception` 与 `print_exception`

| 名字 | 用法 | 说明 |
|---|---|---|
| `@exception` | `@exception`（**无括号**）装饰方法 | 同时支持同步与异步方法；捕获异常后打印，不向外抛 |
| `print_exception(session, e, func=None)` | 直接调用 | 输出错误提示（含函数名 / 文件 / 行号 / 异常类型）与完整 traceback，写入 `session.error` |

| 要点 | 说明 |
|---|---|
| 如何找到会话 | 被装饰方法所属实例为 `Session` 时用自身；为 `BaseObject` / `IConfig` / `ModuleInfo` 时用其 `.session`；否则重新抛出异常 |
| 导入位置 | `from pymud import exception, print_exception` |
| 旧名 | `@async_exception` **不存在**，统一使用 `@exception` |

## 12. 待补充（需实测 / 核对）

- `GMCPTrigger` 回调中同步回调抛异常时的 `event.set` 是否被跳过，需实测确认。
- `SimpleCommand` 在 `retry_tri` 连续命中达到 `MAX_RETRY=20` 后的实际耗时（每轮含 `sleep(2)`）需实测并给出建议。
- `Watcher.wait()` 在 `oneShot=True` 时等待路径与回调路径同时命中时的表现需实测确认。
- `EventBus.publish_nowait` 在无运行事件循环时返回 `False` 的调用场景（例如模块加载期）需实测确认提示日志。
