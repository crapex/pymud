# 命令对象（Command）

> 把「输入一条命令 → 等待服务器响应 → 判定结果 → 决定下一步」封装成一个可复用的对象。
> 适用版本：api_version 0.44.0 · 自 0.27 起

## 1. 本页覆盖
- Command 解决什么问题，与 Alias / Trigger 的分工
- 继承 Command 的两条硬性要求
- 生命周期：`__init__` / `execute` / `reset` / `__unload__`
- 标准骨架：匹配 → 发送 → 等待 → 判定
- 三种调用方式与返回值
- 结果常量与返回值约定
- `SimpleCommand`：什么时候该用、什么时候别用
- 完整可复制示例：移动命令 `CmdMove`
- 七个常见坑（含实测确认的行为差异）

## 2. Command 是什么

别名（Alias）和触发器（Trigger）的回调都是"打完就结束"的：匹配上、执行完回调，函数就返回了。

但很多场景需要**一条命令能保证处理完再返回**——比如"往北走一步，走完要知道成没成功，失败还要重试"。这时你需要的不是一行回调代码，而是一个可以 `await` 的对象。

`Command` 就是为这件事设计的：它是一个**协程对象**，`execute()` 内部可以等待服务器响应、可以重试、可以返回判定结果。

| | Alias（别名） | Trigger（触发器） | Command（命令对象） |
|---|---|---|---|
| 匹配对象 | 用户输入的命令文本 | 服务器下发的文本 | 用户输入的命令文本 |
| 匹配后做什么 | 执行一段命令代码 | 执行一个回调函数 | 执行一个**协程** `execute()` |
| 能等待服务器响应 | 不能 | 不能 | **能**（在 `execute()` 内部等待） |
| 调用方能拿到结果 | 不能 | 不能 | **能**（`execute()` 的返回值） |
| 能否从命令行创建 | 能（`#ali`） | 能（`#tri`） | **不能**，只能由脚本创建 |

```{note}
一句话记忆：**Alias 是"把输入换成另一串输入"，Trigger 是"看到某行就做点什么"，Command 是"把一次完整的命令交互（发出去 + 等回来 + 判定）做成一个对象"。**
```

## 3. 两条硬性要求

1. **必须继承**。`Command` 只是框架，不能直接 `Command(session, patterns=...)` 就用。
2. **必须覆盖 `execute`**。`execute` 是 `async` 方法，签名固定为：

```python
async def execute(self, cmd, *args, **kwargs):
    ...
```

基类的 `execute` 只调用一次 `self.reset()` 然后返回 `None`——继承但没覆盖，等于命令什么都不做。

```python
from pymud import Command

class CmdLook(Command):
    def __init__(self, session, *args, **kwargs):
        kwargs.setdefault("id", "cmd_look")
        super().__init__(session, patterns=r"^l$", *args, **kwargs)

    async def execute(self, cmd, *args, **kwargs):
        self.session.writeline("look")
        return self.SUCCESS
```

## 4. 构造与参数

`Command` 继承自匹配对象基类，构造参数与 Alias / Trigger 完全一致（`patterns`、`id`、`group`、`enabled`、`priority`、`timeout`、`isRegExp`、`ignoreCase`、`keepEval`），详见 [匹配对象](match-objects.md)。

几个要点：

- `patterns` 匹配的是**用户输入的命令文本**，不是服务器输出。
- `sync` 被固定为 `False`（命令永远走异步执行）。
- `id` 自动生成时以 `cmd` 开头（`cmd_1`、`cmd_2` …），建议自己指定可读的名字。
- `timeout` 是通用超时字段，默认 `10` 秒；`SimpleCommand` 直接用它作为每轮等待的上限，自定义 `Command` 则要自己在等待时用它（如 `asyncio.wait(..., timeout=self.timeout)`）。

### 4.1 让模块加载时自动创建

如果你的命令对象希望**随模块自动加载**，让它**同时继承 `IConfig`**：

```python
from pymud import Command, IConfig, Session

class CmdLook(Command, IConfig):
    def __init__(self, session: Session, *args, **kwargs):
        kwargs.setdefault("id", "cmd_look")
        super().__init__(session, patterns=r"^l$", *args, **kwargs)
```

此时构造函数里**只有 `session` 是必填项**，其余参数走 `*args, **kwargs`。

