# PyMUD

Python 原生 MUD 客户端，**2027 版** —— FastAPI 后端 + Vue 3 前端的**前后端分离**架构。

会话状态完全脱离浏览器存在：前端可以全部断开，后端会话照常运行（后台挂机 / 跨设备继续）；
多个浏览器 / 多台设备可以同时连同一个后端，连接之间看到的内容是同步广播的。

## 当前版本

| 维度 | 版本 | 权威源 |
|---|---|---|
| 包版本 | `0.27.2` | [`pyproject.toml`](pyproject.toml) 的 `[project].version` |
| API 版本 | `0.52.0` | [`config/default.yaml`](src/pymud/_data/config/default.yaml) 的 `fastapi.api_version` |
| 发布日期 | `2027-01-01` | [`src/pymud/constants.py`](src/pymud/constants.py) 的 `PYMUD_APP_RELEASE_DATE` |
| 内联框架 | `app-framework 0.9.1` | 已随本包内联发布（`src/app_framework/`） |

> 本文档对应版本 `0.27.2`（稳定版）；安装预发布版本需带 `--pre`（pip）或 `--prerelease=allow`（uv）。
> PyPI 上不带预发布标记的旧稳定版可能仍为旧版终端客户端（0.22.x，对应本仓库 `main` 分支）。

## 特性

- **后端**：FastAPI 服务，独立进程长期运行；与 MUD 服务器维持 TCP 长连接，与浏览器维持 WebSocket 长连接
- **前端**：Vue 3 + Vite + TypeScript Web UI，编译产物随包分发，安装后开箱即用; 基于 libghostty-vt WASM 引擎 + Canvas2D 渲染层自研终端，随包字体仅保留后端内置 PymudMono SC（由后端托管下发），完整终端显示特性（闪烁、粗体、斜体）支持，复刻标准终端版PyMUD的分屏显示样式，彻底解决中文MUD中制表符等的对齐问题
- **多会话**：每个会话独立持久化，支持多标签页并行；会话状态不依赖浏览器连接
- **会话数据持久化（SQLite）**：每会话独立库 `{files_root_dir}/{persistence.dir}/{slug}.db`（默认 `userscripts/save/<会话名>.db`，旧目录布局自动迁移），保存 Trace、变量快照/变更日志与会话级 Logger 日志；支持重启变量自动加载、容量清理、`#persist on|off` 与会话级 `#log` 记录器
- **日志回放（`/replay`）**：只读回放持久化 Trace 与命名 Logger 日志，支持来源切换、筛选、搜索、原始视图、导出与 URL 状态复现
- **内置帮助站点（`/help`）**：已随包内置网页版帮助文档（安装启动 / 界面操作 / 脚本开发 / 命令参考 / API 速查 / 旧版迁移）
- **配置页（`/config`）**：按后端 schema 渲染全部配置项与终端主题、颜色选择器，修改即写回启动目录配置文件
- **在线文件与 SQLite 编辑（`/editor`）**：文件树浏览、语法高亮编辑与 SQLite 表浏览/编辑
- **终端能力**：多主题与 BLINK 显示形态、字体/字号、连续与上下分屏滚动、方向 Pad、键盘绑定、命令补全、多语言（`zh-CN` / `en-US`）
- **协议栈**：Telnet 基础、CHARSET、TTYPE/MTTS、NAWS、GMCP、MSDP、MSSP、MCCP2 / MCCP3、MXP 子集与 SOCKS5 代理
- **脚本机制**：纯 Python 用户脚本、触发器、别名、定时器、条件订阅（Watcher）与异步任务
- **系统服务**：`pymud service`（Linux systemd / macOS launchd）
- **版本更新检查**：配置页「关于」面板可检查 PyPI 新版本并给出对应版本页链接（不自动更新）

## 安装

需要 Python >= 3.10。当前目标版本为 `0.27.2`（稳定版）：

