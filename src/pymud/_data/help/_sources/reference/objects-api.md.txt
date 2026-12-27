# 对象与装饰器速查

> 会话对象（Trigger / Alias / Timer / Command / GMCPTrigger / Watcher）的构造参数、属性与装饰器对照。
> 适用版本：api_version 0.44.0 · 自 0.27 起

## 1. 本页覆盖

| 类别 | 内容 |
|---|---|
| 类层次 | `BaseObject` 及其子类、`Simple*` 变体 |
| 通用参数 | `id` / `group` / `enabled` / `priority` / `timeout` / `sync` / `oneShot` / 回调 |
| 各对象 | 匹配配置、等待、定时器、GMCP、条件订阅、命令对象 |
| 异常 | `ObjectCancelled` / `TriggerCancelled` / `WatcherCancelled` |
| 装饰器 | `@alias` / `@trigger` / `@timer` / `@gmcp` / `@watcher` / `@exception` 参数对照 |

## 2. 类层次与构造签名

| 类 | 基类 | 构造签名 | 说明 |
|---|---|---|---|
| `BaseObject` | — | `BaseObject(session, *args, **kwargs)` | 所有会话对象的基类，不直接使用 |
| `MatchObject` | `BaseObject` | `MatchObject(session, *args, **kwargs)` | 支持模式匹配的基类（`patterns` 等） |
| `Alias` | `MatchObject` | `Alias(session, patterns, *args, **kwargs)` | 别名（`__abbr__ = "ali"`） |
| `SimpleAlias` | `Alias` | `SimpleAlias(session, patterns, code, *args, **kwargs)` | 代码块形态的别名 |
| `Trigger` | `MatchObject` | `Trigger(session, patterns, *args, **kwargs)` | 触发器（`__abbr__ = "tri"`），可 `await` |
| `SimpleTrigger` | `Trigger` | `SimpleTrigger(session, patterns, code, *args, **kwargs)` | 代码块形态的触发器 |
| `Command` | `MatchObject` | `Command(session=None, patterns=None, *args, **kwargs)` | 命令对象基类，**必须继承并覆写 `execute`** |
| `SimpleCommand` | `Command` | `SimpleCommand(session, patterns, succ_tri, *args, **kwargs)` | 触发器组合式命令，kwargs 支持 `fail_tri=` / `retry_tri=` |
| `Timer` | `BaseObject` | `Timer(session, *args, **kwargs)` | 定时器（`__abbr__ = "ti"`），间隔用 `timeout=` |
| `SimpleTimer` | `Timer` | `SimpleTimer(session, code, *args, **kwargs)` | 代码块形态的定时器 |
| `GMCPTrigger` | `BaseObject` | `GMCPTrigger(session, name, *args, **kwargs)` | GMCP 触发器，`name` 即 id |
| `Watcher` | `BaseObject` | `Watcher(session, condition, *args, **kwargs)` | 条件订阅（`__abbr__ = "wri"`），可 `await` |
| `SimpleWatcher` | `Watcher` | `SimpleWatcher(session, condition, code, *args, **kwargs)` | 代码块形态的条件订阅 |

> 所有对象构造时会自动加入所属会话；`Simple*` 的第三个（或第二个）位置参数 `code` 是交给 `CodeBlock` 执行的命令代码字符串。

## 3. BaseObject 构造参数（kwargs）

| 关键字 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `id` | `str` | 自动生成 `__abbr___<序号>` | 唯一标识；同一会话内同类型对象不应重名 |
| `group` | `str` | `""` | 分组名；`group1.group2` 视为 `group1` 的子组（供分组启停 / 删除） |
| `enabled` | `bool` | `True` | 是否启用 |
| `priority` | `int` | `100` | 优先级，**越小越先匹配**（触发器 / 别名按此排序） |
| `timeout` | `float` | `10` | 超时秒数；`Timer` 中为**周期间隔**；`Watcher.wait()` 不使用该值 |
| `sync` | `bool` | `True` | 同步模式；`Command` **固定为 `False`** |
| `oneShot` | `bool` | `False` | 仅执行一次；`Trigger` / `Alias` 命中后移出会话；`Watcher` 命中或被等待消费后完全注销；`Timer` 触发一次后停止 |
| `onSuccess` | callable | `self.onSuccess` | 成功 / 命中回调（同步或 `async def`） |
| `onFailure` | callable | `self.onFailure` | 失败回调 |
| `onTimeout` | callable | `self.onTimeout` | 超时回调 |

