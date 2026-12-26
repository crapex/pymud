# 安装与启动

PyMUD 新版采用 **前后端分离架构**：后端是一个长期运行的 FastAPI 服务，当前前端是浏览器里的 Web 界面。  
启动服务后，在浏览器中打开页面即可使用；会话运行在后端进程中，关闭浏览器不会中断已连接的会话。
可以在多个设备、多个浏览器中同时连接并打开一个后端，所有连接的前端其内容是同步广播生效的。

## 1. 环境要求

- Python >= 3.10
- 建议使用 [uv](https://docs.astral.sh/uv/) 管理 Python 版本、虚拟环境与依赖（也可使用 pip）

## 2. 安装

### 2.1 方式 A：使用 uv（推荐）

先安装 uv（参考官方文档：<https://docs.astral.sh/uv/>），然后在启动目录中初始化项目并添加依赖：

```bash
mkdir my-mud && cd my-mud
uv init          # 自动创建 pyproject.toml
uv add pymud     # 添加 PyMUD 依赖并创建 .venv
```

`uv init` 会生成默认的 `pyproject.toml`，`uv add pymud` 会自动创建 `.venv` 并安装依赖。  
如需手工调整配置，可参考下方的 [pyproject.toml 模板](#7-pyprojecttoml-模板uv)。

后续需要添加脚本用到的第三方库时：

```bash
uv add <package-name>
```

### 2.2 方式 B：使用 pip

建议在虚拟环境中安装：

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install pymud
```

## 3. 启动服务

在启动目录中执行（默认监听 `0.0.0.0:8000`）：

```bash
pymud
```

使用 uv 时：

```bash
uv run pymud
```

也可以用模块方式启动（效果相同）：

```bash
python -m pymud
```

启动成功后，在浏览器打开：

<http://127.0.0.1:8000>

> 如果在当前目录下运行，PyMUD 会直接使用当前目录作为启动目录，无需指定 `-s .`。只有需要使用其他目录作为启动目录时，才需要通过 `-s` 指定。

```{note}
首次启动会自动创建默认管理员账号 **`admin` / `admin123`**，打开页面后需要先用它登录。
登录后请立即修改密码，详见 [首次登录](first-login.md)。
```

## 4. 命令行参数

`pymud` 直接运行时支持以下参数：

| 参数 | 说明 | 默认值 |
|---|---|---|
| `-s, --startup_dir DIR` | 指定**启动目录**（见下文）。 | 当前目录 `.` |
| `--locale LOCALE` | 指定命令行显示语言（如 `zh-CN`、`en-US`）。 | 自动检测 |
| `-m, --memory` | 本次启动强制开启进程级内存监控（tracemalloc），覆盖配置 `memory.enabled` 的值。 | 关闭 |
| `-d, --debug` | 调试模式（当前仅解析参数，未参与运行时日志配置，兼容保留）。 | 关闭 |
| `-l, --logfile FILE` | 日志文件名（当前仅解析参数，未参与运行时日志配置，兼容保留）。 | `pymud.log` |
| `-a, --appendmode` | 日志追加模式（当前仅解析参数，未参与运行时日志配置，兼容保留）。 | 开启 |
| `-h, --help` | 显示帮助信息。 | - |

示例：

```bash
# 在当前目录启动
pymud

# 指定其他启动目录
pymud -s /path/to/my-mud
```

> 说明：后台日志由配置（如 `fastapi.log_db_enabled` / `log_enabled` / `log_retention_days`）控制，写入 `fastapi.db_url` 指向的 `app.db`（默认位于 `fastapi.files_root_dir`，自动创建；不写 `-l` 指定的文件），可在 Web 界面的「服务端日志」页查看。

## 5. 启动目录与目录结构

**启动目录**是 PyMUD 运行时的工作目录（`-s/--startup_dir` 指定；不指定则为执行命令时的当前目录）。  
程序启动时会将启动目录加入模块搜索路径（`sys.path`）并切换到该目录，因此**配置、脚本、插件等都以启动目录为基准**。

推荐按用途组织启动目录，例如：

```text
my-mud/                  # 启动目录
├── pyproject.toml       # 项目依赖配置（uv 管理）
├── pymud.yaml           # 用户配置文件（可选）
├── my.py                # 根入口脚本（可选，自动加载 script/ 下的脚本）
├── script/              # 你的脚本模块/包（示例名称，可自定）
│   ├── __init__.py
│   └── myscript.py
├── plugins/             # 插件目录（可选）
│   └── myplugin.py
├── fonts/               # 本地字体目录（可选）
├── save/                # 会话数据库目录（默认位置，自动创建）
└── app.db               # 应用数据库（自动创建）
```

各目录/文件的说明：

| 路径 | 作用 |
|---|---|
| `pyproject.toml` | 项目依赖配置文件。推荐用 uv 管理依赖；可由 `uv init` 创建，参考模板见下文。 |
| `pymud.yaml`（或 `.yml` / `.cfg` / `.json`） | 用户配置文件。启动时按 `pymud.yaml` → `pymud.yml` → `pymud.cfg` → `pymud.json` 的顺序查找，第一个命中即生效；都不存在时使用内置默认配置，在前端设置界面修改保存配置时默认写入 `pymud.yaml`。 |
| `my.py` | 根入口脚本（可选）。用于集中加载 `script/` 下的脚本模块，示例见下文。 |
| `script/`（或其他 `.py`/包） | 你的脚本代码。启动目录已在模块搜索路径中，可放单文件模块（如 `myscript.py`）或包（如 `script/`），用 `#load` 按 Python 导入名加载（如 `#load myscript`、`#load script.myscript`）；也可在配置中绑定角色自动加载。 |
| `plugins/` | 插件目录。PyMUD 启动时会加载启动目录下 `plugins/` 中的 `.py` 插件（同时也会加载包内自带插件）。 |
| `fonts/` | 本地字体目录。放在启动目录下的字体可作为 Web 终端的本地可选字体使用；默认字体 `PymudMono SC` 由后端内置。 |
| `save/` | **会话数据库目录**（默认位置，由配置 `persistence.dir` 决定，默认 `save`；相对路径相对 `fastapi.files_root_dir`，也可写绝对路径）：每个会话一个 SQLite 库 `save/<会话名>.db`（旧 `save/<会话名>/session.db` 自动迁移），保存 Trace 事件、变量快照、变量变更日志与命名 Logger 日志（`logger_logs` 表）。所有持久化统一在此库中；旧版 `.mud` pickle 存档不再写入也不会自动加载，详见 [从旧版迁移](../migration/from-0.22.md)。 |
| `app.db` | 应用数据库文件（SQLite，自动创建于 `fastapi.files_root_dir`）。用于保存应用运行数据（用户账号、配置、日志等）。 |

> 路径前提：`fastapi.files_root_dir` 在启动目录命中用户配置文件（`pymud.yaml` 等）时取启动目录；否则取程序侧 `userscripts_dir()`。因此没有用户配置文件的启动目录里，`app.db` 与 `save/` 不一定落在启动目录。

> `script/` 只是推荐的脚本组织方式，目录名可按自己的项目习惯调整；只要模块能被 Python 按导入名找到即可。

## 6. 根入口脚本示例（自动加载 script 目录）

可以在启动目录放一个“根入口脚本”（例如 `my.py`），由它自动发现并加载 `script/` 目录下的全部脚本模块。这样新增脚本文件后，只需重新加载入口脚本即可生效。写法参考如下（风格与实战脚本一致）：

```python
# my.py（放在启动目录，作为根入口脚本）
import os
from pymud import Session

# 有依赖顺序要求的模块写在这里（Python 导入名，不带 .py）
MODS: list[str] = [
    # "script.common",
]


def _discover(script_dir: str, base_dir: str) -> list[str]:
    """扫描 script/ 目录下的全部 .py 模块（含子目录），返回 Python 导入名。"""
    mods = []
    for root, dirs, files in os.walk(script_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith("__"))  # 跳过 __pycache__ 等
        for name in sorted(files):
            if name.endswith(".py") and not name.startswith("__"):
                path = os.path.join(root, name)
                mod = os.path.relpath(path, base_dir)[:-3].replace(os.sep, ".")
                mods.append(mod)
    return mods


class Configuration:
    """根加载器：只负责加载 / 重载 / 卸载 script/ 下的模块。

    说明：模块里名为 Configuration 的类（或继承 IConfig 的类）会在模块加载时被自动实例化，
    并收到 (session, reload=...) 两个参数；卸载时若存在 __unload__ 会被调用。
    """

    def __init__(self, session: Session, *args, **kwargs):
        self.session = session
        base_dir = os.path.dirname(os.path.abspath(__file__))
        self.mods = list(MODS) + [
            m for m in _discover(os.path.join(base_dir, "script"), base_dir) if m not in MODS
        ]
        self.session.load_module(self.mods)
        if kwargs.get("reload", False):
            self.session.reload_module(self.mods)

    def __unload__(self):
        # 按加载的相反顺序卸载
        for mod in reversed(self.mods):
            self.session.unload_module(mod)
```

使用方式：

- 将该文件放在启动目录（与 `script/` 同级），在会话中执行 `#load my` 加载。
- 也可在 `pymud.yaml` 中将其配置为角色的自动加载脚本。
- 模块之间有依赖顺序时，在自动扫描前手动 `mods.append(...)` 需要优先加载的模块。
- 若把它写成 `IConfig` 子类，必须在 `__init__` 里调用 `super().__init__(session, *args, **kwargs)`、在 `__unload__` 里调用 `super().__unload__()`，否则装饰器对象不会创建 / 清理；详见 [模块与 IConfig](../scripting/module-and-config.md)。

## 7. pyproject.toml 模板（uv）

使用 `uv init` 会自动创建 `pyproject.toml`；如需手工创建或调整，可参考下面的最小模板（`my-mud` 名称可按需修改）：

```toml
[project]
name = "my-mud"
version = "0.1.0"
description = "My PyMUD scripts"
requires-python = ">=3.10"
dependencies = [
    "pymud",
]

[tool.uv]
# 启动目录是脚本工作区，不作为 Python 包构建
package = false
```

说明：

- `dependencies` 中至少包含 `pymud`；也可以通过 `uv add pymud` 自动写入。
- 脚本需要的其他库同样用 `uv add <package-name>` 添加。
- `tool.uv.package = false` 表示该目录只是脚本/配置工作区，不需要按 Python 包构建安装。
- 如需使用国内镜像源，可按需添加索引配置（示例）：

```toml
[[tool.uv.index]]
name = "aliyun"
url = "https://mirrors.aliyun.com/pypi/simple/"
default = true
```

## 8. 访问 Web 界面

服务启动后，用浏览器访问监听地址（默认本机为 <http://127.0.0.1:8000>）。

- 默认监听地址为 `0.0.0.0`、端口为 `8000`（可在配置中调整；修改监听地址/端口需重启服务生效）。
- 若在远程机器上运行，请将地址换成该机器的 IP/域名，并确保端口可访问。
- 如果要配置使用反向代理，请务必在反向代理中打开对websocket的代理支持。

## 9. 作为系统服务运行（可选）

PyMUD 提供 `service` 子命令，可将后端注册为系统服务（Linux 使用 systemd，macOS 使用 launchd）。服务单元中会写入当前虚拟环境的 Python 解释器与启动目录（`-s`），因此不同 venv / 启动目录可以注册为不同服务，但监听地址与端口不能冲突。

查看帮助：

```bash
pymud service --help
pymud service <子命令> --help
```

### 9.1 安装服务：`pymud service install`

```bash
uv run pymud service install
```

安装时的行为（按当前实现）：

- **作用域（scope）**：root 用户默认安装为系统服务（`system`），并会提示确认；普通用户安装为用户服务（`user`）。也可用 `--scope system|user` 指定。
- **虚拟环境（venv）**：自动检测当前 venv 并确认；也可用 `--venv DIR` 指定。服务将使用该 venv 内的 Python 运行。
- **启动目录（startup-dir）**：默认取当前启动参数对应目录，可交互确认；也可用 `--startup-dir DIR` 指定。
- **监听地址/端口**：从启动目录的配置中读取并展示；若与已注册服务冲突会提示，端口已被占用也会给出提示。
- **服务名**：默认 `pymud`。若同名服务已存在，可选择“新建（自动生成不冲突名称，如 `pymud-<目录名>`）/ 替换 / 忽略”；也可用 `--name` 指定名称。
- **注册后动作**：安装完成后可选择是否 `enable`（开机/登录自启）和 `start`（立即启动）。交互模式下会询问；非交互/脚本模式可配合 `--yes` 自动确认。
- **用户服务 linger**：安装为用户服务后会提示 linger 状态；若未开启，会给出手动开启命令（如 `sudo loginctl enable-linger <user>`），以便未登录时服务也能自动运行（该操作需要管理员权限，程序不会代为执行）。

常用参数：

| 参数 | 说明 |
|---|---|
| `--name NAME` | 指定服务名 |
| `--venv DIR` | 指定服务使用的虚拟环境目录 |
| `--startup-dir DIR` | 指定服务启动目录（对应运行时 `-s`） |
| `--scope system|user` | 指定安装范围（系统服务 / 用户服务） |
| `--yes` | 非交互模式下自动确认（覆盖同名服务、启用并启动等） |

### 9.2 查看服务：`pymud service list` / `status`

```bash
pymud service list
pymud service status
```

列出已注册的 PyMUD 服务及其名称、作用域、启用/运行状态、PID、监听地址和启动目录等信息。可用 `--name NAME` 过滤指定服务。

### 9.3 启停与启用：`start` / `stop` / `restart` / `enable` / `disable`

```bash
pymud service start
pymud service stop
pymud service restart
pymud service enable    # 设为开机/登录自启
pymud service disable   # 取消自启
```

- 仅有一个已注册服务时会直接操作该服务。
- 有多个服务时，在交互终端中会列出并提示选择；非交互环境需要用 `--name NAME` 指定目标服务。

### 9.4 卸载服务：`pymud service uninstall`

```bash
pymud service uninstall
```

卸载时会列出/选择目标服务并确认：先停止服务，再删除服务定义并重载服务管理器。可用 `--name NAME` 指定服务，`--yes` 跳过确认（适合脚本）。

## 10. 下一步

- [首次登录](first-login.md)：默认账号、修改密码、关闭自助注册
- [基本使用](basic-usage.md)：创建/连接会话与常用界面操作
- [第一个脚本](first-script.md)：放置并加载你的第一个脚本
- [配置（pymud.yaml）](settings.md)：会话、角色与常用配置项
