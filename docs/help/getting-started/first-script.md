# 第一个脚本

> 五分钟跑通：放一个脚本文件、`#load` 加载、看到别名/触发器/状态栏生效。
> 适用版本：api_version 0.44.0 · 自 0.27 起

## 1. 本页覆盖

- 脚本放在哪、怎么写
- 最小可运行示例（别名 + 触发器 + 定时器 + 状态栏）
- 加载 / 重载 / 卸载
- 让角色登录后自动加载脚本
- 没生效怎么排查

## 2. 脚本放哪里

- 脚本就是**普通 Python 模块**，放在启动目录下（或启动目录里的包中）。
- 启动目录已加入 `sys.path`，所以文件 `my_script.py` 的导入名就是 `my_script`；包 `script/my_script.py` 的导入名是 `script.my_script`。
- 建议按 [实战工程组织](../scripting/project-layout.md) 的目录结构放置多个脚本，但刚开始一个文件就够。

## 3. 最小示例

![示例脚本产出的状态面板（气血 / 内力进度条与可点击链接）](../_static/screenshots/07-status-panel.png)

在启动目录新建 `my_script.py`：

```python
from pymud import IConfig, Session, alias, trigger, timer


class MyConfig(IConfig):
    """模块主配置：继承 IConfig，装饰器创建的对象会被自动托管。"""

    def __init__(self, session: Session, *args, **kwargs):
        super().__init__(session, *args, **kwargs)   # 必须：初始化托管对象
        self.session.setOverview(self.overview)       # 会话概览

    def overview(self):
        return {"HP": self.session.getVariable("hp") or "?"}

    @alias(r"^gp\s(.+)$", id="ali_get", group="demo")
    def get_from_corpse(self, id, line, wildcards):
        # 输入 gp 武器 → 自动发 get 命令
        self.session.writeline(f"get {wildcards[0]} from corpse")

    @trigger(r"^\[告警\]\s*(.+)$", group="demo")
    def on_alert(self, id, line, wildcards):
        self.session.info(wildcards[0], "告警")
        self.session.setVariable("last_alert", wildcards[0])

    @timer(5, id="ti_tick", group="demo")
    def tick(self, id):
        self.session.info("5 秒一次", "定时器")

    def __unload__(self):
        super().__unload__()                          # 必须：清理托管对象
```

保存后，在会话输入框执行：

```text
#load my_script
```

看到加载成功提示后：

- 输入 `gp 匕首`，应发出 `get 匕首 from corpse`；
- 收到 `[告警] xxx` 时终端出现「告警」信息；
- 每 5 秒出现一次定时器信息；
- 概览面板（`setOverview`）多出一行 `HP`。

```{note}
`__init__` 首句的 `super().__init__(session, *args, **kwargs)` 和 `__unload__` 里的 `super().__unload__()` 都不能省：
前者负责把装饰器创建的对象注册到会话，后者负责清理它们。手动创建的对象不在托管范围内，要自己
在 `__unload__` 里用 `session.delObjects(...)` 删除。
```

## 4. 加载 / 重载 / 卸载

| 操作 | 命令 | 说明 |
|---|---|---|
| 加载 | `#load my_script`（多个可写 `#load a b` 或 `#load a,b`） | 按 Python 导入名加载；加载时实例化模块里的 `IConfig` 子类 / `Configuration` 类 |
| 重载 | `#reload my_script`（不带参数重载全部） | 重新导入模块并重建配置对象；只作用于 `#load` 加载过的模块 |
| 卸载 | `#unload my_script` | 调用 `IConfig.__unload__()` 并移除对象 |
| 查看 | `#modules` | 列出当前会话已加载模块 |

- 一个模块可以有多个 `IConfig` 子类，都会被实例化。
- 脚本里有语法错误时重载会失败，先修好再 `#reload`，或直接重启后端。

## 5. 角色登录后自动加载

在 `pymud.yaml` 里把脚本挂到角色或会话上（下次建会话生效）：

```yaml
sessions:
  pkuxkx:
    host: mud.pkuxkx.net
    port: 8081
    default_script: "my_script"             # 会话级默认脚本
    chars:
      myid: ["登录名", "密码", "my_script"]   # 角色级脚本（第三项，可写列表）
```

## 6. 没生效怎么排查

1. `#modules` 是否列出了 `my_script`？没有 → 用 `#load my_script` 手动加载看报错。
2. `#load` 报 `ModuleNotFoundError` → 确认文件在启动目录下、文件名与导入名一致、不是 `__pycache__` 等。
3. 对象建了但不触发 → 检查是否被 `#ignore`（`#ig`）全局禁用（全局禁用需再用 `#ig` 恢复，`#t+` 无法解除）；若是对象/组的 `enabled` 为假，用 `#t+ =<组名>` 或 `#t+ ><组名>`（含子组）重新启用；以及正则是否匹配。
4. 脚本报错 → 看终端里的错误行；给方法加 `@exception` 可避免异常中断后续触发。
5. 修改代码后没变 → `#reload my_script`；如果改的是被 `import` 进来的模块，需要重启后端。

## 7. 下一步

- [脚本开发](../scripting/index.md)：对象、装饰器、变量、异步、条件订阅、状态面板
- [嵌入命令参考](../commands/index.md)
- [Session API 速查](../reference/session-api.md)
