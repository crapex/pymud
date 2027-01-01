# 命令参考

PyMUD 支持在输入框中执行以 `#` 开头的嵌入命令（也可由脚本通过 `session.exec_command(...)` 触发）。

> 适用版本：api_version 0.47.0 · 自 0.27 起
> 本页是总则与总表；按用途分组的详解见各子页。

## 1. 本页覆盖

- 通用语法与展开规则
- 38 条命令总表
- 别名表（20 个）
- 哪些命令能创建对象、哪些不能
- 风险提示

## 2. 通用语法

- **前缀**：嵌入命令固定以 `#` 开头。不加前缀的文本直接发给服务器。`client.appcmdflag`（默认 `#`）只决定哪些输入不计入“上次命令”（`#repeat` 用），不改变命令前缀。
- **分隔符**：用 `client.seperator`（默认 `;`）串联多条命令：`eat liang;#wa 300;drink jiudai`。注意字段名拼写就是 `seperator`。
- **代码块**：参数里含空格或 `;` 时用 `{...}` 包起来：`#ali {^gp\s(.+)$} {get %1 from corpse}`。
- **展开规则**（用于 `#alias` / `#trigger` / `#timer` 创建的 `code`、`#replace`、`#num` 等）：
  - `%1` ~ `%9`：正则捕获组（对应 `wildcards[0..8]`）
  - `%line`：当前行纯文本；`%raw`：当前行原始文本（含 ANSI）
  - `%xxx`：取**变量名就叫 `"%xxx"`** 的变量值（系统变量也走这条路）；`@xxx`：取变量 `xxx` 的值（前缀可由 `client.var_eval` 改）
- **帮助**：`#help` 列出全部主题，`#help <topic>` 显示该命令完整帮助（topic 不带 `#`，内容取自命令自身的文档字符串）。
- **重复**：`#{num} {code}` 表示把 `code` 执行 `num` 次（如 `#3 get m1b from nang`），可嵌套；**不是** `#num 3 ...`。

```{note}
分隔符是 `client.seperator`（拼写就是 seperator），变量求值前缀是 `client.var_eval`（默认 `@`）。
写成别的字段名（如 `separator`）不会报错但也不生效。
```

## 3. 命令总表（38 条）

| 命令 | 别名 | 参数 | 作用 |
|---|---|---|---|
| `#help` | — | `[topic]` | 列出帮助主题，或显示指定主题的完整帮助 |
| `#exit` | — | — | 退出应用（有已连接会话时统一弹出一次确认，列出全部已连接会话） |
| `#close` | — | `[-f\|--force] [session_name]` | 关闭当前/指定会话；已连接时默认需确认，`-f` 强制 |
| `#connect` | `#con` | `[>>\|>>><选择串>]` | 连接服务器；`>>` 覆盖会话网络配置、`>>>` 不覆盖 |
| `#disconnect` | `#dis` | — | 断开连接（保留会话对象） |
| `#info` | — | `{msg}` | 输出一行信息（`session.info`） |
| `#warning` | — | `{msg}` | 输出一行警告（`session.warning`） |
| `#error` | — | `{msg}` | 输出一行错误（`session.error`） |
| `#clear` | `#cls` | — | 清空当前会话终端显示与缓冲（后端发布 `app_control` 清屏事件） |
| `#test` / `#show` / `#echo` | `#show`、`#echo` | `{text}` | 模拟收到服务器文本测试触发器（三者语义不同，见 [会话与显示](session-and-display.md)） |
| `#wait` | `#wa` | `{ms}` | 异步等待指定毫秒数（用于命令间延时） |
| `#timer` | `#ti` | 见 [对象操作命令](objects.md) | 查看 / 启停 / 删除 / 创建定时器 |
| `#variable` | `#var` | 见 [变量与模块](variables-and-modules.md) | 列出 / 查看 / 设置会话变量（设置值按 Python 表达式 `eval` 求值，失败才存字符串） |
| `#alias` | `#ali` | 见 [对象操作命令](objects.md) | 查看 / 启停 / 删除 / 创建别名 |
| `#trigger` | `#tri`、`#action` | 见 [对象操作命令](objects.md) | 查看 / 启停 / 删除 / 创建触发器 |
| `#watcher` | `#wri` | 见 [对象操作命令](objects.md) | 查看 / 启停 / 删除条件订阅（**不能**从命令行创建） |
| `#global` | — | 见 [变量与模块](variables-and-modules.md) | 操作跨会话全局变量 |
| `#command` | `#cmd` | 见 [对象操作命令](objects.md) | 查看 / 启停 / 删除命令对象（只能由脚本创建） |
| `#task` | — | — | 列出当前会话管理的异步任务（调试用） |
| `#modules` | `#mods` | `[mod ...]` | 显示已加载模块清单；带模块名查看主模块配置类列表或子模块提示 |
| `#load` | — | `{mod1} [{mod2} ...]` 或逗号分隔 | 加载模块；参数是插件名时触发该插件 `PLUGIN_SESSION_CREATE` |
| `#reload` | — | `[mod/plugin ...]` 或逗号分隔 | 重载指定或全部模块；参数是插件名时重载插件 |
| `#unload` | — | `[mod/plugin ...]` 或逗号分隔 | 带参数卸载指定模块（调用 `IConfig.__unload__`）或触发插件 `PLUGIN_SESSION_DESTROY`；无参数实际不卸载模块，只执行 `#reset`（模块仍留在 `#modules`） |
| `#reset` | — | — | 复位全部脚本：取消任务并清空触发器 / 命令 / 别名 / 变量等（不卸载已加载模块） |
| `#ignore` | `#ig`、`#t+`、`#t-` | 见 [对象操作命令](objects.md) | `#ig` 切换触发器全局使能；`#t+`/`#t-` 成组启用/禁用对象 |
| `#save` | — | — | 保存会话变量：写入会话库（SQLite）变量快照（不再生成 `.mud`） |
| `#gmcp` | — | 见 [对象操作命令](objects.md) | 查看 / 启停 / 删除 GMCPTrigger（只能由脚本创建） |
| `#num` | — | — | 见下方说明：语法是 `#{num} {code}`，不是 `#num ...` |
| `#repeat` | `#rep` | — | 重发上一次人工输入的命令 |
| `#replace` | — | `{new_display}` | 把当前行显示替换为 `new_display`（同步触发器中用） |
| `#gag` | — | — | 当前行不显示（同步触发器中用，触发器本身仍生效） |
| `#message` | `#mess` | `{msg}` | 向所有在线前端广播模态提示框（非阻塞；不写终端 / 历史 / 持久化） |
| `#plugins` | — | `[plugin_name]` | 显示插件清单或指定插件详情 |
| `#py` | — | `{py_code}` | 执行 Python 语句，`self` 为当前 `session`；异常被捕获并输出错误，不中断后续命令 |
| `#all` | — | `{code}` | 向所有会话统一发送 `code` |
| `#log` | — | 见 [高级与调试](advanced.md) | 控制会话记录器（Logger） |
| `#memory` | `#mem` | 见 [内存监控调试](../memory-monitor.md) | 进程级内存监控（tracemalloc）：开关 / top / diff / 状态 / GC / 对象 / RSS / 采样 |
| `#persist` | — | `[status\|on\|off]` | 查看或开关当前会话的持久化写入 |

