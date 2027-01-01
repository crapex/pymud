# 模块与 IConfig

> 脚本模块如何被加载、`IConfig` 如何自动创建对象并正确清理。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖
- 模块放置位置与导入名
- `IConfig` 的构造、装饰器物化与只读 `objs`
- 手动创建对象与 `__unload__` 清理约定
- 主配置模块识别与多 `IConfig`
- `#load` / `#reload` / `#unload` 与配置自动加载

## 2. 模块放在哪里、叫什么名字

- 脚本就是普通 Python 模块，放在**启动目录**下（启动目录会自动加入 `sys.path`）。
- 可以是单文件（如 `my_script.py`）或包（如 `script/`）；模块名就是 Python 导入名，不带 `.py`，例如 `#load my_script`、`#load script.common`。
- 加载后可通过只读属性 `session.modules` 查看已加载模块（`OrderedDict`，值为模块信息对象，含 `module` / `config` / `filename` / `ismainmodule`）。
- 加载/卸载/重载可用嵌入命令，也可在脚本中调用 `session.load_module(...)`、`session.reload_module(...)`、`session.unload_module(...)`（参数可传单个字符串或列表）。

## 3. IConfig：自动实例化与装饰器物化

```python
from pymud import IConfig, Session, alias, trigger

class MyConfig(IConfig):
    def __init__(self, session: Session, *args, **kwargs):
        super().__init__(session, *args, **kwargs)   # 必须调用，装饰器对象在此创建
        self.session.setVariable("loaded", True)
        self._my_objs = []                           # 手动创建的对象自己保存

    @alias(r"^gp\s(.+)$", id="ali_get", group="sys")
    def get_from_corpse(self, id, line, wildcards):
        self.session.writeline(f"get {wildcards[0]} from corpse")

    @trigger(r"^\[告警\]\s*(.+)$", group="log")
    def on_alert(self, id, line, wildcards):
        self.session.info(wildcards[0], "告警")

    def __unload__(self):
        self.session.delObjects(self._my_objs)      # 手动对象需自行清理
        super().__unload__()                        # 必须调用，清理装饰器对象
```

### 3.1 构造约定

- 构造签名写 `__init__(self, session, *args, **kwargs)`，首句调用 `super().__init__(session, *args, **kwargs)`。
- 加载器在自动创建配置实例时会额外传入 `reload: bool`（首次加载为 `False`，`#reload` 重载时为 `True`）。需要区分时先读 `reload = kwargs.get("reload", False)`，再把 `*args, **kwargs` 继续传给父类。
- 装饰器对象由元类扫描并在 `IConfig` 构造阶段创建；**若覆盖 `__init__` 却未调用 `super().__init__`，装饰器不会生效**。
- 模块加载时，只会自动实例化**定义在该模块内**、继承自 `IConfig` 的类，以及名字恰为 `Configuration` 的类（后者常用于根入口加载器，见 [工程组织](project-layout.md)）。

### 3.2 装饰器方法如何被扫描成对象

- 装饰器本身只给函数打标记（`__pymud_decorators__`）。
- 类创建时元类收集带标记的方法；实例化时 `IConfig` 按标记创建 `Alias` / `Trigger` / `Timer` / `GMCPTrigger` / `Watcher` 对象，并以 `onSuccess=绑定方法` 回调。
- 所有这类对象自动加入会话，并登记在该配置实例的内联对象表中。

### 3.3 只读属性 `objs` / 方法 `obj(id)`

| 用法 | 说明 |
|---|---|
| `self.objs` | 只读属性，返回装饰器自动创建的对象字典（键为对象 `id`，支持点访问如 `self.objs.ali_get`） |
| `self.obj("ali_get")` | 按 `id` 取内联对象，不存在返回 `None` |
| `self.objs["ali_get"]` | 同上，字典下标访问 |

```{warning}
不存在 `self._objs` 托管约定。`self.objs` 是只读属性，只包含装饰器创建的对象；把手动创建的对象塞进 `self._objs` 不会被框架自动清理。
```

### 3.4 手动创建的对象与 `__unload__`

- 手动创建对象（`Trigger(...)`、`SimpleAlias(...)` 等）时，构造器会自动把对象注册到会话；但框架**不托管**它们的销毁。
- 请把它们保存在自己的容器（如 `self._my_objs = [...]`）中，在 `__unload__()` 里调用 `self.session.delObjects(self._my_objs)`。
- 覆盖 `__unload__()` 时**必须**调用 `super().__unload__()`，否则 `IConfig` 不会清理装饰器对象。
- `delObjects` 接受单个对象、列表/元组或字典；单个对象也可用 `delObject` 或各类型的 `delAlias` / `delTrigger` 等。

## 4. 主配置模块的识别规则

- 模块加载时会遍历模块自身定义的类：**任意一个 `IConfig` 子类（或名为 `Configuration` 的类）**都会被实例化。
- 只要模块中至少实例化了一个配置类，该模块就被视为主配置模块（`ismainmodule` 为真）；`#modules <模块名>` 会列出它包含的配置类。
- **多个 `IConfig` 类会全部实例化**（因此一个模块内可以有多个配置类，但也意味着每个类都会创建自己的装饰器对象）。
- 若某个配置类实例化抛异常，该错误会记录日志，模块加载结果为失败，但不会阻断同模块其它配置类的尝试。

## 5. `#load` / `#reload` / `#unload` 与自动加载

| 操作 | 行为 |
|---|---|
| `#load mod1 mod2` / `#load mod1,mod2` | 按顺序逐个加载；若模块名是已加载**插件名**，触发插件的 `onSessionCreate`（不导入模块） |
| `#reload` | 重载所有由 `#load` 加载的模块（逐个卸载旧配置再重新导入/实例化） |
| `#reload mod` | 重载指定模块；若名字是插件名，则重载插件（见 [插件](plugins.md)） |
| `#unload mod` | 卸载指定模块并调用其配置的 `__unload__`；若名字是插件名，触发 `onSessionDestroy` |
| `#unload`（无参数） | 卸载所有模块并复位会话（取消任务、清空对象与变量） |

- **`#reload` 只重载通过 `#load`（或配置自动加载）纳入模块管理的模块，不会重载脚本里 `import xxx` 的模块**。目标模块被重新导入执行，并重新创建其配置实例。
- 加载/重载顺序按命令给出的顺序执行；模块间有依赖时请手动安排先后顺序。
- 对已加载模块再次 `session.load_module(name)` 会触发该模块重载（而不是忽略）。

### 5.1 配置自动加载（`default_script` / `chars`）

在 `pymud.yaml` 的 `sessions.<组>` 下可指定自动加载脚本：

```yaml
sessions:
  pkuxkx:
    host: mud.pkuxkx.net
    port: 8081
    default_script: ["common_modules"]        # 组级默认脚本：字符串或列表
    chars:
      xiao: ["登录名", "密码", ["my_helpers"]] # 三元组第三项：该角色额外脚本
```

- 角色脚本列表 = `default_script` + `chars.<角色>` 第三项（两者都支持字符串或列表）。
- 会话创建时，在变量自动加载之后、自动连接之前，按顺序调用模块加载。
- 在配置文件中绑定即可，无需在输入框手动 `#load`。

```{note}
若模块里既有装饰器写法又有手动创建的对象，推荐：装饰器对象交给 `self.objs` 与 `super().__unload__()`，手动对象放进自己的列表并在 `__unload__` 里 `delObjects`。
```

## 6. 待补充（需实测 / 截图）
- 多 `IConfig` 同模块、模块加载失败时的会话提示实拍。
- 不同启动目录结构下 `#load` 相对/绝对导入名示例的实测。
