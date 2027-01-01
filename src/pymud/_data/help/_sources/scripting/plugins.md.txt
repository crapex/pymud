# 插件

> 应用级扩展：放在 `plugins/` 目录下的 `.py` 文件，通过 `PLUGIN_*` 钩子参与应用与会话生命周期。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖
- 插件目录与加载时机
- `PLUGIN_NAME` / `PLUGIN_DESC` 与四个生命周期钩子
- `#plugins` / `#reload` / `#load` / `#unload` 对插件的语义
- 插件中可用的 `app` / `session` 接口与清理约定
- 最小插件示例

## 2. 插件目录与加载

- 系统包内可有一个 `plugins/` 目录（包内自带，可能不存在；当前系统**不附带默认插件**）。
- 用户插件放在**启动目录下的 `plugins/`** 目录中，直接放 `.py` 文件即可。
- 应用对象 `PyMudApp` 构造时调用 `load_plugins()`：先扫描包内 `plugins/`，再扫描启动目录 `plugins/`，按文件名加载其中所有 `.py` 文件（同名插件后者覆盖前者）。
- 加载后会读取插件模块中的描述常量与钩子函数；插件清单可通过 `session.plugins`（等于 `session.application.plugins`，点访问字典）查看。

```{note}
插件是应用级对象，随 `PyMudApp` 创建一次；会话级脚本仍应放在启动目录或 `script/` 包中，用 `#load` / 配置自动加载。两者不要混放。
```

## 3. 描述常量与生命周期钩子

插件文件必须声明：

| 常量 | 类型 | 说明 |
|---|---|---|
| `PLUGIN_NAME` | `str` | 插件唯一标识；`#plugins`、`#reload`、`#load`/`#unload` 用它匹配 |
| `PLUGIN_DESC` | `dict` | 包含 `VERSION`、`AUTHOR`、`RELEASE_DATE`、`DESCRIPTION` 四个键（`#plugins` 展示时读取） |

模块文档字符串（`"""..."""`）作为插件帮助文本（`plugin.help`）。

钩子函数（全部可选，缺失时按 no-op 处理）：

| 钩子 | 触发时机 | 参数 |
|---|---|---|
| `PLUGIN_PYMUD_START(app)` | 应用启动（刷新循环启动时）调用一次 | `PyMudApp` |
| `PLUGIN_SESSION_CREATE(session)` | 新会话创建时；或 `#load <插件名>` 时 | `Session` |
| `PLUGIN_SESSION_DESTROY(session)` | 会话关闭收尾时；或 `#unload <插件名>` 时 | `Session` |
| `PLUGIN_PYMUD_DESTROY(app)` | 应用关停（刷新循环停止时）调用一次 | `PyMudApp` |

```python
# 放在 启动目录/plugins/hello.py
from pymud import SimpleTrigger

PLUGIN_NAME = "hello-plugin"
PLUGIN_DESC = {
    "VERSION": "1.0.0", "AUTHOR": "you", "RELEASE_DATE": "2026-12-15",
    "DESCRIPTION": "示例插件：每个会话添加一条提示触发器",
}


def PLUGIN_PYMUD_START(app):
    app.set_globals("hello_loaded", True)


def PLUGIN_SESSION_CREATE(session):
    SimpleTrigger(session, r"^欢迎来到", "look", id="plug_hello_tri", group="plugin")


def PLUGIN_SESSION_DESTROY(session):
    session.delTrigger("plug_hello_tri")
```

## 4. 管理命令与重载语义

| 命令 | 行为 |
|---|---|
| `#plugins` | 列出已加载插件清单（名称、版本、作者、日期、描述） |
| `#plugins <名称>` | 查看指定插件详情 |
| `#reload <插件名>` | 调用应用对象重载该插件：先对每个现存会话执行 `onSessionDestroy`，重新加载插件模块并执行 `PLUGIN_PYMUD_START`，再对每个会话执行 `PLUGIN_SESSION_CREATE` |
| `#load <插件名>` | 仅对该会话触发插件的 `PLUGIN_SESSION_CREATE(session)` —— **不是导入模块** |
| `#unload <插件名>` | 仅对该会话触发插件的 `PLUGIN_SESSION_DESTROY(session)` —— 不是卸载 Python 模块 |

- `#reload` 无参数只重载会话模块，不重载插件；插件重载需显式写插件名。
- 同名时的优先级：`#load` 先查插件名（命中则只触发插件的 `onSessionCreate`，不导入模块）；`#unload` / `#reload` 先查已加载模块，未命中再按插件名处理。
- 插件钩子名称来自 `PLUGIN_NAME` 常量而不是文件名；**如果插件没有声明 `PLUGIN_NAME`，加载会失败并记录日志**。
- 重载插件会重新执行插件文件顶层代码，模块级变量随之重建；应用全局变量里残留的旧对象不会被自动清理，需要插件自己在钩子里管理。

## 5. 插件里可用的接口与清理约定

- 钩子参数 `app` 是应用对象 `PyMudApp`：
  - `app.set_globals(name, value)` / `app.get_globals(name, default=None)` / `app.del_globals(name)`，或点访问 `app.globals`；
  - `app.sessions`：当前所有会话的字典（键为会话名）；
  - `app.plugins`：已加载插件清单；
  - `app.event_bus`、`app.settings` 等核心属性。
- 钩子参数 `session` 是会话对象，可用所有脚本 API（`setVariable`、`getVariable`、`exec_command`、`writeline` 等）。
- **清理约定**：
  - 插件在 `PLUGIN_SESSION_CREATE` 中创建的会话对象（触发器、别名、定时器等）必须在 `PLUGIN_SESSION_DESTROY` 中删除（`session.delObjects([...])`、`delTrigger` 等），否则重载/关闭会话时会残留。
  - 在 `PLUGIN_PYMUD_START` 中写入的全局变量或注册的应用级回调，宜在 `PLUGIN_PYMUD_DESTROY` 中清理或由重载逻辑重建。
  - 会话创建钩子可能因 `#load <插件名>` 被再次调用，创建对象时请使用固定 `id` 并先删除同名对象，避免重复 id 覆盖或重复注册。
  - 会话钩子（`PLUGIN_SESSION_CREATE` / `PLUGIN_SESSION_DESTROY`）的异常会逐个捕获并打印到对应会话；应用钩子（`PLUGIN_PYMUD_START` / `PLUGIN_PYMUD_DESTROY`）在同一个 `try` 块中依次调用，某个插件抛异常会中止本次剩余插件的应用钩子并记录应用错误日志——请自行保证钩子稳健并在创建前检查状态。

```{tip}
插件适合“跨会话共享的管理器 / 全局服务 / 应用级定时任务”。只影响单个会话的玩法逻辑，优先写成普通会话脚本，通过 `IConfig` 管理生命周期更简单。
```

## 6. 待补充（需实测 / 截图）
- 放入 `plugins/` 后首次启动的日志与 `#plugins` 输出实拍。
- `#reload <插件名>` 对已打开会话对象重建效果与旧对象清理实测。
