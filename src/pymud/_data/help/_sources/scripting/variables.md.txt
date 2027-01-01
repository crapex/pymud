# 变量、展开与持久化

> 会话变量与全局变量的读写、代码中的 `%`/`@` 展开规则，以及哪些变量会被保存。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖
- 会话变量：`session.vars` 与读写/删除 API
- 全局变量：`application.globals` 及会话快捷方法
- 三类展开规则：捕获组、系统变量、`%变量` / `@变量`
- 变量事件（供 Watcher 使用）
- 持久化边界与恢复

## 2. 会话变量

`session.vars` 是一个可观察字典（`ObservableDict`，继承点访问字典），键只允许字符串，值可为任意 Python 类型：

```python
session.vars.hp = 100                         # 等价于 setVariable("hp", 100)
hp = session.vars.hp                          # 不存在时为 None
name = session.getVariable("name", "未知")    # 支持默认值
session.setVariable("bag", {"jin": 3})
jin = session.getVariable("bag[jin]", 0)      # 支持下标路径：a[0] / a[k]（字典键直接取方括号内文本，不剥引号）
session.updateVariables({"hp": 90, "mp": 50})
qi, jing = session.getVariables(["qi", "jing"])
session.setVariables(["qi", "jing"], [100, 80])
session.delVariable("hp")                     # 删除键（不是设为 None）
```

### 2.1 API 速查

| 接口 | 说明 |
|---|---|
| `session.vars` | 会话变量字典；点访问/下标访问均可；赋值等价于 `setVariable` |
| `setVariable(name, value)` | 设置变量（不存在则创建） |
| `getVariable(name, default=None)` | 取值；`name` 支持 `a[0]` / `a[k]` 形式的下标路径（对象为 dict / list / tuple 时逐层解析；下标 key 直接取方括号内文本，不剥离引号） |
| `delVariable(name)` | 从变量字典中移除该键 |
| `setVariables(names, values)` | 批量设置；名称与值必须为等长的列表/元组 |
| `getVariables(names)` | 批量获取，返回元组，可直接解包 |
| `updateVariables(kvdict)` | 用字典批量更新/新增变量 |

### 2.2 变量事件

- 只有**真实变化**（新旧值不同或类型不同）才产生变量变化事件；重复赋同一个值不触发。
- 赋值、删除、嵌套容器变化（冒泡/`touch`）都会驱动条件订阅求值，供 [Watcher](watcher.md) 使用。
- 事件发布先于后续动作；通过变量事件驱动逻辑时，不要在同步判定中做耗时操作。

## 3. 全局变量（跨会话共享）

- 全局变量挂在应用对象上：`session.application.globals`（点访问字典），所有会话共享同一份。
- 应用对象 `session.application` 是 `PyMudApp`，提供 `get_globals(name, default=None)` / `set_globals(name, value)` / `del_globals(name)`。
- 会话对象也提供同义快捷方法：`session.getGlobal(name, default=None)` / `session.setGlobal(name, value)` / `session.delGlobal(name)`，以及只读属性 `session.globals`。
- 全局变量**不参与**变量条件订阅（Watcher 只看会话变量）。

```python
app = session.application
app.set_globals("token", "abc")
token = app.get_globals("token", "")
app.del_globals("token")

# 会话级快捷写法
session.setGlobal("token", "abc")
session.globals.token = "abc"
```

## 4. 展开规则（`%` 与 `@`）

变量展开发生在**命令代码/代码块执行**时（如 Simple 别名/触发器的命令代码、`#` 命令参数）。触发/别名匹配本身不自动替换变量；`writeline` 也不做展开（详见 [执行 API](execution-api.md)）。

| 写法 | 规则 |
|---|---|
| `%1` ~ `%9` | 取当前匹配的第 N 个捕获组；捕获组不足时展开为字符串 `"None"` |
| `%line` | 当前匹配行（去 ANSI 的纯文本） |
| `%raw` | 当前匹配行（含 ANSI 原始文本） |
| `%xxx` | 查询**名称就叫 `"%xxx"` 的会话变量**（例如变量 `"%fullme"` 用 `%fullme` 展开）；不存在展开为空字符串 |
| `@xxx` | 查询名为 `xxx` 的会话变量；前缀由 `client.var_eval` 配置，默认为 `@`，不存在展开为空字符串 |

