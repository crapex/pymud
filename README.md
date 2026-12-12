# PyMUD

Python 原生 MUD 客户端，**2027 版** —— FastAPI 后端 + Vue 3 前端的**前后端分离**架构。

会话状态完全脱离浏览器存在：前端可以全部断开，后端会话照常运行（后台挂机 / 跨设备继续）。

## 特性

- **后端**：FastAPI 服务，独立进程长期运行；与 MUD 服务器维持 TCP 长连接，与浏览器维持 WebSocket 长连接
- **前端**：Vue 3 + Vite 构建的 Web UI，编译产物随包分发，`pip install` 后开箱即用
- **多会话**：每个会话独立持久化，支持多标签页并行
- **世界菜单四级联动**：预置服务器组 → 角色 → 网络项（本地出口地址 / 代理服务器），点哪一级就用哪一级建会话；也可弹窗手动新建会话，能从预设服务器一键回填主机端口编码（选预设即统一改写会话名），编码/编码错误用下拉（Python 常用编码 + 标准错误处理方式）。菜单按「预设服务器 / 订阅会话」分组，会话列表不再单占顶级菜单
- **新建会话表单对齐**：标签文字一律右对齐、输入框左对齐；两两并排的一行里，左列输入框与单列输入框左边缘对齐、右列输入框与单列输入框右边缘对齐（统一标签宽度 + 不用行间距 + 输入框撑满，三者缺一即错位）
- **菜单分层清晰**：会话级动作归「会话」，全局显示开关归「视图 → 显示」（开启项打 √），账号与服务归「系统」分组；后端连接入口（未登录「连接到远程」/ 已登录「切换后端地址」）在账号组里，不在「世界」菜单
- **GMCP 信息可开关**：「视图 → 显示 → GMCP信息」控制后端推送的 GMCP 内容是否显示到终端（`client.gmcp_info`，默认开）；服务端日志页不再叠一条返回条，返回出口是顶栏菜单、筛选行按钮与 ESC
- **socks5 代理可用**：走 SOCKS5 代理建会话时握手、认证与目标连接全链路正常
- **脚本机制**：用户脚本为纯 Python 源码，可直接在会话中运行
- **自托管等宽字体**：内置中英文严格 2:1 等宽子集字体，保证终端列对齐不错位
- **统一鉴权**：JWT + 用户体系，文件沙箱受目录白名单约束
- **网页标题带版本**：标签页标题 = 大写应用名 + 后端版本号（`PYMUD - 0.27.dev+55`），多后端并行时一眼分清连的是哪个
- **在线文件编辑**：`/editor` 页面支持文件树浏览、CodeMirror 语法高亮编辑与文件锁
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

### 项目文档

| 文档 | 内容 |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | 顶层架构契约（会话生命周期、事件流管道、框架边界） |
| [`docs/watcher.md`](docs/watcher.md) | 变量事件总线：可观测变量 / 条件族 / 值历史 / 订阅与扩展方式 / 生命周期 |
| [`docs/sqlite-editor.md`](docs/sqlite-editor.md) | `/editor` 文件树过滤规则与 SQLite 在线编辑 API 契约 |
| [`docs/websocket-protocol.md`](docs/websocket-protocol.md) | WebSocket 帧协议 |
| [`docs/link-protocol.md`](docs/link-protocol.md) | 链接协议 |
| [`docs/status-panel.md`](docs/status-panel.md) | 状态面板协议 |
| [`docs/direction-pad.md`](docs/direction-pad.md) | 方向 Pad 悬浮窗 |

## 包结构

```
src/
├── pymud/            # 业务包
│   └── _data/        # 运行时资源（默认配置 / 字体说明 / 前端编译产物）
└── app_framework/    # 通用 FastAPI 服务框架（随本包一同分发）
```

`app_framework` 与 `pymud` 打进**同一个 wheel**，因此 `pip install pymud` 无需额外安装框架。

运行时资源解析顺序：环境变量 > 开发源码树 > 包内 `_data/`。

## 许可

GPL-3.0-or-later。详见 [LICENSE.txt](LICENSE.txt)。