## 4. BaseObject 属性与方法

| 成员 | 类型 / 签名 | 说明 |
|---|---|---|
| `session` | `Session` | 所属会话 |
| `id` / `group` / `priority` / `timeout` / `sync` / `oneShot` | 普通属性 | 见上表 |
| `enabled` | 读写属性 | 启停；`Watcher` / `Timer` 的 setter 有额外同步动作（见各自小节） |
| `State` | `namedtuple("State", ("result", "id", "line", "wildcards"))` | 等待 / 匹配结果 |
| `NOTSET` / `N` | `-1` | 未设置 / 未命中 |
| `FAILURE` / `F` | `0` | 失败 |
| `SUCCESS` / `S` | `1` | 成功 |
| `TIMEOUT` / `T` | `2` | 超时 |
| `ABORT` / `A` | `3` | 中止 |
| `onSuccess` / `onFailure` / `onTimeout` | 方法 | 默认实现只记 debug 日志；构造 kwargs 同名可替换为回调 |
| `create_task(coro, *args, name=None)` | 方法 | 创建任务，同时纳入本对象与会话管理 |
| `remove_task(task, msg=None)` | 方法 | 取消并从本对象 / 会话任务清单移除 |
| `reset()` | 方法 | 复位：清内部事件标记并取消本对象管理的任务（`Watcher` 的 `reset()` 语义不同，见下） |
| `set()` | 方法 | 人工设置内部事件标记（用于强制触发等待），仅异步等待生效 |
| `info` / `warning` / `error` | 方法 | 转发到所属会话输出（`debug` 只写 logging） |

## 5. MatchObject（Trigger / Alias / Command 共用）

| 构造关键字 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `patterns` | `str \| list[str] \| tuple[str]` | `""` | `str` = 单行模式；`list` / `tuple` = **多行连续匹配**（每项一行） |
| `ignoreCase` | `bool` | `False` | 正则是否忽略大小写（`re.I`） |
| `isRegExp` | `bool` | `True` | `True` 为 Python 正则（`re.match`，从行首匹配）；`False` 为子串包含匹配 |
| `expandVar` | `bool` | `True` | 是否展开变量（`@变量` / `%变量`） |
| `keepEval` | `bool` | `False` | 命中后是否继续匹配后续对象；`False` 时命中即停止后续触发器 / 别名 |
| `raw` | `bool` | `False` | 是否匹配含 ANSI 控制序列的原始行（`Trigger` 用；为 `False` 时匹配去控制码的纯文本） |

| 属性 / 方法 | 签名 | 说明 |
|---|---|---|
| `patterns` | 读写属性 | 运行时可改，改后即时生效（`str` 单行，可迭代对象多行） |
| `wildcards` | `list` | 最近一次匹配的捕获组列表 |
| `lines` | `list` | 最近一次匹配涉及的行（多行时为多行） |
| `multiline` | `bool` | 是否多行模式 |
| `linesToMatch` | `int` | 多行模式需连续匹配的行数（单行为 1） |
| `match(line, docallback=True)` | `-> State` | 由会话调用；脚本一般不用；`docallback=False` 只取匹配结果不执行回调 |
| `await matched()` | `-> State` | 异步等待匹配成功（`Trigger` 与 `Alias` 均可用）；等待期间对象被删除抛 `TriggerCancelled` |
| `unload()` | 方法 | 对象被移出会话时调用，结束等待中的协程（抛 `TriggerCancelled`） |

## 6. Trigger / Alias 与 Simple 变体

| 名称 | 说明 |
|---|---|
| `Trigger(session, patterns, ...)` | 匹配**服务器输出行**；支持 `raw`；可按优先级排序，首个命中且 `keepEval=False` 的对象会阻止后续触发器 |
| `Alias(session, patterns, ...)` | 匹配**本地输入行**（命令行输入或 `exec_command` / `exec` / `exec_text` 的文本）；没有 `raw` 参数 |
| `SimpleTrigger(session, patterns, code, ...)` | 命中时执行 `code`（`CodeBlock`）；代码块可用 `id`、`line`、`raw`、`wildcards` 占位 |
| `SimpleAlias(session, patterns, code, ...)` | 命中时执行 `code`（`CodeBlock`）；代码块可用 `id`、`line`、`wildcards` 占位 |
| `await tri` / `await tri.triggered()` | 等待触发器命中，返回 `State`（两者等价）；不限时，需限时用 `asyncio.wait_for(tri, 秒数)` |
| `await ali.matched()` | 等待别名匹配成功（`Alias` **没有** `triggered()`） |

