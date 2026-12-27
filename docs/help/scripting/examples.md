# 实战示例清单

> 按常见场景列出可组合的脚本要点：每个场景只给关键 API 与注意事项，长逻辑请回对应专页查阅。
> 适用版本：api_version 0.44.0 · 自 0.27 起

## 1. 本页覆盖
- 七个常见脚本场景的入口 API 与注意点
- 场景之间的组合顺序与验收清单

## 2. 场景总览

| 场景 | 关键 API | 专页 |
|---|---|---|
| 连通性、登录初始化与状态显示 | `event_connected`、`@trigger`、`@alias`、`wait_triggers`、`setStatusLayout/setStatusData` | [模块与 IConfig](module-and-config.md)、[状态面板](status-panel.md) |
| GMCP 状态同步与状态栏刷新 | `@gmcp`、`setVariable`、`setStatusData`、`@watcher` | [匹配对象](match-objects.md)、[watcher](watcher.md) |
| 战斗触发器组与整组启停 | `group`、`enableGroup`、`keepEval`、`oneShot` | [匹配对象](match-objects.md) |
| 定时轮询与变量持久化 | `@timer`、`#save`、`#persist` | [变量、展开与持久化](variables.md) |
| 路径/地图类命令 | `Command`、`SimpleCommand`、`waitfor`、`cmds.<id>.execute` | [命令对象（Command）](command.md)、[工程组织](project-layout.md)、[执行 API](execution-api.md) |
| 异步等待与超时 | `wait_triggers`、`asyncio.wait_for`、`Trigger.triggered()`、`Watcher.wait()` | [异步与任务](async-and-tasks.md) |
| 概览、右侧面板与补全 | `setOverview`、`broadcast`、`setCompletionPredictor`、`getLogger` | [概览、广播、补全与日志](overview-and-broadcast.md) |

## 3. 连通性、登录初始化与状态显示

- 推荐组合：一个 `IConfig` 中声明别名/触发器，`__init__` 里注册连接回调与状态生成器。

```python
from pymud import IConfig, Session, alias, trigger

class MainConfig(IConfig):
    def __init__(self, session: Session, *args, **kwargs):
        super().__init__(session, *args, **kwargs)
        self.session.event_connected = self._on_connected

    def _on_connected(self, session):
        session.info("已连接，开始初始化")
        # 回调是同步的：等待逻辑用 create_task 建协程任务
        session.create_task(session.wait_triggers("look", group="login", timeout=10))

    @alias(r"^gp\s+(.+)$", id="ali_get", group="sys")
    def _get(self, id, line, wildcards):
        self.session.writeline(f"get {wildcards[0]} from corpse")

    @trigger(r"^你饥饿得快要晕倒了", id="tri_hungry", group="status")
    def _hungry(self, id, line, wildcards):
        self.session.warning("需要进食")
```

- 登录后等待服务器提示再初始化：`event_connected` 是**同步直接调用**的回调（签名 `(session)`），写成 `async def` 不会被自动调度；需要在其中等待时，请在普通方法里用 `session.create_task(self._login_init())` 把 `async def` 初始化流程建成任务。
- 连接回调签名是 `(session)`；`pymud.yaml` 的 `autologin` 在回调之前先发送登录行，无需重复发送。
- `event_disconnected` 同样可设置；断线时会话被 `clean()`（任务取消、对象复位，但**模块与变量保留**），重连后需要自行恢复运行时状态。
- 状态面板必须同时注册 layout 与 data 生成器；不要用已移除的 `status_maker` 单回调写法。

## 4. GMCP 状态同步与战斗/告警响应

- GMCP 数据 → 变量 → 条件响应：
  - `@gmcp("Char.Vitals")`（对象 `id` 固定等于包名；或直接构造 `GMCPTrigger(session, name="Char.Vitals", ...)`）的 `value` 是原始文本，`value_exp` 是尝试 `json.loads` 后的结果；
  - 回调签名 `(self, id, value, value_exp)`，把解析后的字段写入变量：`self.session.setVariable("hp", value_exp["hp"])`。
- 变量驱动响应：
  - 告警用 `@watcher(AllOf(Below("hp", 30), ...), id="wri_low", group="alert")`；变化型条件（`Changed` / `Increased` 等）可放入 `AnyOf`（任意多个）或作为 `AllOf` 的唯一变化型子条件（其余为状态型），含变化型的组合默认策略 `EDGE`；
  - 条件成立立即动作需要异步等待时，回调写成 `async def`（自动建任务）；同步回调内避免阻塞操作。
- 战斗触发器组：
  - 给战斗相关触发器统一 `group="combat"`（或分组如 `combat.heal`、`combat.attack`）；
  - 进入/退出战斗时整组启停：`session.enableGroup("combat", enabled=False)`；需要精确只控制某类对象时用 `types=(Trigger, Alias, ...)` 参数；返回各类型计数列表；
  - 子组按前缀匹配：`enableGroup("combat")` 默认含 `combat.heal` 等子组（`subgroup=True`）；
  - 同一行需要多对象响应时给前面对象设 `keepEval=True`；一次性响应设 `oneShot=True`，避免手动删除。

