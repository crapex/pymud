# 脚本开发

> 用 Python 为 PyMUD 编写自动化：模块、对象、装饰器、变量、命令执行、异步等待、状态面板、插件与工程组织。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖
- 推荐学习路径
- 能力地图（按需求找入口）
- 本章页面导览与通用约定

## 2. 学习路径

1. **写出第一个脚本**：[模块与 IConfig](module-and-config.md) → [匹配对象](match-objects.md) → [装饰器](decorators.md)。
2. **会发命令、会等响应**：[执行 API](execution-api.md) → [异步与任务](async-and-tasks.md)。
3. **做一条自己的命令对象**：[命令对象（Command）](command.md)。
4. **用变量驱动状态**：[变量、展开与持久化](variables.md) → [条件订阅（Watcher）](watcher.md)。
5. **把状态展示出去**：[状态面板](status-panel.md) → [状态面板控件实战](status-panel-widgets.md) → [概览、广播、补全与日志](overview-and-broadcast.md)。
6. **扩展与落地**：[插件](plugins.md) → [工程组织](project-layout.md) → [实战示例清单](examples.md)。

```{tip}
第一次写脚本，先看 [模块与 IConfig](module-and-config.md) 和 [执行 API](execution-api.md) 两页，就能完成“收到提示 → 发命令 → 等结果 → 改变量”的最小闭环。
```

## 3. 能力地图

| 你想做的事 | 主要入口 | 详见 |
|---|---|---|
| 加载/重载/卸载脚本，托管对象与清理 | `IConfig`、`self.objs`、`#load/#reload/#unload` | [模块与 IConfig](module-and-config.md) |
| 监听服务器文本、用户输入、定时、GMCP | `Trigger` / `Alias` / `Timer` / `GMCPTrigger` / `Command` / `Watcher` 及 `Simple*` | [匹配对象](match-objects.md) |
| 用方法声明式创建对象 | `@alias` / `@trigger` / `@timer` / `@gmcp` / `@watcher` / `@exception` | [装饰器](decorators.md) |
| 发的命令直接走服务器，或经过别名/命令解析 | `writeline` / `exec_command` / `exec` / `exec_async` / `exec_command_async` | [执行 API](execution-api.md) |
| 发命令后等待某行响应 | `waitfor` / `wait_triggers` / `await tri.triggered()` / `await watcher` | [执行 API](execution-api.md)、[异步与任务](async-and-tasks.md) |
| 把“发命令 → 等响应 → 判定结果”封装成对象 | `Command` / `SimpleCommand` / `execute` / `session.cmds` | [命令对象（Command）](command.md) |
| 读写会话变量、全局变量、变量展开 | `session.vars`、`getVariable/setVariable`、`application.globals` | [变量、展开与持久化](variables.md) |
| 基于变量条件（而非逐行文本）触发 | `@watcher` / `Watcher` / `SimpleWatcher` / `session.watch` | [条件订阅（Watcher）](watcher.md) |
| 在终端下方显示状态面板 | `setStatusLayout` + `setStatusData` | [状态面板](status-panel.md) |
| 逐类控件怎么写（进度条 / 链接 / 列表 / 排版） | 八类 widget（含 panel 分栏）+ ANSI 旁路 + Text 对象 + 背景色 token | [状态面板控件实战](status-panel-widgets.md) |
| 会话概览、右侧面板消息、补全、日志 | `setOverview` / `broadcast` / `setCompletionPredictor` / `getLogger` | [概览、广播、补全与日志](overview-and-broadcast.md) |
| 应用级扩展（跨会话） | 启动目录 `plugins/` 下的插件文件与 `PLUGIN_*` 钩子 | [插件](plugins.md) |
| 组织多文件脚本工程 | 根入口脚本 + `script/` 包 + `commands/` / `jobs/` 分层 | [工程组织](project-layout.md) |
| 照场景抄改 | 连通性、登录、GMCP、战斗分组、定时、路径 Command、异步等待 | [实战示例清单](examples.md) |

## 4. 通用约定

- 脚本在服务端进程内运行，与后端共用同一个 asyncio 事件循环，可直接操作 `session` 对象。
- 本章公开 API 均可从 `pymud` 顶层导入（如 `from pymud import IConfig, Session, Trigger, alias, watcher, Below`）。
- 对象创建后**自动注册到会话**，无需调用 `add*`；移除用 `session.delObject(s)` 或各类型的 `del*` 方法。
- 以 `#` 开头的是**嵌入命令**（输入框或 `session.exec_command(...)` 均可执行），完整清单见 [命令参考](../commands/index.md)。
- 变量条件与组合条件的完整语义见 [条件速查](../reference/conditions.md)，常用会话接口见 [Session API 速查](../reference/session-api.md)。

## 5. 本章页面导览

- [模块与 IConfig](module-and-config.md)：模块放置、自动实例化、`objs` 托管与卸载约定。
- [匹配对象](match-objects.md)：六类对象及 `Simple*` 变体的构造、回调与分组管理。
- [装饰器](decorators.md)：六个装饰器的参数、叠加写法与等价对象。
- [执行 API](execution-api.md)：`writeline` / `exec*` / 等待函数的选择与常见误用。
- [命令对象（Command）](command.md)：继承 `Command` 自定义命令、`SimpleCommand`、调用方式与常见坑。
- [异步与任务](async-and-tasks.md)：事件循环、任务管理、超时取消与常见坑。
- [变量、展开与持久化](variables.md)：会话/全局变量、`%`/`@` 展开与保存边界。
- [条件订阅（Watcher）](watcher.md)：条件、策略、一次性等待与命中记录。
- [状态面板](status-panel.md)：layout/data 双生成器、widget 与校验降级。
- [状态面板控件实战](status-panel-widgets.md)：八类控件逐个怎么写、ANSI 旁路、Text 对象、panel 分栏与背景色、排错速查。
- [概览、广播、补全与日志](overview-and-broadcast.md)：`setOverview`、`broadcast`、`setCompletionPredictor`、`getLogger`。
- [插件](plugins.md)：目录、描述常量、生命周期钩子与管理命令。
- [工程组织](project-layout.md)：根入口脚本、包结构、命令/作业分层与依赖。
- [实战示例清单](examples.md)：七个常见场景的可复制改造要点。

```{toctree}
:maxdepth: 1

module-and-config
match-objects
decorators
execution-api
async-and-tasks
command
variables
watcher
status-panel
status-panel-widgets
overview-and-broadcast
plugins
project-layout
examples
```

## 6. 待补充（需实测 / 截图）
- 各页最小示例在真实 MUD 会话中的运行录像/截图（状态面板、概览、插件重载）。
- 不同 `client.seperator`、`var_eval` 取值下的展开边界实测。
