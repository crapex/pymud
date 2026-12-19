# PyMUD

Python 原生 MUD 客户端，**2027 版** —— FastAPI 后端 + Vue 3 前端的**前后端分离**架构。

会话状态完全脱离浏览器存在：前端可以全部断开，后端会话照常运行（后台挂机 / 跨设备继续）。

## 特性

- **后端**：FastAPI 服务，独立进程长期运行；与 MUD 服务器维持 TCP 长连接，与浏览器维持 WebSocket 长连接
- **前端**：Vue 3 + Vite 构建的 Web UI，编译产物随包分发，`pip install` 后开箱即用
- **多会话**：每个会话独立持久化，支持多标签页并行
- **会话数据持久化（SQLite）**：每会话独立 `sessions/{slug}/session.db`（沙箱内，`/editor` 可看），落库 TraceHistory（默认关）、变量快照（默认开）与变量变更日志（默认关）；支持重启变量自动加载与 seq 续接、容量清理（行数 / 天数 / 字节）、`#persist on|off` 运行时开关，以及 `GET /api/v1/session/{name}/events` 按序号 / 时间窗 / kind / 全文检索分页回查与全量导出。详见 [docs/design/persistence.md](docs/design/persistence.md)
- **日志回放（`/replay`）**：独立路由页只读回放持久化 Trace，按终端实际格式渲染（字体/主题/宽字符对齐与实时终端同源）；支持 kind 筛选、每条记录行首时间戳前缀（毫秒/秒/关）、窗口内与全库搜索（文本 / ANSI 标记）、ESC 显形「原始视图」、行内触发标记（⚡ 随行滚动，悬停显示触发器详情）、跳 seq、导出 `.ansi` / `.txt` / `.json`，状态写入 URL 可分享复现。详见 [docs/design/replay.md](docs/design/replay.md)
- **世界菜单四级联动**：预置服务器组 → 角色 → 网络项（本地出口地址 / 代理服务器），点哪一级就用哪一级建会话；也可弹窗手动新建会话，能从预设服务器一键回填主机端口编码（选预设即统一改写会话名），编码/编码错误用下拉（Python 常用编码 + 标准错误处理方式）。菜单按「预设服务器 / 订阅会话」分组，会话列表不再单占顶级菜单
- **出口选择总开关**：`network.multiport` 决定世界菜单要不要展开「本地地址 / 代理服务器」三级项（关 = 菜单观感上少一层；列表照常下发，弹窗与后端 API 仍可选出口）
- **命令行可选出口**：`#session 名字 主机 端口 >>#1`（第 N 个本地 IP 预设，1 起）、`>>@代理预设`（按显示名）、`>>IP` / `>>socks5://…`（直写）——与 `#connect` 共用一套解析；选择串非法时报错并放弃建会话，不会静默连到默认出口
- **新建会话表单对齐**：标签文字一律右对齐、输入框左对齐；两两并排的一行里，左列输入框与单列输入框左边缘对齐、右列输入框与单列输入框右边缘对齐（统一标签宽度 + 不用行间距 + 输入框撑满，三者缺一即错位）
- **菜单分层清晰**：会话级动作归「会话」，全局显示开关归「视图 → 显示」（开启项打 √），账号与服务归「系统」分组；后端连接入口（未登录「连接到远程」/ 已登录「切换后端地址」）在账号组里，不在「世界」菜单
- **GMCP 信息可开关**：「视图 → 显示 → GMCP信息」控制后端推送的 GMCP 内容是否显示到终端（`client.gmcp_info`，默认开）；服务端日志页不再叠一条返回条，返回出口是顶栏菜单、筛选行按钮与 ESC
- **MSDP / MSSP 数据接入 Trace**：一条子协商 = 一个组合对象 = 一条 Trace（`server_msdp` / `server_mssp`），前端把整个组合对象转成 JSON 整块显示；「视图 → 显示 → MSDP信息 / MSSP信息」两个独立开关控制是否显示（`client.msdp_info` / `client.mssp_info`，默认开）
- **socks5 代理可用**：走 SOCKS5 代理建会话时握手、认证与目标连接全链路正常
- **脚本机制**：用户脚本为纯 Python 源码，可直接在会话中运行
- **自托管等宽字体**：内置中英文严格 2:1 等宽子集字体，保证终端列对齐不错位
- **统一鉴权**：JWT + 用户体系，文件沙箱受目录白名单约束
- **网页标题带版本**：标签页标题 = 大写应用名 + 后端版本号（如 `PYMUD - 0.27.dev+83`），多后端并行时一眼分清连的是哪个
- **在线文件编辑**：`/editor` 页面支持文件树浏览、CodeMirror 语法高亮编辑与文件锁
- **图形化配置页**：`/config` 页面按后端 schema 反射全部配置项并分类渲染，改一项即落盘到用户配置文件（保留注释与键序）；终端 ANSI 样式用**颜色选择器**（xterm 256 色调色板）而不是手敲转义码；「会话服务器」新增一项时 host / port 必填、其余留空即不写进配置文件（加载时用模型默认值）
- **SQLite 在线查看编辑**：沙箱内的 `.db` / `.sqlite` / `.sqlite3` 可在浏览器里浏览表结构、查看与修改数据（应用自身 `app.db` 强制只读）；支持服务端筛选（通配符 / 部分子串）、分页导航、列宽调整、批量删除与批量改字段、显式设为 NULL
- **通用二维表格**：表格 UI 与数据源解耦（`components/table/`），SQLite 之外的数据表只需写适配层即可复用筛选、分页、列宽拖动、批量操作与单元格编辑

