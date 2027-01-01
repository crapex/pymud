# 匹配对象

> Trigger / Alias / Timer / GMCPTrigger / Command / Watcher 及 `Simple*` 变体的构造、回调与生命周期。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖
- 六类对象的用途、构造与回调签名
- 通用参数：`id/group/enabled/priority/timeout/sync/oneShot`
- 匹配参数：`patterns/isRegExp/ignoreCase/keepEval/raw/expandVar`
- `Simple*` 变体与 `Command`
- 点访问器、删除方法与 `enableGroup`
- 状态 `State`、常量与 `await` 等待

## 2. 对象一览与回调签名

所有对象创建时**自动加入所属会话**，可随时用点访问器取用。装饰器写法与对象构造等价（见 [装饰器](decorators.md)）。

| 对象 | 主要用途 | 构造位置参数 | `onSuccess` 回调签名 |
|---|---|---|---|
| `Trigger` | 匹配服务器文本行 | `(session, patterns, *args, **kwargs)` | `(id, line, wildcards)` |
| `Alias` | 匹配用户输入/命令文本 | `(session, patterns, *args, **kwargs)` | `(id, line, wildcards)` |
| `Timer` | 周期定时 | `(session, *args, **kwargs)`，间隔用 `timeout=` | `(id)` |
| `GMCPTrigger` | 按 GMCP 包名触发 | `(session, name, *args, **kwargs)`，`id` 固定为 `name` | `(id, value, value_exp)` |
| `Command` | 封装“匹配输入 → 异步执行”的命令对象（**必须继承**） | `(session=None, patterns=None, *args, **kwargs)` | 由 `execute()` 驱动 |
| `Watcher` | 变量条件订阅（详见 [watcher.md](watcher.md)） | `(session, condition, *args, **kwargs)` | `(id, event)` |

- 匹配类回调中 `wildcards` 是捕获组序列（对应 `%1`、`%2`…），`line` 为匹配文本；多行触发时 `line` 为多行拼接文本。
- `GMCPTrigger` 的 `value` 是原始文本，`value_exp` 是尝试 `json.loads` 后的值（解析失败时为原文本）。
- 回调可传构造参数 `onSuccess=` / `onFailure=` / `onTimeout=`，也可以继承子类覆盖同名方法。**没有 `setCallback(...)` 类方法**。
- 对匹配类（Trigger/Alias），普通匹配只产生成功结果；`onFailure` / `onTimeout` 主要在 `SimpleCommand` / 自定义 `Command` 流程中使用。

```python
from pymud import Trigger, SimpleAlias, SimpleTimer

# 回调式：通过 onSuccess 传入
tri = Trigger(session, r"^你被(.+)攻击", group="fight",
              onSuccess=lambda id, line, wildcards: session.warning(line))

# 代码块式：Simple* 变体用第二个位置参数写代码
SimpleAlias(session, r"^kill\s(.+)$", "kill %1;look", group="fight")
SimpleTimer(session, "#save", timeout=10, group="auto")
```

## 3. 通用参数（BaseObject）

| 参数 | 默认值 | 说明 |
|---|---|---|
| `id` | 自动生成（如 `tri_1`） | 唯一标识；`GMCPTrigger` 的 id 就是 `name` |
| `group` | `""` | 分组名，用于 `enableGroup` / `#t+` / `#t-`；支持 `父组.子组` 命名 |
| `enabled` | `True` | 是否启用；禁用对象不参与匹配/回调（当前同步 `exec_command` 的 Command 匹配例外，见 [执行 API](execution-api.md)） |
| `priority` | `100` | 优先级，**数值越小越先**匹配 |
| `timeout` | `10` | 超时秒数（`SimpleCommand` / `Command` 常用） |
| `sync` | `True` | 匹配类是否同步派发回调；`Command` 固定为 `False` |
| `oneShot` | `False` | 只生效一次；命中后失效/移除（Timer 停止后续周期，Watcher 完全注销） |
| `onSuccess` / `onFailure` / `onTimeout` | 空实现 | 回调函数，传入则覆盖子类默认方法 |

所有对象还提供 `reset()`（取消自身任务、清空事件）、`info/warning/error` 输出快捷方法。

## 4. 匹配参数（MatchObject）

适用于 `Trigger` / `Alias` / `Command`：

