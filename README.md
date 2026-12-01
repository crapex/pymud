# PyMUD

Python 原生 MUD 客户端，**2027 版** —— FastAPI 后端 + Vue 3 前端的**前后端分离**架构。

会话状态完全脱离浏览器存在：前端可以全部断开，后端会话照常运行（后台挂机 / 跨设备继续）。

## 特性

- **后端**：FastAPI 服务，独立进程长期运行；与 MUD 服务器维持 TCP 长连接，与浏览器维持 WebSocket 长连接
- **前端**：Vue 3 + Vite 构建的 Web UI，编译产物随包分发，`pip install` 后开箱即用
- **多会话**：每个会话独立持久化，支持多标签页并行
- **脚本机制**：用户脚本为纯 Python 源码，可直接在会话中运行
- **自托管等宽字体**：内置中英文严格 2:1 等宽子集字体，保证终端列对齐不错位
- **统一鉴权**：JWT + 用户体系，文件沙箱受目录白名单约束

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
