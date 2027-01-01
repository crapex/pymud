# 对象操作命令

> 查看、启停、删除与（部分）创建运行时对象的命令。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖

- 六类对象共用的一套参数语法
- 哪些能创建、哪些只能查看/启停/删除
- `#alias` / `#trigger` / `#timer` 创建语法
- `#command` / `#gmcp` / `#watcher` 的边界
- 分组与全局开关：`#ignore` / `#t+` / `#t-`

## 2. 共用参数语法

对 `#alias` / `#trigger` / `#timer` / `#watcher` / `#command` / `#gmcp` 这六类命令，参数写法一致（`#gmcp` 以 GMCP 包名作为 id，其余以对象 `id`）：

| 写法 | 作用 |
|---|---|
| `#命令`（无参数） | 列出本会话全部该类型对象 |
| `#命令 {id}` | 按对象 id 显示详情（裸参数始终按 id 处理） |
| `#命令 {id} on` / `off` / `del` | 启用 / 禁用 / 删除该对象 |
| `#命令 ={组名}` | 仅列出组名为 `组名` 的对象（`=` 不可省略） |
| `#命令 >{组名}` | 列出 `组名` 及其所有 `组名.*` 子组的对象 |
| `#命令 ={组名}` / `>{组名}` 加 `on` / `off` / `del` | 对整组对象批量启用 / 禁用 / 删除 |

- 组名支持点号分层：`cmd.move.north` 属于组 `cmd.move.*` 的子组，`#cmd >cmd` 会一并列出。
- 按组操作必须显式写 `=`（仅当前组）或 `>`（含子组）；不写前缀会被当作对象 id。
- 两参数时若首参既不是已有 id、也不以 `=` / `>` 开头，`#alias` / `#trigger` / `#timer` 会进入创建分支（把两个参数当 `pattern`/`seconds` 与 `code`），见第 3 节。
- 删除是立即生效的；脚本自己创建的对象若还要再引用，删除前请自行做好清理。

## 3. 创建语法（仅限 `#alias` / `#trigger` / `#timer`）

| 命令 | 创建写法 | 示例 |
|---|---|---|
| `#alias` | `#ali {pattern} {code}` | `#ali {^gp\s(.+)$} {get %1 from corpse}` |
| `#trigger` | `#tri {pattern} {code}` | `#tri {^你进入了(.+)。$} {#info 到了 %1}` |
| `#timer` | `#ti {秒} {code}` | `#ti 100 {drink jiudai;#wa 200;eat liang}` |

- `pattern` 是 Python 正则表达式；`code` 中可用 `%1`~`%9`、`%line`、`%raw`、`@变量`、`%变量`。
- 命令行创建的对象等价于脚本中的 `SimpleAlias` / `SimpleTrigger` / `SimpleTimer`（`Simple*` 变体的第二/第三参数为命令代码块）。
- 创建后的对象 id 会自动生成并在成功提示中给出；可在 `#ali` / `#tri` / `#ti` 列表里查到。
- 命令中嵌套命令用 `{}` 括起来；含 `;` 的代码同理。

## 4. 只能查看/启停/删除的对象

| 命令 | 创建方式 | 命令行能力 |
|---|---|---|
| `#watcher`（`#wri`） | `@watcher` 装饰器、`Watcher`/`SimpleWatcher` 构造、`session.watch(...)` | 查看 / 启停 / 删除（**不能**从命令行创建） |
| `#command`（`#cmd`） | 继承 `Command` 并实现 `async execute(...)`；或 `SimpleCommand` | 查看 / 启停 / 删除（**只能**由脚本创建，详见 [命令对象（Command）](../scripting/command.md)） |
| `#gmcp` | `@gmcp` 装饰器或 `GMCPTrigger` 构造器 | 查看 / 启停 / 删除（**只能**由脚本创建） |

- 两参数时若首参不是已有 id 且未写 `=` / `>`：`#watcher {pattern} {code}` 会明确报错「条件订阅无法从命令行创建」；`#command` / `#gmcp` 的同一写法当前**静默不创建**（不报错、也不新增对象）。单参数 `#watcher {pattern}` 仅按 id 过滤列表，不会创建对象。

## 5. 分组与全局开关

### 5.1 `#ignore`（`#ig`）

- 切换触发器的**全局**使能开关（每个会话独立保存状态）。
- 只影响触发器，不等于删除；重新执行 `#ig` 恢复。
- 底部状态栏的 `ignore` 按钮显示当前会话的该开关状态，单击也可切换；切换活动会话时状态栏会自动显示对应会话的值。

### 5.2 `#t+` / `#t-`

- `#t+ [>=]{组名}`：启用该组全部对象。省略前缀或写 `=` 仅当前组，`>组名` 同时作用于 `组名.*` 子组。
- `#t- [>=]{组名}`：禁用该组全部对象。注意实现与 `#t+` 不对称：**省略前缀**与 `>组名` 都会包含子组，只有显式 `=组名` 才仅当前组。
- `#t+` / `#t-` 等价于脚本 `session.enableGroup(group, enabled=..., subgroup=..., types=...)`，默认覆盖别名、触发器、命令、定时器、GMCP 触发器、Watcher 六类。
- 典型用法：某个大段文本需要临时打开一组子触发器时，在触发动作里 `#t+ score` 打开，收尾时 `#t- score` 关掉。

## 6. 相关脚本接口

- 对象点访问器：`session.tris` / `alis` / `cmds` / `timers` / `gmcp` / `wris`。
- 删除：`session.delObject(obj)` / `delObjects([...])` / `delAlias` / `delTrigger` / `delTimer` / `delCommand` / `delGMCP` / `delWatcher`。
- 构造参数与回调签名见 [对象与装饰器速查](../reference/objects-api.md)。

## 7. 待补充（需实测 / 核对）

- `#命令 {组名} del` 批量删除时的确认与结果反馈文案。
- 命令行创建对象后自动生成的 id 规则（是否需要写进文档）。
- `#gmcp` 列表输出格式。

## 8. 相关链接

- [命令总表](index.md)
- [对象与装饰器速查](../reference/objects-api.md)
- [匹配对象（脚本）](../scripting/match-objects.md)
- [命令对象（脚本）](../scripting/command.md)