```{warning}
`%fullme` 不会去找名为 `fullme` 的变量，而是找名为 `"%fullme"` 的变量。若你的脚本用 `session.setVariable("fullme", ...)`，展开时应写 `@fullme`；若想用 `%fullme`，请设置变量名 `"%fullme"`。
```

- 代码按空白分词（`{}` 花括号与引号内的空格保留），因此带空格的参数请用 `{...}` 包裹。
- `#var` / `#global` 的值先按 Python 表达式 `eval` 求值，求值失败才作为字符串保存（`#var hp 100` 存整数 `100`，`#var hp abc` 存字符串 `"abc"`）；随后走 `setVariable` 并触发变量事件。求值可执行任意表达式，只对可信输入使用。

## 5. 持久化边界

### 5.1 哪些变量会保存

| 规则 | 说明 |
|---|---|
| `_` 开头的变量 | **不保存**（临时变量约定，如 `_menpaiLoaded`） |
| `%line` / `%raw` / `%copy` | **不保存**（系统变量；`%line`、`%raw` 随服务器文本实时更新；`%copy` = 前端最近一次复制成功的剪贴板内容，原样保留且传输上限 64 KiB，也不写变量变更日志） |
| `persistence.variables_exclude` | 通配黑名单（按 `fnmatch` 匹配变量名，如 `["*password*"]`）；在写入持久化快照时过滤 |
| 其它可序列化变量 | 写入会话 SQLite 变量快照；`#save` 也只写 SQLite 快照（不再生成 `.mud` 文件） |

- 变量值支持任意 Python 类型，但为了持久化建议使用可序列化类型（pickle 保留 tuple/set 等类型；namedtuple 等自定义类型重载后比较可能不一致）。
- `session.vars` 在会话复位（`#reset`）时会清空。

### 5.2 持久化写入与恢复

- 配置项 `persistence.enabled` 为总开关，`persistence.variables_enabled` 控制变量快照是否落库；`persistence.flush_interval`（默认 `1.0` 秒）控制后台批量刷盘间隔。写入先入有界队列，不阻塞 MUD 解析热路径；刷盘窗口内崩溃可能丢最近记录。
- **自动保存**：断线时若 `client.var_autosave=True`（默认）会保存变量；会话销毁/应用关停时也会写变量快照。
- **自动加载**：新建会话时若 `client.var_autoload=True`（默认），从该会话的 SQLite 变量快照加载；加载为静默导入（不触发变量事件、不补历史）。重启只恢复变量，不会自动重建会话或重连服务器。
- **运行时开关**：`#persist on` / `#persist off` / `#persist`（或 `#persist status`）控制当前会话是否写入持久化（关闭期间不落 trace / 变量快照 / 变更日志）。总开关关闭时提示不可用。
- **`#save`**：立即保存当前会话可导出变量到 SQLite 变量快照（需持久化可用）。

```{note}
所有持久化统一在 SQLite 会话库中；旧版 `.mud` pickle 文件不再写入，也不会被自动加载。需要保留旧存档请自行备份；`persistence.variables_exclude` 在写入变量快照时过滤。
```

## 6. 相关命令

- `#var` / `#variable`：列出/查看/按前缀后缀通配查看/设置会话变量（值先 `eval` 求值，失败才存字符串，详见 [命令参考](../commands/index.md)）。
- `#global`：列出/查看/设置全局变量。
- `#save` / `#persist`：见 §5；完整配置字段见 [配置（pymud.yaml）](../getting-started/settings.md)。

## 7. 待补充（需实测 / 截图）
- 带下标路径变量（`a[0]`、`a[k]`）在展开与保存后的类型往返实测。
- 敏感变量配合 `variables_exclude` 后 SQLite 中 `variables` 表的实际内容截图。