- 继承 `IConfig` 后，模块文件被加载时框架会自动创建这个类的实例（详见 [模块与 IConfig](module-and-config.md)）。
- `IConfig` 的 `__unload__()` 会自动清理装饰器创建的对象（`self.objs`）并把命令自身从会话移除——所以你的 `__unload__()` 里要**调用 `super().__unload__()`**。

## 5. 生命周期

| 阶段 | 何时发生 | 你该做什么 |
|---|---|---|
| `__init__` | 对象创建时 | 创建命令需要的触发器等子对象 |
| `async execute(cmd, ...)` | 命令被匹配到时，框架自动调用 | 真正的业务逻辑；`cmd` 是**实际输入的文本** |
| `reset()` | 你自己调用（框架在基类 `execute` 里也调用一次） | 取消本对象尚未完成的任务、清空事件；**每次 `execute` 开头都应调用** |
| `__unload__()` / `unload()` | 对象从会话中移除时 | 清理你手动创建的子对象 |

清理方法有两个名字：`__unload__()`（前后各两个下划线）和 `unload()`（没有下划线）。**子类覆盖其中任意一个即可**，框架在删除对象时两个都会调用，并保证父类的同名方法也被链式调用。

```python
def __unload__(self):
    self.session.delObjects(self._tris)   # 清理手动创建的对象
    super().__unload__()                  # 交给父类（IConfig）继续清理
```

### 5.1 任务管理

`Command` 继承的对象级任务接口（同时登记到会话任务集）：

| 方法 | 说明 |
|---|---|
| `self.create_task(coro, *args, name=None)` | 创建并管理任务；命令被卸载或 `reset()` 时自动取消 |
| `self.remove_task(task, msg=None)` | 取消任务并从管理清单中移除 |

命令里等待响应时创建的任务，**用完要 `remove_task`**，否则会一直挂在会话任务集里。

### 5.2 谁负责清理

| 对象的来源 | 谁来清理 |
|---|---|
| 装饰器创建（`@trigger` 等） | 框架自动清理，交给 `super().__unload__()` 即可 |
| 手动 `Trigger(...)` / `Timer(...)` 创建 | **自己**保存引用，在 `__unload__()` 里 `self.session.delObjects(...)` |

手动创建的对象**不会**被框架托管。把它们塞进 `self.objs` 是不管用的——`self.objs` 只装装饰器创建的对象（详见 [模块与 IConfig](module-and-config.md)）。

## 6. 标准骨架

绝大多数命令都是同一个四步套路：

```text
匹配（patterns） → 发送（writeline） → 等待（等触发器） → 判定（返回结果常量）
```

一个可以直接抄的最小实现：

```python
import asyncio
from pymud import Command, Trigger

class CmdLook(Command):
    def __init__(self, session, *args, **kwargs):
        kwargs.setdefault("id", "cmd_look")
        super().__init__(session, patterns=r"^l$", *args, **kwargs)
        # keepEval=True 很重要：见 §11.1
        self._tris = [
            Trigger(session, r"^你正站在", group="cmd.look",
                    enabled=True, keepEval=True),
        ]

    def __unload__(self):
        self.session.delObjects(self._tris)
        super().__unload__()

    async def execute(self, cmd, *args, **kwargs):
        self.reset()

        # ① 先把等待任务建好（避免响应早于等待注册）
        tasks = [self.create_task(tri.triggered()) for tri in self._tris]

        # ② 发送命令并等待第一个触发器
        done, pending = await self.session.waitfor(
            cmd,
            asyncio.wait(tasks, timeout=self.timeout, return_when="FIRST_COMPLETED"),
        )

        # ③ 收尾：取消没命中的等待任务
        for t in pending:
            self.remove_task(t)

        # ④ 判定
        if not done:
            return self.TIMEOUT
        state = list(done)[0].result()
        self.session.info(state.line)
        return self.SUCCESS
```

### 6.1 关于 `session.waitfor(cmd, ...)`

- 内部顺序是：先 `await asyncio.sleep(0.05)`，再 `writeline(cmd)`，最后等待传入的可等待对象。
- `writeline` **不做**别名 / 命令解析，所以命令内部发出的行**不会再次匹配到自己**，天然避免递归。
- 但如果你在 `execute` 里改用 `session.exec_command(cmd)`，那一行会被重新送进匹配流程，**可能再次命中本命令而无限递归**。命令内部要发同样的文本，请用 `writeline` 或 `waitfor`。
- 也可以完全手写：`self.session.writeline(cmd)` 然后 `await asyncio.wait(...)`，效果等价。