```bash
# 预发布版需要 --pre / --prerelease=allow；稳定版可省略该参数
# pip
pip install --pre pymud

# uv（推荐）
uv add --prerelease=allow pymud
```

若 PyPI 上该系列只有预发布版本，不带 `--pre` / `--prerelease=allow` 时可能装到旧版终端客户端 `0.22.x`。

**可选功能 · 标准 MCP 接口**：默认不安装 `mcp` 依赖；需要时安装额外组并设置 `mcp.enabled: true`：

```bash
pip install "pymud[mcp]"       # 预发布版同样按需加 --pre
uv add --prerelease=allow "pymud[mcp]"
```

## 使用

启动服务（默认监听 `0.0.0.0:8000`）：

```bash
pymud              # 或 uv run pymud / python -m pymud
```

浏览器打开 <http://127.0.0.1:8000> 即可使用；帮助站点在 <http://127.0.0.1:8000/help/>。

> 首次启动会自动创建默认管理员账号 **`admin` / `admin123`**，登录后请立即修改密码。

常用参数：

| 参数 | 说明 |
|---|---|
| `-s, --startup_dir DIR` | 指定启动目录（默认当前目录）；该目录下的 `pymud.yaml` 作为用户配置 |
| `--locale LOCALE` | 指定界面语言（`zh-CN` / `en-US`）；优先级高于 `PYMUD_LOCALE` 环境变量 |
| `-d, --debug` | 调试模式，日志等级降至最低 |
| `-l, --logfile FILE` | 调试日志文件（默认 `pymud.log`） |
| `-a, --appendmode` | 日志文件以追加模式写入（默认开启，保留兼容） |
| `-h, --help` | 显示帮助信息 |

### 用户配置

在启动目录下放置 `pymud.yaml` 即可覆盖内置基线配置（按 `pymud.yaml` → `pymud.yml` → `pymud.cfg` → `pymud.json` 顺序查找，第一个命中即生效）。
内置基线配置位于包内 [`src/pymud/_data/config/default.yaml`](src/pymud/_data/config/default.yaml)。

- 用户配置与基线按**递归深合并**：dict 逐层递归，list / 标量整体替换。
- 服务器与框架配置（`host` / `port` / `jwt_secret` 等）写在 `fastapi:` 下；会话写在 `sessions:` 下。
- 配置页修改一项即写回启动目录的用户配置文件（保留注释与键序）。

### 用户脚本

用户脚本放在启动目录下（空目录骨架为 `userscripts/`），由脚本引擎加载执行；脚本可访问会话状态、发送命令、修改显示。
`plugins/` 下的插件会在启动时自动加载，`#load <模块名>` 可按 Python 导入名加载脚本模块或包。
语法与 API 详见运行后内置帮助站点 `/help/`。

### 作为系统服务运行

```bash
pymud service install      # 注册后端服务（systemd / launchd）
pymud service list         # 列出已注册服务
pymud service status       # 查看状态
pymud service enable       # 开机 / 登录自启
pymud service start        # 启动
pymud service restart      # 重启
pymud service stop         # 停止
pymud service uninstall    # 卸载
```

服务单元会写入当前虚拟环境解释器与启动目录；不同环境 / 启动目录可注册成不同服务，但监听地址与端口不允许冲突。

## 发布仓库结构

本仓库为**可独立构建的发布仓库**：`app_framework` 与 `pymud` 内联进同一个 wheel，安装时只需安装 `pymud` 一个包。

```
pymud/
├── pyproject.toml                  # 合并后的打包配置（框架依赖已内联）
├── README.md                       # 本文件（发布用）
├── LICENSE                         # MIT
├── THIRD_PARTY_NOTICES.md          # 第三方组件授权说明
├── .readthedocs.yaml               # ReadTheDocs 配置（从 docs/help/ 源码自动构建）
├── docs/
│   └── help/                       # Sphinx 帮助文档源码（面向使用者与脚本作者）
├── src/
│   ├── pymud/                      # pymud 后端包
│   │   └── _data/                  # 运行时资源（config / fonts / frontend-web/dist / 已构建 help）
│   └── app_framework/              # 内联随包发布的 app-framework 源码
├── frontend-web/                   # 前端源码与编译产物 dist/
├── spec/                           # 协议规范 / JSON Schema
└── userscripts/                    # 用户脚本目录空骨架
```

