# 异步与任务

> 脚本与后端共用同一个 asyncio 事件循环：弄清回调如何被调度、任务如何登记取消、以及怎样等待异步结果而不泄漏。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖
- 共用事件循环与同步/异步回调分流
- 任务登记、取消与清理接口
- 可 `await` 的对象（Trigger / GMCPTrigger / Watcher / Alias）
- 等待多个对象、超时与取消异常
- 阻塞事件循环、重入与清理
- 常见坑速查

## 2. 执行模型：一个事件循环，两种回调

- PyMUD 后端、WebSocket 刷新、MUD 连接和所有脚本运行在**同一个 asyncio 事件循环**中。任何同步阻塞（`time.sleep`、同步 HTTP 库、长时间纯 Python 计算）都会拖慢所有会话、状态推送和心跳。
- 回调统一按函数类型分流（`Alias` / `Trigger` / `Command` / `Timer` / `GMCPTrigger` / `Watcher` 一致）：
  - `async def` 回调 → 框架自动 `create_task` 挂到对象/会话任务集，当前匹配或变量派发流程立即继续；
  - 普通函数回调 → 当场直接调用。耗时逻辑请一律写成 `async def`。
- 命令执行链上的等待语义不同：
  - `session.exec_command(line)` 不等待 `Command.execute()` 完成，命令在后台任务中执行；
  - `await session.exec_command_async(line)` 逐条等待 `Command.execute()`，但匹配到 `Alias` 时其异步回调仍只是被建任务，不会被等到。
- 回调里抛出的异常由框架捕获并打印到会话错误输出（也可用 `@exception` 包装）；`Watcher` 的同步回调运行在事件总线派发任务内，异常同样被捕获打印，不影响其它订阅者，但耗时阻塞会同时拖住后续事件派发。

## 3. 任务管理

| 接口 | 说明 |
|---|---|
| `session.create_task(coro, *args, name=None)` | 创建任务并登记到会话任务集；完成自动移出 |
| `session.remove_task(task, msg=None)` | 取消任务并移出任务集 |
| `session.clean_finished_tasks()` | 兼容保留；任务完成时已自动清理 |
| `BaseObject.create_task(...)` | 对象级创建：同时登记到对象与会话，对象 `reset()` 时一并取消 |
| `BaseObject.remove_task(task)` | 取消对象任务 |
| `session.clean()` | 断线等场景调用：取消全部会话任务并复位对象；**保留已加载模块与变量** |
| `session.reset()` | 更彻底复位：清空对象/变量/历史并卸载模块（`#unload` 无参数触发） |

- 新代码请统一用 `session.create_task` 或对象 `.create_task`，**不要裸用 `asyncio.create_task`**——裸任务不会被会话清理、断线或 `#reload` 取消。
- `Timer` 的周期循环由定时器自身维护（`enabled` / `reset()` / 对象卸载时停止），脚本无需手动管理。
- `exec_command_after(秒, 行)` 内部同样通过 `session.create_task` 调度，会随会话清理被取消。

## 4. 可 `await` 的对象

| 对象 | 等待写法 | 返回值 |
|---|---|---|
| `Trigger` | `await tri` 或 `await tri.triggered()` | `State(result, id, line, wildcards)` |
| `GMCPTrigger` | `await gmcp.triggered()`（无 `__await__`） | `State(True, id, 原始文本, 解析值)` |
| `Watcher` | `await watcher` 或 `await watcher.wait(timeout=None)` | `ConditionMatchedEvent` |
| `Alias` | 用 `await alias.matched()`（无 `triggered` / `__await__`） | `State` |
| `Simple*` | 继承对应基类；`Simple*` 在命中时执行构造传入的代码块 | 同上 |

- `triggered()` / `matched()` 的语义是“**先复位事件、再等待下一次命中**”；在 `await` 之前完成的命中不会被收到。若担心“响应先于等待到达”，请在发送命令前就启动等待（见 [执行 API](execution-api.md)）。
- `Watcher.wait()` 的特殊语义：条件**当前已成立**时立即返回合成的快照事件（`event.trigger.change == "snapshot"`，`seq == 0`）；正常由写入触发时 `change` 为 `"set"` / `"delete"` 等。`wait()` 不受触发策略与去抖 latch 抑制，命中后订阅仍保留（`oneShot=True` 除外）。
- 一次等待对象请优先用 `oneShot=True` 或 `finally: session.delObject(...)` 清理临时对象。

