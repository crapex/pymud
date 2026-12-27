# 条件订阅（Watcher）

> 基于变量/条件的订阅：当条件成立时触发回调或 `await` 返回，而不是逐行匹配文本。
> 适用版本：api_version 0.44.0 · 自 0.27 起

## 1. 本页覆盖
- 何时用 Watcher、支持哪些条件
- `@watcher` / `Watcher` / `SimpleWatcher` / `session.watch`
- `policy`、`enabled`、`oneShot`
- `await watcher` / `wait(timeout)` 与一次性等待
- `ConditionMatchedEvent` 内容
- `#watcher` 命令、命中 Trace 与开关

## 2. 何时用 Watcher

- 当你要响应的是**变量状态/变化**（气血低于阈值、房间名等于某地、连续掉血、某变量被删除）而非某一行服务器文本时，用 Watcher。
- 典型的“文本触发器解析 → 写入变量 → Watcher 做决策”组合：触发器负责把 MUD 文本转成变量，Watcher 负责对变量做条件判断与派生动作。
- 条件对象从 `pymud` 顶层或 `pymud.extras.conditions` 导入：`Below` / `Above` / `Between` / `Equals` / `Truthy` / `Changed` / `Increased` / `Decreased` / `Deleted` / `Created` / `SetTo` / `ConsecutiveRise` / `ConsecutiveFall` / `StableFor` / `ChangedRecently` / `Predicate` / `Custom` / `StorePredicate`，组合类 `AllOf` / `AnyOf` / `Not`。完整语义见 [条件速查](../reference/conditions.md)。
- **变化型条件组合规则**：`AnyOf` 允许任意多个变化型条件；`AllOf` 直接子条件中最多一个含变化型（其余须为状态型/历史型）；`Not` 不接受含变化型子条件（均构造期抛 `TypeError`）。含变化型的组合默认触发策略为 `EDGE`。

## 3. 四种订阅方式

### 3.1 `@watcher` 装饰器（`IConfig` 内）

```python
from pymud import IConfig, AllOf, Below, watcher

class AlertConfig(IConfig):
    @watcher(AllOf(Below("hp", 30), Below("mp", 20)), id="wri_low", group="alert")
    def on_low(self, id, event):
        self.session.warning("血量或内力偏低")
```

回调签名（方法内）为 `(self, id, event)`；`event` 为 `ConditionMatchedEvent`。模块卸载时随 `IConfig` 自动反注册。

### 3.2 直接构造 `Watcher`

```python
from pymud import Watcher, Below

w = Watcher(
    session,
    Below("hp", 30),
    id="wri_hp",              # 省略则自动生成 wri_xxx
    group="alert",
    enabled=True,
    policy=None,              # 缺省按条件族自动选
    oneShot=False,
    onSuccess=lambda id, event: session.warning("血量低了"),
)
```

- 回调可通过 `onSuccess=` 传入，或子类覆盖 `onSuccess(self, id, event)`；**没有 `setCallback`**。
- 需要“条件成立直接执行一段命令代码”的形态用 `SimpleWatcher(session, condition, code, ...)`，代码块执行时可用 `%1` 等展开（`event` 作为上下文传入）。
- Watcher **没有 `keepEval` / `debounce` 参数**；去抖由条件族与 `policy` 控制。

### 3.3 `SimpleWatcher`

```python
from pymud import SimpleWatcher, Below

SimpleWatcher(session, Below("hp", 30), "use huaidan", id="wri_use", group="fight")
```

第二个位置参数是条件对象，第三个是命令代码。默认策略与 `Watcher` 相同（状态型条件 `RISING`，只由假变真触发一次）。

### 3.4 `session.watch(...)`

```python
w = session.watch(condition, handler=None, *, id=None, group="", enabled=True,
                  policy=None, code=None, oneShot=False)
```

- 返回一个 `Watcher` 对象（`code` 形态返回 `SimpleWatcher`）。
- `handler` 与 `code` **互斥**：同时给出会抛 `ValueError`；两者都省略则只做等待者（用于 `await`）。
- `session.watcher_registry` 是本会话的条件注册表（只读）。

## 4. 触发策略 `policy` 与开关

| 策略 | 语义 |
|---|---|
| `TriggerPolicy.EDGE` | 每次求值为真就触发（变化型条件的默认） |
| `TriggerPolicy.RISING` | 由假变真才触发（状态型/历史型条件的默认，带 latch 去抖） |
| `TriggerPolicy.FALLING` | 由真变假才触发 |
| `TriggerPolicy.ANY` | 每次求值都触发（无论真假） |

