# 工程组织

> 把脚本放进启动目录的标准分层：根入口加载器、`script/` 包、命令层与作业层、依赖与清理清单。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖
- 启动目录的推荐结构与各目录职责
- 根入口脚本 `Configuration` 自动发现并加载 `script/`
- `script/` 内部的分层、命名与导入
- 命令层（`Command` / `SimpleCommand`）与作业层约定
- 依赖管理、HTTP 请求与清理检查清单

## 2. 启动目录结构

启动目录（`pymud -s DIR`，缺省为当前目录）会加入 `sys.path` 并作为工作目录，配置、脚本、插件、存档都以它为基准。

```text
my-mud/                  # 启动目录
├── pyproject.toml       # 项目依赖（uv 管理）
├── pymud.yaml           # 用户配置（可选）
├── my.py                # 根入口脚本（可选，加载 script/ 下全部模块）
├── script/              # 你的脚本包
│   ├── __init__.py
│   ├── common.py        # 公共变量、工具函数、基础辅助
│   ├── main.py          # 主配置：面板、概览、补全、连接事件
│   ├── commands/        # 命令层：cmd_*.py
│   └── jobs/            # 作业层：job.py（基类）+ job_*.py
├── plugins/             # 插件目录（可选，见 [插件](plugins.md)）
├── save/                # 会话 SQLite 库目录（persistence.dir，含 traces / variables / logger_logs）
│   └── <会话名>.db      # 每会话独立库（扁平布局；旧 <会话名>/session.db 自动迁移）
└── app.db               # 应用数据库（自动创建）
```

- 脚本也可以用单文件模块（如 `myscript.py`），用 `#load myscript` 加载；多文件时推荐 `script/` 包 + 根入口的方式。
- `pymud.yaml` 中可用 `default_script`（组级）与 `chars.<角色>` 第三项配置自动加载的模块名（见 [模块与 IConfig](module-and-config.md)）。

## 3. 根入口加载器

把下面的 `my.py` 放在启动目录（与 `script/` 同级），会话中执行 `#load my` 或把 `my` 配成自动加载脚本：

```python
# my.py：放在启动目录，与 script/ 同级
from pathlib import Path
from pymud import Session, IConfig

MODS: list[str] = []  # 有依赖顺序要求的模块名写在这里（如 "script.common"）

class MyEntry(IConfig):
    def __init__(self, session: Session, *args, **kwargs):
        self.session = session
        base = Path(__file__).resolve().parent
        found = sorted(".".join(p.relative_to(base).with_suffix("").parts)
                       for p in (base / "script").rglob("*.py")
                       if not p.name.startswith("__"))
        self.mods = list(MODS) + [m for m in found if m not in MODS]
        self.session.load_module(self.mods)
        if kwargs.get("reload", False):
            self.session.reload_module(self.mods)

    def __unload__(self):
        for mod in reversed(self.mods):   # 按加载的相反顺序卸载
            self.session.unload_module(mod)
```

- 继承自 `IConfig` 的类会被模块加载器自动实例化，并收到 `(session, reload=...)`；卸载时若存在 `__unload__` 会被调用。
- 若把根加载器写成 `IConfig` 子类，则必须在 `__init__` 中调用 `super().__init__(session, *args, **kwargs)`、在 `__unload__` 中调用 `super().__unload__()`，否则装饰器对象不会创建/清理。
- 加载顺序：先 `MODS` 列表，再按目录字典序扫描 `script/`；模块间有依赖时把被依赖者放进 `MODS`。
- `#reload my` 会先调用 `Configuration.__unload__()` 卸载全部子模块，再重新执行入口模块；`reload=True` 时对子模块调用 `reload_module` 以重新导入代码。
- 动态增删 `script/` 文件后，执行 `#reload my` 即可重新发现并加载。

## 4. `script/` 分层与导入规则

- 导入名就是相对启动目录的路径，把 `/` 换成 `.`、去掉 `.py`：
  - `script/common.py` → `script.common`
  - `script/commands/cmd_look.py` → `script.commands.cmd_look`
  - `script/jobs/job_forest.py` → `script.jobs.job_forest`
- 模块内需要引用其它脚本模块时，使用包内相对导入（如 `from ..common import ...`）或绝对导入名；启动目录已在 `sys.path` 中。
- 每个 `.py` 中继承 `IConfig` 的类（或名为 `Configuration` 的类）都会被自动实例化；**一个模块内可以有多个，但都会各自创建对象**。建议每个模块只放一个配置类，避免重复注册同名对象。
- 不要只靠 `import xxx` 更新脚本代码：`#reload` 只处理由 `#load`/自动加载纳入管理的模块；跨模块共享的常量/工具请放在被同一加载链路管理的模块中，或修改代码后重启会话。
- 分层职责建议：

| 层 | 位置 | 职责 |
|---|---|---|
| 公共层 | `script/common.py` | 常量、工具函数、通用匹配辅助、全局变量初始化 |
| 主配置层 | `script/main.py` | 状态面板、概览、补全、连接事件、模块级开关 |
| 命令层 | `script/commands/cmd_*.py` | 一条或一组用户命令的匹配与执行 |
| 作业层 | `script/jobs/job.py` + `job_*.py` | 跨命令、跨响应的长流程编排 |

## 5. 命令层与作业层约定

### 5.1 命令层

- 常用继承组合：