## 7. Timer / SimpleTimer

| 成员 | 签名 / 类型 | 说明 |
|---|---|---|
| `Timer(session, timeout=秒, onSuccess=fn, ...)` | 构造 | `timeout` 是**间隔秒**（继承自 `BaseObject.timeout`，语义为周期） |
| `SimpleTimer(session, code, timeout=秒, ...)` | 构造 | 到期执行 `code`（`CodeBlock`），代码块可用 `id` |
| `enabled`（setter） | 读写属性 | 置 `True` 启动定时任务；置 `False` 触发 `reset()` 并取消任务 |
| `startTimer()` | 方法 | 启动定时任务（已启动则确保调度） |
| `reset()` | 方法 | 停止并取消定时任务（`_halt=True`） |
| `oneShot=True` | 构造关键字 | 触发一次后停止循环 |

## 8. GMCPTrigger

| 成员 | 签名 / 类型 | 说明 |
|---|---|---|
| `GMCPTrigger(session, name, *args, **kwargs)` | 构造 | `name` 为 GMCP 包名（如 `"Char.Vitals"`），同时作为对象 `id`（传入的 `id` 会被忽略） |
| 回调 | `(id, value, value_exp)` | `value` 为原始文本；`value_exp` 为 `json.loads` 解析结果，解析失败时为原文本 |
| `value` / `line` | 属性 | 最近一次收到的解析值 / 原始文本 |
| `await triggered()` | 方法 | 等待触发，返回 `State`（第四项为解析后的值）；**不支持** `await gmcp` 直接等待，可 `session.create_task(gmcp.triggered())` |
| `code=` 参数 | **不存在** | `GMCPTrigger` 没有 `code=` 构造参数，也没有对应的 `Simple*` 变体；需要代码块形态用 `@gmcp` 装饰器或子类覆写 `onSuccess` |

## 9. Watcher

| 成员 | 签名 / 类型 | 说明 |
|---|---|---|
| `Watcher(session, condition, *args, **kwargs)` | 构造 | `condition` 为条件对象（见 [条件速查](conditions.md)） |
| `policy=` | 构造关键字 | 触发策略 `TriggerPolicy`；缺省按条件族自动选（变化型 `EDGE`，其余 `RISING`） |
| `keepEval` / `debounce` | **不存在** | `Watcher` 没有 `keepEval`、`debounce` 参数；去抖由 `policy` + 内部 latch 实现 |
| `onSuccess` | 回调 `(id, event)` | `event` 为 `ConditionMatchedEvent` |
| `condition` / `policy` | 属性 | 条件对象 / 触发策略 |
| `enabled` | 读写属性 | setter 同步注册表：停用后不求值、不更新 latch |
| `await watcher` / `await watcher.wait(timeout=None)` | 方法 | 等待**条件成立**，返回 `ConditionMatchedEvent`；不受 `policy` 约束；`timeout=None` 为无限等待（不使用 `timeout` 属性）；等待期间被反注册抛 `WatcherCancelled` |
| `reset()` | 方法 | **完全注销**：反注册条件 + 退订事件总线 + 移出会话清单（与 Trigger / Alias 的 `reset()` 不同） |
| `unload()` | 方法 | 等同 `reset()`（供移除路径调用） |
| `SimpleWatcher(session, condition, code, ...)` | 构造 | 条件成立时执行 `code`；受 `policy` 约束；`onSuccess` 回调与 `code` 同时给出时回调优先 |

## 10. Command / SimpleCommand

| 成员 | 签名 / 类型 | 说明 |
|---|---|---|
| `Command` | `Command(session=None, patterns=None, *args, **kwargs)` | 基类；`sync` **固定为 `False`**；不能直接使用，必须子类化 |
| `execute` | `async def execute(self, cmd, *args, **kwargs)` | **必须覆写**的入口；由会话在命令匹配时调用（`exec_text` 中 `create_task(command.execute(cmdtext))`） |
| `reset()` | 方法 | 复位（基类实现：清内部事件并取消本对象的任务） |
| `__unload__(self)` | 方法 | 命令从会话移除时自动调用；子类覆写以清理自己创建的触发器 / 对象，并（推荐）调用 `super().__unload__()` |
| `unload(self)` | 方法 | 与 `__unload__` 同义，子类覆写其一即可 |
| `SimpleCommand(session, patterns, succ_tri, *args, **kwargs)` | 构造 | `succ_tri` 成功响应触发器（单个 `Trigger` 或可迭代）；kwargs 支持 `fail_tri=`、`retry_tri=`（单个或可迭代，可为 `None`） |
| `SimpleCommand.MAX_RETRY` | `20` | 重试触发器命中后最多重试次数；超过按失败处理（重试间隔 2 秒） |
| `SimpleCommand.execute` 行为 | — | 复位各触发器 → 等 0.1 秒 → `writeline(cmd)` → 等任一触发器 / 超时；成功 / 失败 / 重试分类处理 |

