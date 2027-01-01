# PyMUD 帮助文档

PyMUD 是一个面向 MUD 的 Python 客户端（新版为 Web 架构：后端服务 + 浏览器前端）。
本帮助文档面向**使用者与脚本作者**，说明如何安装运行、操作 Web 界面、配置会话、编写与调试脚本，以及从旧版迁移。

> 适用版本：`api_version 0.47.0` · 自 0.27 起。
> 若你使用的是旧版终端客户端（0.22.x），请先看 [从旧版迁移](migration/from-0.22.md)。
> 许可证：自 0.27 版起为 MIT（旧版本为 GPL-3.0-or-later）。

## 1. 从哪里开始

- **第一次用 PyMUD** → [安装与启动](getting-started/install-and-run.md) → [首次登录](getting-started/first-login.md) → [基本使用](getting-started/basic-usage.md)
- **只想玩、暂时不写脚本** → [界面与操作](ui/workspace.md) 整章 + [配置页](ui/config-page.md) + [常见问题](faq.md)
- **要写脚本** → [第一个脚本](getting-started/first-script.md) → [脚本开发](scripting/index.md) → [命令参考](commands/index.md) / [API 速查](reference/session-api.md)
- **旧版用户迁到新版** → [从旧版迁移](migration/from-0.22.md) → [破坏性变更](migration/breaking-changes.md)
- **让 AI / 外部客户端接入** → [MCP 接口](mcp.md)

## 2. 文档约定

- 代码、命令、配置字段统一用等宽字体；`#` 开头的文本是**嵌入命令**（在输入框里执行），例如 `#load`、`#var`。
- 配置示例默认使用 YAML（`pymud.yaml`）。
- 标注「需重启」的配置项修改后需重启后端服务；标注「下次建会话」的在新建会话时生效。
- 标题编号：页面标题（一级标题）不编号；正文各节（二级标题）用 `1.` `2.` … 顺序编号，各小节（三级标题）用 `1.1` `1.2` … 编号并与所属二级标题一致；正文引用章节时使用对应编号。
- 术语不确定时查 [术语表](glossary.md)。

```{toctree}
:maxdepth: 2
:caption: 开始使用

getting-started/install-and-run
getting-started/first-login
getting-started/basic-usage
getting-started/settings
getting-started/first-script
```

```{toctree}
:maxdepth: 2
:caption: 界面与操作

ui/workspace
ui/world-menu-and-sessions
ui/terminal
ui/input-and-completion
ui/key-bindings
ui/direction-pad
ui/panels
ui/config-page
ui/editor-and-sqlite
ui/replay
ui/server-logs
```

```{toctree}
:maxdepth: 2
:caption: 日志与诊断

logging
memory-monitor
```

```{toctree}
:maxdepth: 2
:caption: 脚本开发

scripting/index
```

```{toctree}
:maxdepth: 2
:caption: 命令参考

commands/index
```

```{toctree}
:maxdepth: 2
:caption: API 速查

reference/session-api
reference/objects-api
reference/conditions
reference/events-and-callbacks
reference/status-panel-schema
reference/settings-schema
reference/error-codes
```

```{toctree}
:maxdepth: 2
:caption: MCP 接口

mcp
```

```{toctree}
:maxdepth: 2
:caption: 旧版迁移

migration/from-0.22
migration/breaking-changes
```

```{toctree}
:maxdepth: 1
:caption: 其他

faq
glossary
changelog
```
