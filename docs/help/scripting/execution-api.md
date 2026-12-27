# 执行 API

> 发送命令、经过别名/命令解析执行、等待响应与任务调度：选对入口，避免乱序与空等。
> 适用版本：api_version 0.44.0 · 自 0.27 起

## 1. 本页覆盖
- 发送与执行 API 决策表
- `writeline` / `exec` / `exec_command` 的区别
- 异步执行 `exec_async` / `exec_command_async`
- 延时补发 `exec_command_after`
- 等待响应：`waitfor` / `wait_triggers` / `asyncio.wait_for`
- 任务管理：`session.create_task` / `remove_task` / `clean_finished_tasks`
- `Command.execute` 组合调用与乱序反例

## 2. 决策表

| 需求 | 入口 | 是否解析 `#` / Alias / Command | 是否等待 |
|---|---|---|---|
| 直接发一行/多行给服务器 | `session.writeline(line)` | 否 | 否（立即写） |
| 像用户在输入框输入一样执行 | `session.exec_command(line)` / `session.exec(cmd, name=None)` | 是 | 否（命令对象在后台任务执行） |
| 逐条执行并等待每条命令完成 | `await session.exec_command_async(line)` / `await session.exec_async(cmd, name=None)` | 是 | 是，每条之间按 `client.interval` 间隔 |
| 延时执行一条输入 | `session.exec_command_after(seconds, line)` | 是（到点后按 `exec_command`） | 否（返回后创建任务） |
| 先准备好等待，再写入一行并返回结果 | `await session.waitfor(line, awaitable, wait_time=0.05)` | 写入走 `writeline`，不解析 | 是（等待 `awaitable`） |
| 写一行并等指定触发器 | `await session.wait_triggers(...)` | 写入走 `writeline` | 是（按 `timeout` / `return_when`） |
| 协议层原始字节写入 | `session.write(data)` | 不适用 | 否（**脚本不要直接用**） |

```{warning}
**不存在** `session.wait()` / `session.wait_for()` / `session.send()` / `session.log()` 方法。
- 等待请用 `session.waitfor(...)`、`session.wait_triggers(...)`、`asyncio.wait_for(...)` 或 `await` 对象；
- 发送请用 `writeline` / `exec_command` / `exec`；
- 输出请用 `session.info(...)` / `warning(...)` / `error(...)`；`session.log` 是一个 `Logger` 对象（日志器），不是方法。
```

## 3. 写入与执行

### 3.1 `writeline(line)`

- 直接向服务器写入一行，自动在行尾追加服务器换行符（按服务器配置编码）。
- 若行内包含分隔符（`client.seperator`，默认为 `;`），会拆成多行**依次直接写入**。
- **不经过** `#` 嵌入命令、Alias、Command 解析；不展开 `%var`/`@var`。适合在脚本已经确定最终 MUD 指令时使用。

### 3.2 `exec_command(line)` 与 `exec(cmd, name=None)`

- `exec_command(line)` 在当前会话执行，等价于在输入框输入：
  - 行内不含 `#` / `@` / `%` 时，按分隔符拆分后逐条走匹配流程：先匹配 Command，再匹配 Alias，都未匹配则 `writeline` 发往服务器；整个过程**不等待**各条完成，命令对象的 `execute()` 会在后台任务中执行。
  - 行内含 `#` / `@` / `%` 时按代码块解析并执行（`#` 命令、展开、分隔符等）。
- `exec(cmd, name=None)` 与 `exec_command` 功能相同，但可指定目标会话名；`name` 省略时等同当前会话；目标会话不存在会输出错误。
- 保留 `exec_command` 主要用于兼容旧脚本；新代码可用 `exec`（跨会话）或 `exec_command`（当前会话）。
- 实现注意：当前同步路径 `exec_text` 遍历 Command 时**未按 `enabled` 过滤、也未按 `priority` 排序**；需要严格按启停与优先级调度命令时，请使用 `await exec_command_async(...)` / `await exec_async(...)`（其按 `enabled` 过滤并按 `priority` 升序匹配）。

### 3.3 `exec_async` 与 `exec_command_async`

- `await session.exec_async(cmd, name=None)` / `await session.exec_command_async(line)` 是异步形式：
  - 逐条执行，每条 `await` 其执行结果后再发下一条；
  - 多命令之间的间隔由 `client.interval`（毫秒，默认 `10`）控制；
  - 匹配到 Command 时会等待其 `execute()` 完成并返回其结果；Alias 只是触发回调（异步回调仍是后台任务，不会阻塞返回）；普通文本则写入服务器。
- 需要“保证上一条命令处理完再发下一条”时用这套接口，而不是同步的 `exec_command`。

### 3.4 `exec_command_after(seconds, line)`

- 延时 `seconds` 秒后在当前会话调用 `exec_command(line)`；内部通过 `session.create_task` 调度，调用本身立即返回。
- 适合在触发器回调里延迟补发后续指令（例如 `#wa` 的脚本版）；任务会随会话清理而取消。

## 4. 等待响应

### 4.1 `await session.waitfor(line, awaitable, wait_time=0.05)`

- 行为顺序：先 `await asyncio.sleep(wait_time)`，再 `writeline(line)`，最后 `await` 传入的 `awaitable` 并返回其结果。
- `line` 走 `writeline`（不解析别名/命令、不做变量展开）；`awaitable` 可以是 `Trigger.triggered()` 协程、已创建的任务、`asyncio.wait(...)` 等。
- **务必先创建好等待对象再传入**：例如先 `task = session.create_task(tri.triggered())` 或直接传 `tri.triggered()`（等待本身会在写行前启动），更推荐把等待提前建好，避免响应先于等待注册。