> `SimpleCommand` 的回调参数是**关键字参数**（`name` / `cmd` / `line` / `wildcards` 或 `timeout`），不是 `(id, line, wildcards)` 位置参数，详见 [事件与回调速查](events-and-callbacks.md)。

> `Command` 的完整用法（继承写法、标准骨架、调用方式、常见坑）见 [命令对象（Command）](../scripting/command.md)。

## 11. 异常

| 异常 | 继承 | 触发时机 |
|---|---|---|
| `ObjectCancelled` | `Exception` | 等待中的会话对象被删除 / 反注册时的公共基类 |
| `TriggerCancelled` | `ObjectCancelled` | 等待中的 `Trigger` / `Alias` 被删除（`await tri` / `await ali.matched()`）；已删除对象再等待立即抛出 |
| `WatcherCancelled` | `ObjectCancelled` | 等待中的 `Watcher` 被反注册（`reset()` / `unload()` / 命令行 `del`） |

三者均可从 `pymud` 顶层导入；脚本可统一 `except ObjectCancelled`。

## 12. 装饰器参数对照表

| 装饰器 | 必填位置参数 | 显式可选参数 | 等价对象 | 回调签名（方法形式） |
|---|---|---|---|---|
| `@alias(...)` | `patterns` | `id=None`、`group=""`、`enabled=True`、`ignoreCase=False`、`isRegExp=True`、`keepEval=False`、`expandVar=True`、`priority=100`、`oneShot=False` | `Alias(..., onSuccess=func)` | `(self, id, line, wildcards)` |
| `@trigger(...)` | `patterns` | 同 `@alias`，并多 `raw=False` | `Trigger(..., onSuccess=func)` | `(self, id, line, wildcards)` |
| `@timer(...)` | `timeout`（秒） | `id=None`、`group=""`、`enabled=True`（其余 BaseObject kwargs 可经 `**kwargs` 透传） | `Timer(..., onSuccess=func)` | `(self, id)` |
| `@gmcp(...)` | `name` | `group=""`、`enabled=True`（`**kwargs` 透传） | `GMCPTrigger(session, name, ..., onSuccess=func)` | `(self, id, value, value_exp)` |
| `@watcher(...)` | `condition` | `id=None`、`group=""`、`enabled=True`、`policy=None`（`**kwargs` 透传） | `Watcher(..., onSuccess=func)` | `(self, id, event)` |
| `@exception` | 无参（直接修饰方法） | — | 无（异常处理包装） | 原方法签名不变；同步 / 异步方法均可 |

装饰器要点：

| 要点 | 说明 |
|---|---|
| 导入 | 全部从 `pymud` 顶层导入：`from pymud import alias, trigger, timer, gmcp, watcher, exception` |
| 使用位置 | 写在 `IConfig` 子类的方法上；类实例化时由框架创建对应对象并注册到会话；模块卸载 / 重载时自动清理 |
| 叠加 | 同一方法可叠加多个装饰器（会创建多个对象共用一个回调） |
| `@exception` | 捕获方法异常并通过 `session.error` 输出错误与 traceback；若 `self` 不是 `Session` / 对象 / `IConfig` / 模块（无 `session` 可用）则重新抛出 |

## 13. 待补充（需实测 / 核对）

- `onFailure` / `onTimeout` 在普通 `Trigger` / `Alias` 上的实际触发路径（当前匹配流程只产生 `SUCCESS` / `NOTSET`）。
- `ABORT` 状态与 `BaseObject.set()` 在各类对象上的实际效果需实测。
- `SimpleCommand` 命中成功 / 失败 / 超时回调的参数形态与 `@exception` 叠加时的表现需实测。
- `@gmcp` 与 `@timer` 通过 `**kwargs` 透传 `oneShot` 等参数是否属于稳定用法待确认。