- `policy` 缺省时自动选择：条件带 `is_edge=True`（变化型）用 `EDGE`，其余用 `RISING`。
- 注册时会静默求值一次预置 latch；`enabled=False` 的对象不求值、不更新 latch，重新启用不会补触发历史命中。
- `watcher.enabled = False/True` 立即同步到注册表；`session.enableGroup(group, enabled, subgroup, [Watcher])` 或 `#t+` / `#t-` 也会操作条件订阅。
- `oneShot=True`：命中（或被等待消费）后**完全注销**（反注册条件、退订事件总线、移出会话清单），适合一次性等待。
- `reset()` 会反注册条件并退出会话清单（与触发器的 `reset()` 只清匹配状态不同）；`delWatcher` / `#wri <id> del` 走同样清理。

## 5. 等待条件成立（await）

| 写法 | 行为 |
|---|---|
| `event = await watcher` | 等价于 `await watcher.wait()` |
| `event = await watcher.wait(timeout=5)` | 限时等待；超时抛 `asyncio.TimeoutError` |
| `event = await session.watch(Below("hp", 30), oneShot=True)` | 一次性等待，条件成立后订阅自动消失 |
| `event = await asyncio.wait_for(watcher, 5)` | 另一种限时写法 |

`wait()` 的语义：

- 等的是**条件成立**，不受 `policy` 与 latch 去抖约束（策略抑制回调时等待者仍会被唤醒）。
- 等待时条件若**已经成立**，立即返回一个合成快照事件（`event.trigger.change == "snapshot"`）；否则等下一次写入使其成立，返回 `change` 为 `set` 或 `delete` 的事件。
- 每次等待独立，可对同一 watcher 多次 `await`；命中后不会自动反注册（需要清理请 `reset()` 或使用 `oneShot=True`）。
- 等待期间订阅被 `reset()` / 卸载 / 删除 → 抛 `WatcherCancelled`（继承 `ObjectCancelled`）；已失效的 watcher 立即抛同类异常。
- `oneShot=True` 且等待时条件已经成立：返回快照事件并同时注销订阅。

```{warning}
`await watcher` 等待的是“条件成立”，不是“回调将被触发”。若 watcher 被 `enabled=False` 禁用，注册表不求值，等待不会因后续变化被唤醒（等待时已成立仍会立即返回快照）。
```

## 6. `ConditionMatchedEvent` 内容

事件对象字段：

| 字段 | 内容 |
|---|---|
| `scope` | 作用域（会话名） |
| `watcher_id` | 命中的订阅 id |
| `condition` | 命中的条件对象 |
| `trigger` | 引发本次命中的 `VarChangedEvent`（`key` / `old_value` / `new_value` / `change` / `direction` / `delta` / `seq` / `at`；等待已成立时为 `change="snapshot"`） |
| `values` | 条件涉及变量的当前值字典（缺失变量为内部 `MISSING` 哨兵） |
| `history` | 条件涉及变量的历史样本序列（按需保留，最多 32 个样本，旧 → 新） |
| `matched_at` | 命中时刻（挂钟秒） |

- 历史只对被条件声明依赖的变量保留；样本为 `VarSample(at, value)`，`at` 为单调时刻。
- 回调可读取 `event.values["hp"]` 等快速判断，`event.history` 用于自定义分析。

## 7. `#watcher` 命令与命中记录

| 命令 | 作用 |
|---|---|
| `#watcher` / `#wri` | 列出本会话全部条件订阅 |
| `#wri {id}` | 查看指定订阅详情 |
| `#wri ={group}` / `#wri >{group}` | 列出组内 / 含子组订阅 |
| `#wri {id} on` / `off` / `del` | 启用 / 禁用 / 删除单个订阅 |
| `#wri ={group} on` / `off` / `del` | 组级启停/删除（`>` 含子组） |

- **`#watcher` 不能创建订阅**：条件需要条件对象，命令行只能查看、启停、删除；创建请用 `@watcher`、`Watcher`/`SimpleWatcher` 构造或 `session.watch(...)`。
- 命中记录：`client.trace_watchers`（默认开）为真时，每次命中会向会话 Trace 追加一条 `watcher_fired` 记录（占用 seq、进入环形缓冲、可被补发重放）；变量变化本身不进 Trace。
- 前端调试行显示由 `terminal.watcher_debug` 单独开关控制（默认开）；两个开关相互独立，都开启才能看到命中调试行。
- 命中事件中的变量值原样记录，敏感值（token/密码）可能进入历史；需要避免时不要依赖 `trace_watchers`，或改用 `Custom` 条件只暴露安全字段并关闭该开关。

## 8. 待补充（需实测 / 截图）
- 各条命令（`#wri` 列表/详情/组操作）的终端输出实拍。
- `watcher_fired` 调试行在 Web 终端的显示截图。