| 参数 | 默认值 | 说明 |
|---|---|---|
| `patterns` | `""` | 单个字符串表示单行匹配；列表/元组表示**多行顺序匹配**（主要用于 Trigger）。可读写属性，运行时改后即时生效 |
| `isRegExp` | `True` | 是否按 Python 正则匹配；`False` 时按子串包含匹配（仅单行字符串模式） |
| `ignoreCase` | `False` | 正则匹配忽略大小写 |
| `keepEval` | `False` | 命中后是否继续匹配后续对象（同优先级链上不中断） |
| `raw` | `False` | 是否匹配含 ANSI 控制序列的原始文本；普通匹配匹配去色后的文本 |
| `expandVar` | `True` | 保留参数；`Simple*` 的命令代码展开由代码块执行阶段处理 |

- 正则匹配使用 `re.match` 语义（从行首开始匹配），不是 `search`。
- 多行模式按顺序逐行推进，中间行不匹配会回到起始状态；匹配成功时 `line` 为参与匹配的各行拼接。

## 5. Simple* 变体与 Command

### 5.1 Simple* 变体

用一段命令代码（字符串）代替回调函数，代码中的 `%1`~`%9`、`%line`、`%raw`、`%var`、`@var` 会在执行时展开：

| 类型 | 构造 |
|---|---|
| `SimpleTrigger` | `SimpleTrigger(session, patterns, code, *args, **kwargs)` |
| `SimpleAlias` | `SimpleAlias(session, patterns, code, *args, **kwargs)` |
| `SimpleTimer` | `SimpleTimer(session, code, *args, **kwargs)`（周期用 `timeout=`） |
| `SimpleWatcher` | `SimpleWatcher(session, condition, code, *args, **kwargs)` |
| `SimpleCommand` | `SimpleCommand(session, patterns, succ_tri, *args, **kwargs)`；支持 `fail_tri=`、`retry_tri=` |

### 5.2 Command

- `Command` 用于把“匹配命令 → 发送 → 等待成功/失败/重试”封装成一个对象。**不要直接使用 `Command`，必须继承并覆盖 `async def execute(self, cmd, *args, **kwargs)`**。
- `Command` 强制 `sync=False`；通过 `session.exec_command(...)` / `exec(...)` 匹配到命令后，会在任务中执行其 `execute(cmd)`。
- 子类可在 `__unload__()` 中清理自己创建的对象；删除命令对象时会调用它。
- `SimpleCommand` 是现成封装：`succ_tri`（必填）为成功触发器或列表；`fail_tri` / `retry_tri` 通过关键字参数传入；`timeout` 控制每轮等待；`retry_tri` 命中时等待约 2 秒后重试，最多 `MAX_RETRY = 20` 次。其在成功/失败/超时时分别以关键字参数调用 `onSuccess(name=id, cmd=cmd, line="", wildcards=[])`、`onFailure(...)`、`onTimeout(name=id, cmd=cmd, timeout=timeout)`。
- **完整的用法、调用方式与常见坑见 [命令对象（Command）](command.md)。**

```python
from pymud import Command, Trigger

class CmdLook(Command):
    def __init__(self, session, *args, **kwargs):
        kwargs.setdefault("id", "cmd_look")
        super().__init__(session, patterns=r"^l$", *args, **kwargs)
        self.tri = Trigger(session, r"^你正站在", group="cmd.look", enabled=True)

    def __unload__(self):
        self.session.delObject(self.tri)

    async def execute(self, cmd, *args, **kwargs):
        self.session.writeline("look")
        state = await self.tri.triggered()
        return state
```

## 6. 访问、删除与分组启停

### 6.1 点访问器（只读属性）

| 属性 | 对应对象 |
|---|---|
| `session.tris` | Trigger（含 SimpleTrigger） |
| `session.alis` | Alias（含 SimpleAlias） |
| `session.cmds` | Command（含 SimpleCommand） |
| `session.timers` | Timer（含 SimpleTimer） |
| `session.gmcp` | GMCPTrigger |
| `session.wris` | Watcher（含 SimpleWatcher） |

- 这些容器是点访问字典：`session.tris.my_tri.enabled = False`，也可用下标 `session.cmds["cmd.xxx"]`。
- 运行中修改 `enabled` 立即生效；删除用专门的 `del*` 方法更安全。

### 6.2 删除方法