### 从发布仓库运行与构建

```bash
git clone -b 0.27.dev https://github.com/crapex/pymud.git
cd pymud
uv sync
uv run pymud

# 或构建 wheel
uv build --wheel
```

> 本发布仓库已包含前端产物与随包运行时所需的帮助站点（`src/pymud/_data/help/`），无需再运行 npm build 或 Sphinx；
> `docs/help/` 保留 Sphinx 帮助文档源码，供 GitHub / ReadTheDocs 自动构建。
> 开发用设计文档与测试不在本仓库内；用户文档源码见 `docs/help/`，安装后也可访问 `/help/`。
> 项目主页与问题反馈：<https://github.com/crapex/pymud>，PyPI 页面：<https://pypi.org/project/pymud/>。

## 许可

自 **0.27 版**起采用 **MIT License**（见 [`LICENSE`](LICENSE)）；0.27 之前的版本（含 0.22.x）按 GPL-3.0-or-later 发布。
随包分发的第三方组件（字体 OFL-1.1、Ghostty VT WASM MIT、Python / npm 依赖、帮助站点主题资产等）的授权清单见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

## 更新历史

> 以下内容来自帮助文档的更新记录；完整源码见 `docs/help/`（由 GitHub / ReadTheDocs 自动构建），安装后也可访问内置 `/help/`。

> 本页只记录**用户可见**的版本变更：新增功能、行为变化、破坏性变更与迁移提示。
> 适用版本：api_version 0.52.0 · 自 0.27 起

## 0.27.2（2027-01-01，相对 0.27.1）