## 5. 定时轮询与变量持久化

- 定时器：
  - `@timer(30, id="ti_check", group="poll")` 回调签名 `(id)`；`timeout` 是周期秒数（不是毫秒）；`oneShot=True` 只触发一次；
  - 停止用 `timer.enabled = False` 或 `session.delObject(timer)`；`#unload` / 会话清理会复位；
  - 回调内发命令和等待响应请用 `async def` + `await session.waitfor(...)`，不要同步阻塞。
- 持久化：
  - `#save` 把当前会话变量写入 SQLite 会话库中的变量快照（`persistence.dir` 默认 `save/`，不再生成 `.mud` 文件）；
  - 以下变量不会被保存：`_` 开头的变量、`%line` / `%raw` / `%copy` 内置变量；不可 pickle 的对象也会被跳过；
  - 运行中可用 `#persist on|off|status` 切换会话的变量持久化；
  - 自动保存（`client.var_autosave`，默认开）在断线时触发，会话销毁/应用关停时也会写快照；自动加载（`client.var_autoload`，默认开）在会话创建时恢复变量；
  - 重启后**只恢复变量**，不会自动重建会话或重连服务器；网络相关状态请用 `event_connected` 重建。

## 6. 路径/地图类命令与作业编排

- 单条命令建议结构：
  - `class CmdGo(Command, IConfig)`，`id="cmd_go"`、`group="cmd.go"`、`priority` 按冲突情况调整；
  - 覆盖 `async def execute(self, cmd, *args, **kwargs)`：先做参数解析（`cmd` 是完整输入行），再 `writeline` / `waitfor` 等待服务器响应，返回匹配的 `State` 或自定义结果；
  - 命令内创建的临时触发器保存到自有容器，在 `__unload__` 中 `delObjects`；`IConfig` 混入需调用 `super().__init__` / `super().__unload__()`。
- 简单行命令可用 `SimpleCommand(session, patterns, succ_tri, *args, fail_tri=..., retry_tri=..., **kwargs)`：每次执行会创建各触发器等待任务、写命令行并等待，最多重试 `MAX_RETRY = 20` 次；`timeout` 控制单次等待时限。
- 长流程（寻路、采集、任务循环）放进作业层：
  - 用 `await session.cmds.cmd_go.execute(...)` 复用了已实现命令，而不是复制粘贴匹配逻辑；
  - 步骤间等待响应使用 `await session.waitfor(cmd, tri.triggered())` 或 `await session.wait_triggers(...)`；
  - 变量驱动地图查询：用 `session.getVariable("a[k]")` 形式读取嵌套键（方括号内直接写键，不剥引号；详见 [变量、展开与持久化](variables.md)）；
  - 作业终止/重载时在 `__unload__` 停止定时器、取消任务、删除临时触发器。

## 7. 异步等待与超时组合

- “发命令并等匹配”的三种层次：
  1. 最简单：`state = await session.waitfor("look", tri.triggered())`（先 sleep `wait_time` 再写入行）；
  2. 多个触发器竞争：`await session.wait_triggers("look", tri_list=[tri1, tri2], timeout=5, return_when="FIRST_COMPLETED")`，返回 `(count, done_ids, states)`，未完成任务自动取消；
  3. 需要条件响应：`event = await session.watch(Below("hp", 30), oneShot=True)`，条件已成立时立即返回快照事件（`trigger.change == "snapshot"`）。
- 统一加超时：
  - `await asyncio.wait_for(session.waitfor(...), timeout=5)`；
  - 注意区分 `asyncio.TimeoutError` 与对象被删除产生的 `TriggerCancelled` / `WatcherCancelled`（共同基类 `ObjectCancelled`）；
  - 等待前保证对象仍在会话中，`finally` 中删除临时对象并处理取消异常。
- 多个异步动作并行：用 `session.create_task(...)` 登记任务，等全部完成用 `asyncio.gather`，或按最快完成用 `asyncio.wait(..., return_when=asyncio.FIRST_COMPLETED)` 并取消剩余任务。

## 8. 组合与验证清单

- 组合顺序建议：公共变量/工具 → 主配置（连接事件、面板、概览、补全）→ 命令层 → 作业层 → 根入口统一加载（依赖方向单向，避免循环导入）。
- 每个场景自测时依次验证：
  - 功能路径：正常响应/超时/无响应三种输入；
  - 生命周期：`#load` 后无重复对象，`#reload` 后旧对象已清理，`#unload` 后无残留触发器与定时器；
  - 断线重连：变量保留、模块保留、连接事件重新触发初始化；
  - 事件循环健康：所有得到等待/回调的地方都不会阻塞事件循环；
  - 展示效果：状态布局固定、仅 data 变化；概览字段为普通列且不写 `summary` 假设；右侧面板消息不进终端。

## 9. 待补充（需实测 / 截图）
- 七个场景各自的最小可运行工程与录屏/截图。
- 不同服务器提示文本下的触发器模式实测样例（当前仅有骨架与要点）。