## 7. 三种调用方式

| 方式 | 写法 | 是否等待执行完 | 返回值 |
|---|---|---|---|
| 同步（像玩家输入） | `session.exec_command("n")` / `session.exec("n")` | **否**（在后台任务里跑） | 无 |
| 异步（走完整匹配流程） | `await session.exec_async("n")` / `await session.exec_command_async("n")` | 是 | `execute()` 的返回值；**没匹配到任何命令对象时返回 `None`** |
| 直接调用 `execute` | `await session.cmds.cmd_move.execute("n")` | 是 | `execute()` 的返回值 |

`session.cmds` 是命令对象的点访问器，也可以用下标：`session.cmds["cmd_move"]`。

异步方式一次可以发多条（用 `client.seperator`，默认 `;` 分隔），此时**返回的是最后一条命令的返回值**。

```python
# 方式一：像玩家一样输入，立即返回
session.exec_command("n")

# 方式二：走匹配流程，等它执行完，拿返回值
result = await session.exec_async("n")
if result == session.cmds.cmd_move.SUCCESS:
    ...

# 方式三：直接调用命令对象（推荐：明确、无歧义、无匹配开销）
result = await session.cmds.cmd_move.execute("n")
```

选哪种：

- 在别的脚本里**调用一条已定义好的命令**并等它做完 → **方式三**。
- 想让这条输入**像玩家敲的一样**走一遍别名 / 命令匹配 → **方式二**。
- 只是"丢出去不管" → **方式一**。

```{warning}
方式一走的是**同步**路径，它遍历命令对象时**当前不按 `enabled` 过滤、也不按 `priority` 排序**（一个已禁用的命令仍可能被执行）；方式二（异步）会正确过滤并排序；方式三直接调用 `execute`，根本不走匹配。需要严格按启停和优先级调度时，请用方式二或方式三（详见 §11.2）。
```

## 8. 结果常量

命令执行完通常返回一个"状态码"，框架统一用这几个常量：

| 常量 | 值 | 含义 |
|---|---:|---|
| `SUCCESS` | `1` | 成功 |
| `FAILURE` | `0` | 失败 |
| `TIMEOUT` | `2` | 超时（等不到响应） |
| `ABORT` | `3` | 中止 |
| `NOTSET` | `-1` | 未设置 / 未匹配 |

常量可以直接从命令对象上取（`self.SUCCESS`），也可以从任意匹配对象上取（`Trigger.SUCCESS`）。

```python
result = await self.session.cmds.cmd_move.execute("n")
if result == self.SUCCESS:
    self.session.info("走过去了")
elif result == self.FAILURE:
    self.session.warning("这条路走不通")
elif result == self.TIMEOUT:
    self.session.warning("没等到回应")
```

`execute()` 的返回值**不限于**这几个常量——返回什么都行，`State`、字典、字符串都可以。只要调用方知道怎么解读就行。

## 9. SimpleCommand

当你的命令只需要"匹配一组成功响应 / 失败响应 / 重试响应"时，用现成的 `SimpleCommand` 就行，不用自己写 `execute`。

```python
from pymud import SimpleCommand, Trigger
```

| 参数 | 必填 | 说明 |
|---|---|---|
| `session` | 是 | 所属会话 |
| `patterns` | 是 | 匹配用户输入的正则 |
| `succ_tri` | **是** | 成功响应触发器：单个 `Trigger` 或一组触发器 |
| `fail_tri=` | 否 | 失败响应触发器 |
| `retry_tri=` | 否 | 可重试的失败响应触发器 |

其它关键字参数（`timeout`、`id`、`group`、`enabled` …）与其它对象一致。

### 9.1 它做了什么

`SimpleCommand` 的默认 `execute` 流程是固定的：

1. 复位所有触发器；
2. 等 0.1 秒；
3. `writeline(cmd)` 把命令发出去；
4. 等到**第一个**触发器命中或 `timeout` 到期；
5. 按命中的是哪个触发器分类：
   - 命中 `succ_tri` → `SUCCESS`
   - 命中 `fail_tri` → `FAILURE`
   - 命中 `retry_tri` → 等约 2 秒后重发，**最多重试 `SimpleCommand.MAX_RETRY`（20）次**；超过上限按 `FAILURE` 处理
   - 都没命中 → `TIMEOUT`

### 9.2 回调参数（注意是关键字参数）