- 配置页顶部新增「格式转换」入口：YAML（`pymud.yaml`）与 JSON（`pymud.cfg`）相互转换；目标文件名固定这两个（源文件兼容 `pymud.yml` / `pymud.json`），转换后所有配置值保持不变、原格式配置文件被移除，后续保存写入新文件（YAML 注释不保留）
- 状态面板协议升级 v2：新增 `panel` 分栏容器（横向 / 纵向、栏宽与最小宽、间距、分隔线、最多 4 层嵌套）；span 与 panel 支持两级主题背景色 token（`transparent` / `window` / `panel` / 16 个 `term-*`），文本 ANSI 旁路新增 16 色背景
- 底部状态栏新增 WebSocket 客户端连接数指标，悬停可查看各活跃连接详情（来源：本机 / 局域网 / 外网、IP、用户、连接时长与订阅会话）；新增只读接口 `GET /api/v1/pymud/connections` 与配置 `fastapi.trusted_proxies`（解析可信反代后的真实客户端地址）
- 状态栏 WebSocket 状态改为彩色指示灯：`open` 绿 `●` / `connecting` 黄 `●` / `closed` 红 `●`，其它状态灰色空心 `○`；完整档保留 `WS: ` 前缀，紧凑 / 极简档只显示灯（状态原文保留在悬停提示）
- 新增本机免密登录（默认关闭）：配置 `fastapi.local_login_enabled: true` 后，仅在 loopback 直连、Host/Origin 均为本机且无不可信转发头时，自动以默认账号登录；显式退出后当前标签页不再自动免密，刷新页面 / 新标签页可重新生效
- 新增标准 MCP 接口（Streamable HTTP `/mcp`，可选依赖 `pymud[mcp]`，默认关闭 / 默认只读）：支持会话状态与输出读取、历史事件检索、发送命令与脚本 / 对象管理；写类工具需白名单放行，可用命令黑名单正则拦截，并记录审计日志；详见 [MCP 接口](mcp.md)
- 广播（APP_MESSAGE）缓存增强并落库历史：无活跃连接时产生的广播进入未发送区（不按时间过期，可配条数上限），首次发送后按 TTL（默认 900 秒）保留供新连接补发；所有广播消息写入 `app.db` 历史表（默认保留 30 天），新增 `broadcast.*` 配置；右侧消息面板标题栏新增「历史」按钮查看该面板广播历史
- `/replay` 升级为统一日志中心：新增服务端日志与广播历史两类来源（连同事件回放、Logger 日志共四类）；主界面旧的服务端日志内嵌视图移除，菜单「系统 → 服务 → 服务端日志」改为新标签页打开 `/replay?src=logs`
- 广播历史支持查看、筛选（会话 / 面板下拉来自数据库 DISTINCT，另支持正文 / 时间范围）、按条件删除、清空与导出；正文保留换行并折行长 Base64，图片（含 Base64 data URL）内联显示并可点击原尺寸预览；只管理 `app.db` 历史，不影响内存广播缓存与新连接补发
- 四类来源统一导出入口，事件 / Logger 支持 ansi / txt / json，服务端日志与广播历史支持 json / txt
- `/replay` 工具条固定「来源（第一项）→ 回收全部数据库空间 → 来源专属控件」，切换来源时共同控件位置不变；会话下拉在 Logger 来源显示 Logger 日志条数（`logger_rows`）、事件回放显示 trace 条数；页头新增「回收全部数据库空间」，覆盖 app.db、独立日志库与全部会话库，逐库 checkpoint + VACUUM 并展示回收结果，单库失败不影响其他库
- 主页面概览表头最左侧新增折叠按钮（展开态 ▲ / 折叠态 ▼），折叠后只保留表头字段行，节省会话较多时的纵向空间；折叠状态随布局偏好保存
- 右侧消息面板每个面板标题栏新增会话筛选下拉菜单（全部会话 / 指定会话），历史弹窗也支持按会话筛选历史消息
- 字号范围扩展为 6–20px（默认 14）：「视图 → 字号」子菜单改为「减小字号 / 增大字号 / 字号设置…」，字号设置提供可加减步进输入框（回车 / 失焦提交，边界钳制，恢复默认 14）；快捷键 `Alt+=` / `Alt+-`（macOS 为 `Option`）
- 分屏比例快捷键改为 `Shift+↑`（上移）/ `Shift+↓`（下移），分屏展开时优先于命令行输入框
- 主界面 UI 字号设置 10px 下限（终端仍可降到 6）；分栏底部标签条文字与菜单栏同字号，高度与底部状态栏一致（默认 24px，最大 30px）；右侧栏活动条与折叠后宽度统一为状态栏高度
- 底部状态栏窄屏自动降级为完整 / 紧凑 / 极简三档，不再折行挤压（紧凑档简化为 `VEB` / `IG` / 时间等短文案与 WS 指示灯，极简档隐藏活动会话与退出按钮，退出移至「系统 → 账号」菜单）
- 系统菜单「重启服务器」：重启请求成功后先提示「服务端重启中，正在重连…」，待 WS 真正断开并重新连接成功时追加「服务端重启完成，重连成功」提示，随后自动消失
- 断线自动保存会话变量成功后，在终端输出 info 提示（包含保存到的会话库文件名）
- 修复命令解析失败（如输入含未配对引号的文本）时前端弹出 pydantic 校验错误且命令未发出的问题：现在改为输出普通告警并回退发送原样命令
- 状态栏「原样发送（verbatim）」开关状态改为落盘保存，重启后保持；WS 建连 / 重连时强制重新拉取配置，状态栏不再与后端实际状态漂移
- 修复无可见字符消息（如被过滤的 `session_view`）导致分屏上半屏锚点行出现空洞、分屏无法合并的问题

## 0.27.1（2026-12-27，相对 0.27.0）