| 方法 | 接受参数 |
|---|---|
| `session.delObject(obj)` / `session.delObjects(objs)` | 对象本身、列表/元组、字典 |
| `session.delAlias(ali_or_id)` / `delAliases(iter)` | 对象或 id |
| `session.delTrigger(tri_or_id)` / `delTriggers(iter)` | 对象或 id |
| `session.delTimer(ti_or_id)` / `delTimers(iter)` | 对象或 id |
| `session.delCommand(cmd_or_id)` / `delCommands(iter)` | 对象或 id |
| `session.delGMCP(gmcp_or_id)` / `delGMCPs(iter)` | 对象或名称 |
| `session.delWatcher(wri_or_id)` / `delWatchers(iter)` | 对象或 id |

删除触发器/别名/命令会结束正在等待它们的协程（抛出取消异常，见 §7）；删除定时器会停止其计时任务。

### 6.3 `enableGroup`

```python
session.enableGroup(group, enabled=True, subgroup=True, types=(Alias, Trigger, Command, Timer, GMCPTrigger, Watcher))
```

- 按 `group` 批量启停对象，返回 6 个整数计数 `[Alias, Trigger, Command, Timer, GMCPTrigger, Watcher]`。
- `subgroup=True` 时同时作用于该组及 `group.*` 子组；`False` 只作用于精确同名组。
- `types` 可传单个类型或类型列表/元组，只操作指定类型。
- 对应嵌入命令 `#t+` / `#t-`；列出组内对象可用 `#tri =group` / `#tri >group`（`>` 含子组）。

## 7. 状态 State 与等待（await）

### 7.1 `State` 与结果常量

匹配/触发结果以命名元组返回：

```text
State(result, id, line, wildcards)
```

| 常量 | 值 | 含义 |
|---|---:|---|
| `SUCCESS` | `1` | 成功 |
| `FAILURE` | `0` | 失败 |
| `TIMEOUT` | `2` | 超时 |
| `ABORT` | `3` | 中止 |
| `NOTSET` | `-1` | 未设置/未匹配 |

- 常量可在任意对象类上取得（如 `Trigger.SUCCESS`）；`BaseObject` 未从 `pymud` 顶层导出，脚本中直接使用对象类常量或数值比较即可。
- `GMCPTrigger.triggered()` 返回的 `State` 中，`line` 是原始文本，第 4 项 `wildcards` 是解析后的 `value_exp`。

### 7.2 等待对象

| 写法 | 说明 |
|---|---|
| `await trigger.triggered()` / `await trigger` | 等待 Trigger 命中，返回 `State`（无 `timeout` 参数） |
| `await alias.matched()` | 等待 Alias 命中，返回 `State`；Alias 没有 `triggered()` 也没有直接 `await alias` |
| `await gmcp.triggered()` | 等待 GMCPTrigger 收到对应包，返回 `State` |
| `await watcher` / `await watcher.wait(timeout=...)` | 等待条件成立，返回 `ConditionMatchedEvent`（详见 [watcher.md](watcher.md)） |

- 等待期间对象被删除会抛出异常，避免协程永久挂起：
  - 匹配类对象（Trigger / Alias / Command）：`TriggerCancelled`（继承 `ObjectCancelled`）；
  - Watcher：`WatcherCancelled`（同样继承 `ObjectCancelled`）；
  - 统一捕获可写 `except ObjectCancelled:`。对象已删除后再等待会立即抛出同类异常。
- **`GMCPTrigger` 例外**：它不继承 `MatchObject`，删除或重置时只会清空自身事件、**不会唤醒正在 `await gmcp.triggered()` 的协程**；等待 GMCP 时请始终配合 `asyncio.wait_for(...)` 或 `wait_triggers(...)` 设超时。
- 等待没有内置超时；限时请使用 `asyncio.wait_for(tri.triggered(), timeout=5)` 或 `session.wait_triggers(..., timeout=...)`（见 [执行 API](execution-api.md)）。
- 定时器通过 `enabled=True` 启动周期任务；`enabled=False` 会取消；`timeout` 即触发间隔秒数（首次触发在等待一个间隔之后）。

```{warning}
触发器等对象要命中，必须 `enabled=True`，且不能处于被 `#ignore` 全局忽略的状态；若对象属于某分组被整体禁用，也会等不到结果。
```

## 8. 待补充（需实测 / 截图）
- 多行触发器在带 ANSI 颜色与 `raw=True` 下的匹配效果实测。
- 各类型删除后等待异常的完整终端示例。