## 安装

```bash
pip install pymud
```

## 使用

启动服务（默认监听 `0.0.0.0:8000`）：

```bash
pymud
```

浏览器打开 <http://127.0.0.1:8000> 即可使用。

常用参数：

| 参数 | 说明 |
|---|---|
| `-s, --startup_dir DIR` | 指定启动目录（默认当前目录）。该目录下的 `pymud.yaml` 作为用户配置 |
| `-d, --debug` | 调试模式，日志等级降至最低 |
| `-l, --logfile FILE` | 调试日志文件（默认 `pymud.log`） |

### 用户配置

在启动目录下放置 `pymud.yaml` 即可覆盖默认配置（支持 `pymud.yaml` / `pymud.yml` / `pymud.cfg` / `pymud.json`）。
未提供时使用包内置的默认配置。

### 用户脚本

用户脚本放在启动目录下，由脚本引擎加载执行；脚本可访问会话状态、发送命令、修改显示。

## 从源码开发

```bash
git clone https://gitea.crapex.cc/liuyang/pymud-pip.git
cd pymud-pip

# 后端
uv sync
uv run pymud

# 前端（另开终端，热更新）
cd frontend-web
npm install
npm run dev      # vite dev server，代理 /api /ws /fonts 到后端
```

前端构建产物输出到 `frontend-web/dist/`，构建时会随包一起分发。

帮助站点源码位于 `docs/help/`（Sphinx + MyST）。构建 wheel 时会自动执行 `sphinx-build -b dirhtml` 并把产物打包到 `pymud/_data/help`；已安装 wheel 可直接访问后端 `/help/`（无需源码目录与 Sphinx 运行时依赖）。

### 项目文档

#### 面向用户

| 文档 | 内容 |
|---|---|
| [`docs/design/embedded-commands.md`](docs/design/embedded-commands.md) | 嵌入命令（`#` 命令）全集与别名、参数与示例 |
| [`docs/design/frontend.md`](docs/design/frontend.md) | 前端总览：多栏工作区、标签拖拽、布局持久化与能力文档索引 |
| [`docs/design/terminal-split.md`](docs/design/terminal-split.md) | 终端上下分屏滚动（历史窗 / 滚轮分流 / 复制与字体同源） |
| [`docs/design/terminal-theme.md`](docs/design/terminal-theme.md) | 终端主题与 BLINK 显示样式（16 色调色板 / 预设与自定义 / SGR 5 映射方案 / 主窗体跟随主题的背景与前景，**已实施**） |
| [`docs/design/direction-pad.md`](docs/design/direction-pad.md) | 方向 Pad 悬浮窗 |
| [`docs/design/right-panel.md`](docs/design/right-panel.md) | 右侧面板广播（`app_message`）与离线缓冲 |
| [`docs/design/log-panel.md`](docs/design/log-panel.md) | 服务端日志页（筛选 / 删除 / 清空 / 回收 / 体积显示） |
| [`docs/design/replay.md`](docs/design/replay.md) | 日志回放（`/replay`）：渲染链 / 筛选 / 搜索 / 原始视图 / 导出 / 回放端点 |
| [`docs/design/overview-panel.md`](docs/design/overview-panel.md) | 会话概览表（`overview_maker`）协议规范 |
| [`docs/design/status-panel.md`](docs/design/status-panel.md) | 状态面板协议 |
| [`docs/design/protocol-support.md`](docs/design/protocol-support.md) | MUD 协议支持矩阵（Telnet / GMCP / MSDP / MCCP / MXP 等） |

#### 面向开发

| 文档 | 内容 |
|---|---|
| [`docs/design/architecture.md`](docs/design/architecture.md) | 顶层架构契约（会话生命周期、事件流管道、持久化、REST/WS 边界、脚本加载） |
| [`docs/design/scripting-api.md`](docs/design/scripting-api.md) | 脚本作者 API（装饰器 / 对象 / `Session` 接口 / 插件 / 迁移） |
| [`docs/design/watcher.md`](docs/design/watcher.md) | 变量事件总线：可观测变量 / 条件族 / 值历史 / 订阅与扩展方式 / 生命周期 |
| [`docs/design/websocket-protocol.md`](docs/design/websocket-protocol.md) | WebSocket 帧协议（15 帧）与事件通道 |
| [`docs/design/link-protocol.md`](docs/design/link-protocol.md) | 链接协议（命令型 / URL 型链接与上行帧） |
| [`docs/design/persistence.md`](docs/design/persistence.md) | 会话数据持久化（每会话 `session.db`、Trace / 变量快照、回查端点） |
| [`docs/design/config-page-design.md`](docs/design/config-page-design.md) | 配置页设计与 API 契约（含「关于」面板、依赖清单） |
| [`docs/design/sqlite-editor.md`](docs/design/sqlite-editor.md) | `/editor` 文件树过滤规则与 SQLite 在线编辑 API 契约 |
| [`docs/design/service-cli.md`](docs/design/service-cli.md) | `pymud service` 系统服务命令行（systemd / launchd） |