- 修复分屏上半屏消息拼接问题
- 修复偶发的终端选区滞留问题
- 修复watcher跨会话误触发问题
- 增加overview/panel点击跳转时焦点切换命令行
- 增加移动端触屏单指滚动与长按选词交互功能

## 1. 本页覆盖

- 新版（0.27 / Web 架构）用户可见的主要变化
- 按 `api_version` 的破坏性变更索引
- 更早的终端版历史在哪看

## 2. 新版（Web 架构，0.27 系列）

相对旧版终端客户端（0.22.x）是一次架构重写，用户可见的主要变化：

- **前后端分离**：后端 FastAPI 服务长期运行，前端为浏览器 Web UI；关闭浏览器不影响会话，多设备/多浏览器同步。
- **会话数据持久化**：每会话独立 SQLite 库（`save/<会话名>.db`，根目录由 `persistence.dir` 决定；旧 `save/<会话名>/session.db` 自动迁移），支持 Trace 落库、变量快照/变更日志、按条件清理与自动加载。
- **会话级 Logger 日志**：`Logger` 改为会话级并写入本会话库 `logger_logs` 表（不再生成 `log/*.log`）；默认会话日志只作为 `trace_enabled` 开关，命名 Logger 支持 `a/w/n` 与 `-r`；回放页新增「Logger 日志」来源。详见 [日志与回放](docs/help/logging.md)。
- **随包字体精简**：发布版运行时只保留后端内置的 `PymudMono SC`（Regular / Bold / Italic 三个 face，OFL-1.1），由后端 `/fonts/default/*` 托管、前端 `@font-face` 引用；移除独立 Noto 字体与帮助站点 Roboto 网页字体。启动目录 `fonts/` 下的自定义字体仍可在「视图 → 字体」中选用（默认项固定写死为第一项）。
- **版本更新检查**：配置页「关于」面板可检查 PyPI 是否有新版本，并给出对应版本页链接（仅探查，不自动更新）。
- **内存监控调试**：新增进程级 `tracemalloc` 内存监控（`#mem` / `#memory`），支持占用排行、基线差异、状态、GC/对象统计、RSS 与单命令采样；可通过配置 `memory.enabled` 或启动参数 `pymud -m` 在启动时开启。详见 [内存监控调试](memory-monitor.md)。
- **内存监控输出视图化**：`#mem` 的报告改由 `session_view`（`memory_report`）在前端按终端列宽渲染，不再进入 TraceHistory、回放页或会话库，也不会挤占真实终端历史。
- **底部状态栏资源指标**：新增常驻进程级资源采样（每 5 秒 CPU / RSS，不开启 tracemalloc），新增全局 WS 帧 `mud.app.resource.usage` 广播给所有前端；底部状态栏以图标展示实时数据，顺序为 WebSocket 客户端连接数（只显示数字，缺数据为 `-`）→ CPU（由进程口径与逻辑核数折算并标明核数）→ 内存。
- **状态栏 `verbatim` / `ignore` 开关**：底部状态栏显示全局 `verbatim` 与当前会话 `ignore` 状态（布局顺序为 `verbatim` 在会话前、`ignore` 在会话后），单击即可切换；`ignore` 随活动会话切换重新显示对应会话的值，`#ignore` 命令与按钮状态同步。
- **`verbatim` 仅作用于命令行输入**：开启后命令行回车发送的内容（含所有 `#` 命令 / `%`、`@` 变量）原样透传到服务器，不再解析；菜单 / 方向 Pad / 快捷键 / 链接点击以及脚本发送不受影响。
- **状态栏文案与登录后端标识**：状态栏按钮文案改为「原样发送」「全局触发禁用」；「已登录」同时显示当前登录的后端地址（本地回环显示为「已登录 · 本地」，远程显示 `scheme://host:port`）。
- **`#message` 全局弹窗恢复**：`#message` / `#mess` 经全局 WS 帧 `mud.app.message.show` 向所有在线前端广播模态提示；非阻塞，不写终端 / TraceHistory / 持久化，无在线前端时不缓存不补发；各端按 `dialog_id` 去重、FIFO 串行展示并独立关闭。
- **日志回放页 `/replay`**：按终端格式只读回放持久化 Trace 与命名 Logger 日志，支持来源切换、筛选、搜索、分批滚动、导出与 URL 复现。
- **配置页 `/config`**：按 schema 反射渲染全部配置项，颜色选择器、主题控件、保存即落盘（保留注释与键序）。
- **在线文件与 SQLite 编辑 `/editor`**：文件树 + 在线编辑 + SQLite 表格浏览编辑（应用主库只读）。
- **服务端日志页**：查看 / 筛选 / 清理后端日志。
- **终端主题与 BLINK 样式**：9 套内置配色 + 自定义 16 色映射；BLINK 为真闪烁形态（`terminal.blink_mode` 可配 `inverse` / `hidden` / `background`），粗体 / 斜体显示形态可配。主题的背景与前景同时作用于主窗口界面（概览表、状态栏、右侧面板、菜单、命令行等）；上半屏历史窗与触发器预览也跟随主题，彩色文本用主题的 16 色板渲染，与终端观感一致；除脚本编辑器页（`/editor`）外，日志回放页、配置页与各类下拉 / 对话框都跟随主题的明暗切换。
- **终端分屏滚动**：连续滚动 / 分屏滚动两种模式；分屏上半屏按终端物理行窗口滚动（可切在单条消息中间，`session_view` 等超大载荷也能逐行查看，`PageUp/PageDown` 按上半屏可见行数 − 1 翻页并保留 1 行重叠）。
- **方向 Pad、键盘按键绑定**：方向罗盘悬浮窗；方向数据同时识别标准简称与全称（忽略大小写，统一按简称绘制），点击标准方向发送全称（如 `swu` → `southwestup`）；F 键与小键盘可绑定命令，小键盘可映射到方向 Pad。
- **条件订阅（Watcher）**：基于变量/条件驱动的新自动化能力（旧版没有）。
- **状态面板重做**：layout + data 双生成器（旧版 `status_maker` 不再存在）；新增会话概览、右侧面板、命令补全预测器。状态面板另支持 **ANSI 旁路**（文本里直接写颜色码，原样透传服务端带色原文，协议 v2 起支持 16 色前景与背景）、**Text 对象**（一段文字分段着色）、**`panel` 分栏容器**（协议 v2，最多 4 层嵌套）、**span / panel 两级背景 token**、进度条**数值写进条中间**（`valuePosition`）与**「字高倍数」条高**（`height`）。
- **GMCP / MSDP / MSSP 数据显示开关**，MUD 协议新增 MCCP2 / MCCP3 压缩支持。
- **`pymud service`**：把后端注册为系统服务（Linux systemd / macOS launchd）。
- **账号体系**：JWT 登录、默认管理员账号、自助注册开关、文件沙箱。
- **许可证变更**：自 0.27 版起授权由 GPL-3.0-or-later 变更为 **MIT License**（第三方组件清单见 `THIRD_PARTY_NOTICES.md`）。

## 3. 破坏性变更索引

按 `api_version` 汇总的用户可见破坏性变更（配置键变化、旧 API 移除、响应形状变化等）见
[破坏性变更](docs/help/migration/breaking-changes.md)；
从旧版终端客户端迁移的完整对照见 [从旧版迁移](docs/help/migration/from-0.22.md)。

## 4. 更早的终端版历史

旧版（0.22.x 及更早）的更新历史以旧文档站与仓库 release 记录为准，本页不重复收录。

## 5. 待补充（需实测 / 核对）

- 按日期整理的逐版本用户向更新条目（需要从内部变更台账筛选改写）。
- 每条的「升级影响」一句话说明。
