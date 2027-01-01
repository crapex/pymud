# 变量与模块

> 会话变量 / 全局变量的命令行操作，模块与插件的加载、重载、卸载，以及保存与持久化开关。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖

- `#variable`（`#var`）：查看、通配、设置
- `#global`：跨会话全局变量
- `#load` / `#reload` / `#unload` / `#modules` / `#reset`
- `#plugins`
- `#save` / `#persist`

## 2. `#variable`（别名 `#var`）

| 写法 | 说明 |
|---|---|
| `#var` | 列出本会话所有变量 |
| `#var {name}` | 查看变量 `name` 的值 |
| `#var prefix*` / `#var *suffix` | 按前缀 / 后缀通配列出变量 |
| `#var {name} {value}` | 设置变量（不存在则创建）；值先按 Python 表达式 `eval` 求值，求值失败才保存为字符串 |

- 变量写入 `session.vars`（可观察字典），会触发变量事件总线与条件订阅（Watcher）。
- 名字带 `/` 可作为路径式键使用（如 `family/family_name`），脚本读取时用 `session.getVariable("family/family_name")` 或下标路径。
- 系统变量 `%line` / `%raw` / `%copy` 由会话维护（`%copy` = 前端最近一次复制成功的剪贴板内容，原样保留；传输上限 64 KiB），不能当普通业务变量用。
- `_` 开头的变量视为临时变量，不会被 `#save` 与会话库变量快照保存。

```{note}
`#var hp 100` 存入整数 `100`；`#var hp 100+1` 存入 `101`；`#var hp "100"` 存入字符串 `"100"`；
`#var hp abc` 因 `abc` 求值失败才存字符串 `"abc"`。求值使用 Python `eval`，可执行任意表达式，
只对可信输入使用；脚本里需要明确类型时优先用 `session.setVariable("hp", 100)`。
```

## 3. `#global`

| 写法 | 说明 |
|---|---|
| `#global` | 列出所有全局变量 |
| `#global {name}` | 查看全局变量 `name` |
| `#global {name} {value}` | 设置全局变量（值先按 Python 表达式 `eval` 求值，失败才保存为字符串） |

- 全局变量跨会话共享，位于 `session.application.globals`。
- **纯内存**：进程重启后丢失；需要长期保存请写入会话变量并配合持久化。
- 脚本等价接口：`session.application.set_globals/get_globals/del_globals` 或 `application.globals["k"]`。

## 4. 模块：`#load` / `#reload` / `#unload` / `#modules` / `#reset`

| 命令 | 写法与行为 |
|---|---|
| `#load` | `#load mod1 mod2` 或 `#load mod1,mod2`；按 Python 导入名从启动目录 / 已安装包中查找并加载。参数是已加载插件的 `PLUGIN_NAME` 时，改为触发该插件的 `PLUGIN_SESSION_CREATE(session)` |
| `#reload` | 不带参数：重载全部模块；带名称：按名称重载模块或插件（模块名优先） |
| `#unload` | 不带参数：实际不会卸载任何模块（传 `dict_values` 导致类型不匹配），只继续调用 `reset()` 清空运行期对象 / 变量 / 任务，模块仍会出现在 `#modules`；带名称：卸载指定模块（调用 `IConfig.__unload__`）或触发插件 `PLUGIN_SESSION_DESTROY` |
| `#modules`（`#mods`） | 不带参数：列出当前会话已加载模块；带模块名：主模块显示配置类列表，子模块显示子模块提示，未加载则提示未找到 |
| `#reset` | 复位全部脚本：取消任务并清空触发器 / 命令 / 别名 / 变量等（同样不会卸载已加载模块） |

- `#reload` **只**作用于 `#load` 或配置加载的模块，不会重载脚本里 `import` 进来的模块。
- 模块有语法错误时 `#reload` 会失败：先修代码再重载，或重启后端。
- 模块写法（`IConfig` 约定、`objs` / `obj(id)`、`__unload__`）见 [模块与 IConfig](../scripting/module-and-config.md)。

## 5. `#plugins`

| 写法 | 说明 |
|---|---|
| `#plugins` | 显示已加载插件清单 |
| `#plugins {name}` | 显示指定插件的详情 |

- 插件放启动目录 `plugins/` 下的 `.py` 文件，由后端在启动时扫描加载。
- `#reload {插件名}` 会重载插件（依次触发各会话的销毁钩子 → 重新加载 → 启动钩子 → 各会话创建钩子）。
- 插件编写规则见 [插件](../scripting/plugins.md)。

## 6. `#save` 与 `#persist`

### 6.1 `#save`

- 把当前会话的可保存变量写入会话库变量快照（默认 `save/<会话名>.db`，SQLite）；不再生成 `.mud` 文件。成功提示会显示实际会话库文件名（如 `demo.db` 或冲突时的 `demo-<hash>.db`）。
- 跳过：`%line` / `%raw` / `%copy` 与 `_` 开头的临时变量；还会跳过 `persistence.variables_exclude` 通配黑名单里的变量。
- 变量以 pickle BLOB 保存在库中：自建类、namedtuple 等反序列化可能有兼容问题；建议只存基本类型、列表、字典。

### 6.2 `#persist`

| 写法 | 说明 |
|---|---|
| `#persist` / `#persist status` | 查看当前会话持久化写入总开关（仅输出开启 / 关闭） |
| `#persist on` / `#persist off` | 运行期开关当前会话的持久化写入；关闭期间不落 trace、变量快照与变更日志 |

- trace / 变量快照 / 变更日志各自的开关仍由 `persistence.trace_enabled` / `variables_enabled` / `variables_changelog` 配置；`#persist` 只是当前会话的运行期总闸，与配置项关系见 [配置（pymud.yaml）](../getting-started/settings.md)。
- 变量在主存储（会话库）里的自动保存由 `client.var_autosave` / `client.var_autoload` 控制。

## 7. 待补充（需实测 / 核对）

- `#var` 通配匹配是否同时支持前后缀与中间通配。
- `#save` 的保存成功提示文案。
- `#plugins {name}` 详情输出的字段。

## 8. 相关链接

- [命令总表](index.md)
- [变量与展开（脚本）](../scripting/variables.md)
- [模块与 IConfig（脚本）](../scripting/module-and-config.md)