### 4.2 `await session.wait_triggers(...)`

- 调用签名：`await session.wait_triggers(line, group=None, inc_subgroup=False, tri_list=None, tri_id_list=None, timeout=10, return_when="FIRST_COMPLETED", wait_time=0.05)`。
- 选择要等待的触发器（优先级：`group` > `tri_list` > `tri_id_list`；`group` 支持 `inc_subgroup` 包含子组；`tri_id_list` 忽略不存在的 id）。
- 为每个目标创建等待任务 → 等待 `wait_time` → `writeline(line)` → `asyncio.wait(..., timeout=timeout, return_when=return_when)`。
- 返回 `(命中数量, 命中的触发器 id 列表, State 列表)`；未完成任务会被取消并移出会话任务集；`timeout=None` 表示不限时。
- 超时且无命中时返回 `(0, [], [])`。
- 经验：`return_when` 常用 `"FIRST_COMPLETED"`（首个触发即返回）或 `"ALL_COMPLETED"`（等全部触发或超时）；**至少指定一个有效目标**，等待集合为空时 `asyncio.wait` 会直接报错。

### 4.3 `asyncio.wait_for(trigger.triggered(), timeout=...)`

- `trigger.triggered()` / `await trigger` **不接受 `timeout` 参数**；需要限时用 `asyncio.wait_for(..., timeout=秒)`。
- 超时会抛出 `asyncio.TimeoutError`（`asyncio.wait_for` 会取消内部等待）；请用 `try/except` 处理并在 `finally` 清理临时触发器。
- `session.waitfor(...)` 本身不设超时；可对整体加 `asyncio.wait_for(session.waitfor(...), timeout=...)`。

```python
import asyncio
from pymud import Trigger

async def move_to(session, cmd, pattern):
    tri = Trigger(session, pattern, group="tmp_move")
    try:
        state = await asyncio.wait_for(
            session.waitfor(cmd, tri.triggered(), wait_time=0.05),
            timeout=5,
        )
        return state.wildcards
    except asyncio.TimeoutError:
        session.warning("等待响应超时")
        return None
    finally:
        session.delObject(tri)     # 临时触发器用完即删
```

## 5. 任务管理

| 接口 | 说明 |
|---|---|
| `session.create_task(coro, *args, name=None)` | 创建并登记到会话任务集的任务；任务结束自动移出集合；传入可等待对象也可包装成任务 |
| `session.remove_task(task, msg=None)` | 取消任务并从会话任务集移除 |
| `session.clean_finished_tasks()` | 清理已完成任务（兼容保留；任务完成时已自动清理） |
| `BaseObject.create_task(...)` / `remove_task(...)` | 对象级任务包装，同时登记到会话任务集并记录在对象自身任务集合；对象 `reset()` 会取消其任务 |

- `session.clean()`（断线/复位时触发）会取消所有未完成的会话任务并复位匹配对象；`#reset` 还会清空对象与变量。
- 需要后台独立任务时优先用 `session.create_task`，不要裸用 `asyncio.create_task`，否则会话关闭/复位时无法统一取消。

## 6. `Command.execute` 内的组合调用

- 通过 `exec_command` / `exec` 输入匹配到命令时，框架调用 `Command` 实例的 `execute(cmd)`；在别的命令或作业逻辑中直接调用某条命令时，用：

```python
result = await self.session.cmds["cmd_look"].execute("l")
# 也支持点访问：await self.session.cmds.cmd_look.execute("l")
```

- 直接 `.execute(...)` 会跳过命令模式的匹配与 `exec_command` 的解析，直接运行该命令的 `execute`；其返回值就是该 `execute` 的返回值（例如 `State`、结果常量或自定义值）。
- 如果希望经过匹配流程（可能触发别名/其它命令）则用 `await session.exec_async("l")`。
- **命令对象的完整写法（继承 `Command`、等待响应、判定结果、卸载清理）见 [命令对象（Command）](command.md)。**

## 7. 反例：发命令不等待导致乱序

```python
# 错误：连续同步执行不会等待上一条响应，第二条可能先到或与第一条交错
session.exec_command("n")
session.exec_command("s")

# 错误：分隔符一次发送，同样不等待
session.exec_command("drop sword;get bread")

# 正确：需要顺序与响应确认时，逐条等待（或使用 wait_triggers 等响应）
await session.wait_triggers("n", group="move_resp", timeout=5)
await session.wait_triggers("s", group="move_resp", timeout=5)

# 或者：让 Command.execute 内部等待各自的响应
await session.exec_async("cmd_move n")    # exec_async 会等待 Command.execute 完成
```

- 常见误区：把 `exec_command` 当成会在后台“按顺序排队”执行——实际命令对象 `execute` 是在独立任务里跑，多条命令可能并发；普通文本则会立即连续写入服务器。
- 在命令之间需要停顿，可用命令行 `#wa <毫秒>`、`asyncio.sleep(秒)`，或 `exec_command_after(秒, 下一行)`；需要保证顺序时使用 `exec_async` / `exec_command_async` 或显式的响应等待。
- 把“发命令 → 等响应 → 判定结果”固化成一个可复用对象，见 [命令对象（Command）](command.md)。

## 8. 待补充（需实测 / 截图）
- `wait_triggers` 在 `return_when="ALL_COMPLETED"` 与超时组合下的返回值实测。
- `exec_command_async` 的多命令间隔在 `client.interval` 不同取值下的时序验证。