| 回调 | 调用形态 |
|---|---|
| `onSuccess` | `onSuccess(name=id, cmd=cmd, line="", wildcards=[])` |
| `onFailure` | `onFailure(name=id, cmd=cmd, line="", wildcards=[])` |
| `onTimeout` | `onTimeout(name=id, cmd=cmd, timeout=timeout)` |

这与 `Trigger` / `Alias` 的位置参数 `(id, line, wildcards)` **不一样**，写回调时别搞混。

三个回调都可以写成 `async` 函数——框架会把它作为后台任务执行，不会阻塞命令返回。

### 9.3 什么时候用，什么时候别用

- **适合**：一条命令只有"成功 / 失败"两种明确响应，不需要在响应里做复杂判断。
- **不适合**：需要根据响应内容分支、需要多次交互、需要在中途插入别的动作——这些都应该自己继承 `Command` 写 `execute`。

`SimpleCommand` 名字里的"Simple"指的是**代码量少**，不是**功能简单**。

```{warning}
`SimpleCommand` 的触发器必须 `enabled=True`——禁用的触发器不参与匹配，命令只能等到超时；再设 `keepEval=True`——避免这行响应被排在它前面的触发器截走（见 §11.1）。
```

## 10. 完整示例：移动命令 CmdMove

下面这个例子实现了"往某个方向走一步，走不通就重试，最多试 5 次"。它把 §6 的骨架补全成了可以直接抄改的样子。

```python
import asyncio
from pymud import Command, IConfig, Session, Trigger

# 房间标题：移动成功后会收到这一行
REGX_ROOMNAME = r"^[>]*(?:\s)?(\S.+)\s-\s*(?:杀戮场)?(?:\[(\S+)\]\s*)*$"

# 会走的方向
DIRECTIONS = (
    "n", "s", "e", "w", "ne", "nw", "se", "sw",
    "u", "d", "nu", "su", "wu", "eu", "nd", "sd", "wd", "ed",
)

# 这个方向没有出路
MOVE_FAIL = (
    r"^[> ]*哎哟，你一头撞在墙上，才发现这个方向没有出路。$",
    r"^[> ]*这个方向没有出路。$",
)

# 有路但这次没走成（可以再试）
MOVE_RETRY = (
    r"^[> ]*你正忙着呢。$",
    r"^[> ]*你的动作还没有完成，不能移动。$",
)

MAX_RETRY_TIMES = 5


class CmdMove(Command, IConfig):
    def __init__(self, session: Session, *args, **kwargs):
        kwargs.setdefault("id", "cmd_move")
        pattern = r"^({0})$".format("|".join(DIRECTIONS))
        super().__init__(session, patterns=pattern, *args, **kwargs)

        # 所有触发器共用参数
        tri_kwargs = {
            "enabled": True,
            "keepEval": True,     # 必须：否则会抢掉别的触发器的行
            "priority": 90,
            "timeout": 5,
        }

        # 手动创建的对象要自己保存，卸载时自己清理
        self._tris = [
            Trigger(self.session, REGX_ROOMNAME, group="move.success", **tri_kwargs)
        ]
        self._tris += [
            Trigger(self.session, p, group="move.fail", **tri_kwargs) for p in MOVE_FAIL
        ]
        self._tris += [
            Trigger(self.session, p, group="move.retry", **tri_kwargs) for p in MOVE_RETRY
        ]

    def __unload__(self):
        self.session.delObjects(self._tris)
        super().__unload__()

    async def execute(self, cmd, *args, **kwargs):
        self.reset()

        retry_times = 0
        result = self.NOTSET

        while retry_times < MAX_RETRY_TIMES:
            # ① 先建好所有等待任务
            tasks = [self.create_task(tri.triggered()) for tri in self._tris]

            # ② 发送命令，等第一个触发的响应
            done, pending = await self.session.waitfor(
                cmd,
                asyncio.wait(tasks, timeout=self.timeout, return_when="FIRST_COMPLETED"),
            )

            # ③ 没命中的等待任务取消掉
            for t in pending:
                self.remove_task(t)

            if not done:
                # 什么都没等到 → 超时
                self.warning(f"执行 {cmd} 超时 {self.timeout} 秒")
                result = self.TIMEOUT
                break

            # ④ 判断是哪个触发器命中了
            _, tri_id, line, wildcards = list(done)[0].result()
            tri = self.session.tris[tri_id]

            if tri.group == "move.success":
                result = self.SUCCESS
                break

            elif tri.group == "move.fail":
                self.error(f"执行 {cmd}，移动失败：{line}")
                result = self.FAILURE
                break

            elif tri.group == "move.retry":
                retry_times += 1
                await asyncio.sleep(2)

        return result
```