```python
from pymud import Command, IConfig, Trigger

class CmdLook(Command, IConfig):
    def __init__(self, session, *args, **kwargs):
        kwargs.setdefault("id", "cmd_look")
        kwargs.setdefault("group", "cmd.look")
        super().__init__(session, "^(look|l)$", *args, **kwargs)
        # 手动创建的触发器自行保存与清理；模式可按实际提示收紧
        self._tris = [Trigger(session, r"^.+$", id="tri_look_resp", group="cmd.look")]

    async def execute(self, cmd, *args, **kwargs):
        self.reset()
        # 先建好等待任务，再发命令，避免响应早于等待注册
        task = self.create_task(self._tris[0].triggered())
        return await self.session.waitfor("look", task)

    def __unload__(self):
        self.session.delObjects(self._tris)
        super().__unload__()
```

- 约定：
  - `id` 统一用 `cmd_<名称>`，可通过 `self.session.cmds.cmd_look` 或 `self.session.cmds["cmd_look"]` 访问；
  - `group` 用层级组名（如 `cmd.look`、`cmd.move`），便于 `session.enableGroup("cmd.look")` 整组启停；
  - `priority` 默认 `100`，数值越小越先匹配（异步执行路径按升序匹配；同步路径的匹配注意事项见 [执行 API](execution-api.md)）；需要抢占其它命令时适当调小；
  - `Command` 的 `execute` 必须是 `async def`（基类默认只做 `reset()`）；返回值由你自己约定，推荐用 `SUCCESS` / `FAILURE` / `TIMEOUT` 三个常量；
  - 需要“发命令 + 等成功/失败/重试触发器”时优先用 `SimpleCommand`（构造参数 `patterns, succ_tri`，`fail_tri` / `retry_tri` 走 kwargs，重试上限 `MAX_RETRY = 20`）；
  - 继承 `IConfig` 才能使用装饰器写法（如 `@exception`），并记得 `super().__init__` / `super().__unload__()`；
  - 互调其它命令用 `await self.session.cmds.cmd_move.execute(...)`，而不是重复实现匹配逻辑。
- 命令内部创建的手动触发器（如上面的临时触发器）应保存在 `self._tris` / `self._objs` 这类自定义容器（**注意：不要依赖框架清理 `_objs` 这个名字**）中，并在 `__unload__` 里 `self.session.delObjects(...)`。
- 命令对象的完整写法（标准骨架、三种调用方式、重试与常见坑）见 [命令对象（Command）](command.md)。

### 5.2 作业层

- 作业是较长的流程（采集、巡逻、任务循环），通常不注册为 `Command`，而是由命令或定时器启动。
- 建议定义自己的 `Job` 基类：保存 `session`、作业状态、当前子任务；提供 `start()` / `stop()` / `status()` 与 `__unload__`。
- 作业内部等待响应时使用 [执行 API](execution-api.md) 与 [异步与任务](async-and-tasks.md) 中的手段：
  - `await self.session.waitfor(cmd, tri.triggered())`；
  - `await self.session.wait_triggers(cmd, group="...", timeout=...)`；
  - `await self.create_task(self.session.cmds.cmd_runto.execute(...))` 串起既有命令；
  - 超时与取消用 `asyncio.wait_for`，并在 `finally` 中删除临时对象/恢复开关。
- 一个作业同时只应运行一份：用状态标志或运行中任务检查防重入。

## 6. 依赖管理、配置与 HTTP

- 第三方依赖只在启动目录用 `uv add <package>`（或 `pip install` 到同一虚拟环境）安装，不要修改 PyMUD 自身依赖；脚本顶部的 `import` 应在启动虚拟环境中可解析。
- 不要在脚本中硬编码密码、token 等敏感信息：放在环境变量或本地未提交的配置文件中，通过 `os.environ` 读取。
- 脚本需要网络请求时，用会话自带的异步客户端：`client = session.getHttpClient()` → `await client.start()` → `await client.retrieveWebpage(url)` / `await client.retrieveWebImage(url)` → 需要展示图片时 `client.imageToBase64(data, filename)` 配合 `session.broadcast(...)` → **始终在 `finally` 中 `await client.close()`**。

- 耗时计算或同步第三方库请放入 `asyncio.to_thread(...)`，避免阻塞共享事件循环。

## 7. 清理与自测清单

- [ ] 每个 `IConfig` 子类：`__init__` 调用 `super().__init__(session, *args, **kwargs)`；`__unload__` 调用 `super().__unload__()`。
- [ ] 手动创建的对象（触发器、别名、定时器、命令、Watcher）都保存在自有容器中，并在 `__unload__` 里 `delObjects`。
- [ ] 定时器在停用/卸载时失能；会话任务通过 `session.create_task` 创建。
- [ ] 根入口 `Configuration.__unload__` 逆序卸载所有子模块。
- [ ] `#load my` → `#reload my` → `#unload my` 三条路径逐条验证：无重复对象、无残留触发器、无报错。
- [ ] `#modules` / `#tri` / `#ali` / `#timers` / `#commands` 检查对象数量与 `id` 命名。
- [ ] `pymud.yaml` 的自动加载配置在**新建会话**后生效；断线重连不会重新加载模块（模块实例与变量保留，见 [变量、展开与持久化](variables.md)）。

## 8. 待补充（需实测 / 截图）
- 完整示例工程目录的 `#load my` / `#reload my` / `#unload my` 输出实拍。
- 含 `commands/`、`jobs/` 子包时相对导入与自动发现顺序的验证。
- `uv add` 后重启服务加载第三方库的实测记录。