```python
import asyncio
from pymud import Trigger

async def ask_and_wait(session, cmd, pattern, timeout=5):
    tri = Trigger(session, pattern, group="tmp")
    try:
        state = await asyncio.wait_for(
            session.waitfor(cmd, tri.triggered(), wait_time=0.05),
            timeout=timeout,
        )
        return state
    except asyncio.TimeoutError:
        session.warning(f"等待响应超时：{pattern}")
        return None
    finally:
        session.delObject(tri)   # 临时触发器用完即删
```

## 5. 等待多个对象与超时、取消

- 多个触发器一起等：
  - 推荐用 `await session.wait_triggers(line, ...)`（详见 [执行 API](execution-api.md)），内部为每个目标建等待任务、写行、按 `timeout` / `return_when` 等待，并自动取消未完成的任务。
  - 自己组合时可用 `asyncio.wait(tasks, timeout=..., return_when=asyncio.FIRST_COMPLETED)`；记得取消并移除仍在 pending 的任务（`session.remove_task`）。
- 超时与取消：
  - `Trigger.triggered()` / `Watcher.wait()` 都是等“下一次命中/成立”的协程；限时直接 `asyncio.wait_for(coro, timeout=秒)`，超时抛 `asyncio.TimeoutError`。
  - 等待期间对象被删除/卸载（`delTrigger`、`delObject`、`#tri ... del` 等），等待中的协程会以异常结束，不会静默挂死：
    - 匹配对象（Trigger / Alias / Command）→ `TriggerCancelled`；
    - 条件订阅 → `WatcherCancelled`；
    - 共同基类均为 `ObjectCancelled`（可从 `pymud` 顶层导入）。
  - 若在 `try/finally` 中清理临时对象，注意区分“被外部删除”的 `TriggerCancelled` 与超时的 `asyncio.TimeoutError`。

## 6. 阻塞、重入与清理

- **不要在同步回调里做耗时操作**：WD 会话不仅不响应命令，还会阻塞状态面板与概览的周期刷新。耗时的网络请求请用异步客户端（见 [概览、广播、补全与日志](overview-and-broadcast.md)），必要时用 `await asyncio.sleep(0)` 让出事件循环。
- **避免同一逻辑重入**：触发器/命令回调可能在上一条逻辑尚未结束时再次被调用。用一次性标志位、`asyncio.Lock`、`oneShot=True`，或把 `enabled=False` 后再恢复来防重入。
- **卸载清理**：
  - `IConfig.__unload__` 中必须调用 `super().__unload__()` 清理装饰器对象；手动创建的对象请在 `finally` 或 `__unload__` 里 `delObjects`。
  - 停止定时器用 `timer.enabled = False` 或 `delObject(timer)`；删除匹配对象会结束其挂起等待（`GMCPTrigger` 例外，见 [匹配对象](match-objects.md)）并取消对象任务。
  - 断线触发 `session.clean()`：取消会话任务、复位对象，但模块与变量保留；重连后如需恢复逻辑，请在 `event_connected` 中重新设置状态或启用对象组。

## 7. 常见坑速查

| 坑 | 后果 | 正确做法 |
|---|---|---|
| 在同步回调里 `time.sleep(2)` | 整个后端卡 2 秒，所有会话/刷新停滞 | 用 `async def` + `await asyncio.sleep(2)` |
| 裸 `asyncio.create_task(...)` | 断线/复位/卸载后任务仍在跑并操作已清理对象 | 用 `session.create_task` / 对象 `create_task` |
| `await tri.triggered()` 后才发命令 | 极快响应可能先到而漏掉 | 用 `waitfor` / `wait_triggers` 或先启动等待任务 |
| 同步 `exec_command` 连续发多条 | 命令并发执行、输出交错 | 需要顺序时用 `exec_command_async` 或显式等待响应 |
| 等待没有超时保护 | 服务器不回话时协程永久挂起 | `wait_triggers(timeout=...)` 或 `asyncio.wait_for` |
| 忘了删除临时对象 | 触发器/等待累积、重复命中 | `oneShot=True` 或 `finally: delObject` |
| 同步回调里直接改同一批对象导致重入 | 逻辑叠加、重复发命令 | 标志位 / `asyncio.Lock` / 先禁用再恢复 |

## 8. 待补充（需实测 / 截图）
- 断线重连（`clean()`）时挂起等待的异常输出样式与日志实拍。
- `Watcher.wait()` 快照事件在 `#watcher` 调试行的展示效果。
- 高并发回调下 `client.interval` 与等待超时的时序实测。