用起来：

```python
# 像玩家一样输入方向
session.exec_command("n")

# 或在脚本里调用并等结果
result = await session.cmds.cmd_move.execute("n")
```

## 11. 常见坑

### 11.1 触发器会"抢行"：必须设 `keepEval=True`

**这是最容易踩、也最难查的一个坑。**

同一行服务器数据，只会喂给**第一个**匹配上的触发器；一旦某个触发器的 `keepEval` 是 `False`（默认值），**这一行就不会再传给后面的触发器**。

触发器的检查顺序是 `priority` 升序，同优先级按注册先后。

实测举例：

```python
first  = Trigger(session, r"^大厅", id="first")    # 默认 keepEval=False
second = Trigger(session, r"^大厅", id="second")

# 服务器来一行"大厅" → 只有 first 被触发，second 永远等不到
```

因此：

- 命令用的触发器**一律设 `keepEval=True`**；
- 更要紧的是：排在它**前面**的触发器一旦匹配到同一行、且 `keepEval=False`，这一行就被截走了，命令只能等到超时。所以请确认没有这样的"抢行"触发器；
- 反过来，如果你希望同一行的**所有**匹配触发器都收到，也给它们都设 `keepEval=True`；
- `keepEval=True` 只影响"这一行还要不要继续往下派发"，不影响触发器本身能否命中。

### 11.2 同步路径不看 `enabled`，也不按优先级排序

`session.exec_command()` / `session.exec()` 的同步路径在遍历命令对象时，**当前不按 `enabled` 过滤，也不按 `priority` 排序**（异步路径 `exec_async` / `exec_command_async` 是正确的）。

也就是说：一个 `enabled=False` 的命令，在同步路径下**仍可能被执行**。

对策：

- 需要严格按启停 / 优先级调度时，用 `await session.exec_async(...)` 或 `await session.exec_command_async(...)`；
- 或者直接用 `await session.cmds.<id>.execute(...)`（方式三），完全绕开匹配。

### 11.3 忘记 `reset()`

命令对象会复用。上一轮没等完的等待任务还挂在对象上，下一轮就会串。`execute()` 开头**第一件事**就是 `self.reset()`。

### 11.4 等待任务泄漏

`asyncio.wait` 返回后，`pending` 里的任务仍在等待服务器响应（`triggered()` 本身**没有超时**）。不取消它们，它们会一直挂着，直到触发器被删除或会话关闭。收尾时逐个 `self.remove_task(t)`。

### 11.5 触发器被禁用 → 永远等不到

`enabled=False` 的触发器**不参与匹配**，`onServerData` 会直接跳过它。命令里的触发器如果没启用，`execute` 只会等到超时。

### 11.6 卸载后自建对象残留

手动创建的触发器不会随命令一起消失。忘了在 `__unload__()` 里 `delObjects`，它们会继续留在会话里匹配文本。可以用 `#cmd <id> del` 查看和清理（见 [对象管理命令](../commands/objects.md)）。

删除触发器时如果有协程正在等它，那个协程会收到 `TriggerCancelled` 异常（见 [匹配对象](match-objects.md)）；如果协程刚好已被取消但还没收尾，日志里可能出现一条 `Future exception was never retrieved` 提示——**不影响功能**，可以忽略。

### 11.7 命令内部用 `exec_command` 递归调用自己

在 `execute()` 里用 `session.exec_command(cmd)` 发同样的文本，这一行会重新进入匹配流程，可能再次命中本命令 → 无限递归。命令内部请用 `writeline` / `waitfor`。

## 12. 相关链接

- [匹配对象](match-objects.md)：六类对象的构造参数与回调签名
- [执行 API](execution-api.md)：`writeline` / `exec*` / `waitfor` / `wait_triggers` 的选择
- [异步与任务](async-and-tasks.md)：事件循环、任务管理与超时取消
- [模块与 IConfig](module-and-config.md)：让命令随模块自动创建与卸载
- [实战示例清单](examples.md)：更多场景的可复制改造要点
- [对象与装饰器速查](../reference/objects-api.md)：`Command` / `SimpleCommand` 参数对照表
- [对象管理命令](../commands/objects.md)：`#cmd` 查看 / 启停 / 删除命令对象