#### 审查与归档

| 文档 | 内容 |
|---|---|
| [`docs/design/CHANGELOG.md`](docs/design/CHANGELOG.md) | 架构文档修订与 `api_version` 变更记录 |
| [`docs/design/doc-audit-2026-12-14.md`](docs/design/doc-audit-2026-12-14.md) | 2026-12-14 文档全面审查清单与整改执行记录 |

## 包结构

```
src/
└── pymud/            # 业务包（后端代码；运行时资源优先取源码树 config/、fonts/、frontend-web/dist/，安装后回落到包内 _data/）
```

`app_framework` 是**独立依赖包**（仓库内 `app-framework/` 以 path editable 方式引入，也可独立安装），不与 `pymud` 打进同一个 wheel。

运行时资源解析顺序：环境变量 > 开发源码树 > 包内 `_data/`。

## 许可

GPL-3.0-or-later。

## 更新历史

> 以下内容来自 `docs/help/changelog.md`（用户向更新记录）；完整帮助文档见发布包内 `help/`。

> 本页只记录**用户可见**的版本变更：新增功能、行为变化、破坏性变更与迁移提示。
> 适用版本：api_version 0.24.3 · 包 0.27.dev 系列

## 本页覆盖

- 新版（0.27.dev / Web 架构）用户可见的主要变化
- 按 `api_version` 的破坏性变更索引
- 更早的终端版历史在哪看

## 1. 新版（Web 架构，0.27.dev 系列）

相对旧版终端客户端（0.22.x）是一次架构重写，用户可见的主要变化：

- **前后端分离**：后端 FastAPI 服务长期运行，前端为浏览器 Web UI；关闭浏览器不影响会话，多设备/多浏览器同步。
- **会话数据持久化**：每会话独立 SQLite 库（`save/<会话名>/session.db`，根目录由 `persistence.dir` 决定），支持 Trace 落库、变量快照/变更日志、按条件清理与自动加载。
- **日志回放页 `/replay`**：按终端格式只读回放持久化 Trace，支持筛选、搜索、触发标记、导出与 URL 复现。
- **配置页 `/config`**：按 schema 反射渲染全部配置项，颜色选择器、主题控件、保存即落盘（保留注释与键序）。
- **在线文件与 SQLite 编辑 `/editor`**：文件树 + 在线编辑 + SQLite 表格浏览编辑（应用主库只读）。
- **服务端日志页**：查看 / 筛选 / 清理后端日志。
- **终端主题与 BLINK 样式**：9 套内置配色 + 自定义 16 色映射；BLINK 改写为可配置替代样式。主题的背景与前景同时作用于主窗口界面（概览表、状态栏、右侧面板、菜单、命令行等）；上半屏历史窗与触发器预览也跟随主题，彩色文本用主题的 16 色板渲染，与终端观感一致；除脚本编辑器页（`/editor`）外，日志回放页、配置页与各类下拉 / 对话框都跟随主题的明暗切换。
- **终端分屏滚动**：连续滚动 / 分屏滚动两种模式。
- **方向 Pad、键盘按键绑定**：方向罗盘悬浮窗；F 键与小键盘可绑定命令，小键盘可映射到方向 Pad。
- **条件订阅（Watcher）**：基于变量/条件驱动的新自动化能力（旧版没有）。
- **状态面板重做**：layout + data 双生成器（旧版 `status_maker` 不再存在）；新增会话概览、右侧面板、命令补全预测器。
- **GMCP / MSDP / MSSP 数据显示开关**，MUD 协议新增 MCCP2 / MCCP3 压缩支持。
- **`pymud service`**：把后端注册为系统服务（Linux systemd / macOS launchd）。
- **账号体系**：JWT 登录、默认管理员账号、自助注册开关、文件沙箱。

## 2. 破坏性变更索引

按 `api_version` 汇总的用户可见破坏性变更（配置键变化、旧 API 移除、响应形状变化等）见
[破坏性变更](help/migration/breaking-changes/index.html)；
从旧版终端客户端迁移的完整对照见 [从旧版迁移](help/migration/from-0.22/index.html)。

## 3. 更早的终端版历史

旧版（0.22.x 及更早）的更新历史以旧文档站与仓库 release 记录为准，本页不重复收录。

## 待补充（需实测 / 核对）

- 按日期整理的逐版本用户向更新条目（需要从内部变更台账筛选改写）。
- 每条的「升级影响」一句话说明。