> 此外还有应用级命令 `#session`（新建会话）与 `#<会话名>`（切换到该会话，或在其中执行命令），见 [会话与显示](session-and-display.md)。
> 注意 `#<数字> {code}` 是重复执行语法（见上文 `#{num} {code}`），**不是**切换会话。

## 4. 别名表（20 个）

| 别名 | 等价命令 | 别名 | 等价命令 |
|---|---|---|---|
| `#ali` | `#alias` | `#var` | `#variable` |
| `#cmd` | `#command` | `#rep` | `#repeat` |
| `#ti` | `#timer` | `#con` | `#connect` |
| `#tri` | `#trigger` | `#dis` | `#disconnect` |
| `#wri` | `#watcher` | `#wa` | `#wait` |
| `#mess` | `#message` | `#action` | `#trigger` |
| `#cls` | `#clear` | `#mods` | `#modules` |
| `#ig` | `#ignore` | `#t+` / `#t-` | `#ignore`（成组启停） |
| `#show` | `#test` | `#echo` | `#test` |
| `#mem` | `#memory` | | |

## 5. 哪些命令能创建对象

| 对象类型 | 命令行创建 | 子命令查看/启停/删除 |
|---|---|---|
| 别名 `Alias` | 可以：`#ali {正则} {代码}` | 可以 |
| 触发器 `Trigger` | 可以：`#tri {正则} {代码}` | 可以 |
| 定时器 `Timer` | 可以：`#ti {秒} {代码}` | 可以 |
| 条件订阅 `Watcher` | **不可以**（需条件对象，用 `@watcher` / `session.watch`） | 可以 |
| 命令对象 `Command` | **不可以**（需继承 `Command` 写 `execute`） | 可以 |
| GMCP 触发器 `GMCPTrigger` | **不可以**（需 GMCP 包名，用 `@gmcp` / 构造器） | 可以 |

命令行创建出来的对象等价于脚本里的 `SimpleAlias` / `SimpleTrigger` / `SimpleTimer`。

## 6. 风险提示

- `#py` 在后端进程内执行任意 Python，`self` 是当前 `session`；异常会被捕获并打印 `Python执行错误：...`，不会抛出或中断后续命令链，但仍拥有后端进程权限。
- `#reset` 会清空触发器、命令、别名、变量并取消任务，通常是调试用，**不要**在挂机时随手执行。
- `#all` 向所有会话发命令，包括后台挂机会话，注意副作用。
- `#task` / `#memory` 是调试命令，任务多或开启监控时会有性能开销；`#memory` 为进程级，会影响所有会话。
- 脚本里不要用 `#save` 代替会话库：保存变量后要恢复需依赖变量自动加载与持久化配置，见 [变量与模块](variables-and-modules.md)。

```{toctree}
:maxdepth: 1

session-and-display
objects
variables-and-modules
advanced
```
