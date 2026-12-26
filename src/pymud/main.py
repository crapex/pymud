"""pymud 的主函数入口。

命令结构::

    pymud [全局选项] service <子命令> [子选项]

``service`` 子命令把 pymud 后端注册为系统服务并管理其生命周期：

============  ====================================================
平台           服务管理机制
============  ====================================================
Linux         systemd（系统级 ``/etc/systemd/system``；用户级
              ``~/.config/systemd/user``）
macOS         launchd（系统级 ``/Library/LaunchDaemons``；用户级
              ``~/Library/LaunchAgents``）
其它          明确提示「不支持」（方案见 ``docs/design/service-cli.md``）
============  ====================================================

设计要点：

- **后端抽象**（:class:`ServiceBackend`）：平台差异全部收敛到后端里，
  上层的交互流程（装什么、装到哪、装几个）与平台无关。
- **交互文案全部经 ``t()``**：locale 由 :func:`resolve_locale` 决定，
  优先级为 ``--locale`` > ``PYMUD_LOCALE`` > 启动目录配置 ``language``
  > 系统 ``LANG`` > ``zh-CN``。
- **venv 与启动目录**：单元文件里写死 venv 里的解释器与 ``-s`` 启动目录；
  不同的 venv / 启动目录可以注册成不同名字的多个服务，但监听地址与端口
  不允许互相冲突（:func:`ports_conflict`）。
"""
from __future__ import annotations

import getpass
import os
import re
import shutil
import subprocess
import sys
from argparse import SUPPRESS, ArgumentParser, Namespace
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from app_framework.core.server import Server
from pymud.app import create_app
from pymud.i18n import register_python_language, t
from pymud.paths import config_dir


# ── 常量 ──────────────────────────────────────────────────────────────────

#: 服务名前缀（多服务时形如 ``pymud`` / ``pymud-<目录名>``）。
SERVICE_NAME_PREFIX = "pymud"

#: 启动目录下的用户配置文件名（与 ``create_app`` 的 VALID_CONFIGS 保持一致）。
VALID_USER_CONFIGS = ("pymud.yaml", "pymud.yml", "pymud.cfg", "pymud.json")

#: 当前 CLI 使用的语言（由 :func:`resolve_locale` 决定）。
#:
#: ⚠ ``t()`` 的 locale 一律**按位置传**（第一个实参给消息键、第二个给 locale），
#: 不要改成 ``locale=_LOCALE`` —— 覆盖率测试 ``tests/test_i18n_coverage.py`` 会把调用点的
#: 关键字实参当成消息占位符名，与它自己传的 ``locale=`` 撞车（got multiple values）。
_LOCALE = "zh-CN"

#: 单元文件里回写元数据的注释前缀（``# X-Pymud-Host: 0.0.0.0``）。
_META_RE = re.compile(r"^\s*#\s*X-Pymud-([A-Za-z]+)\s*:\s*(.*)$", re.MULTILINE)


def _meta_key(raw: str) -> str:
    """元数据键归一：``StartupDir`` → ``startup_dir``。"""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", raw).lower()

#: 监听地址里的通配符（与任意具体地址都冲突）。
_WILDCARD_HOSTS = {"", "*", "0.0.0.0", "::", "[::]"}

_I18N_READY = False


# ── i18n / locale ─────────────────────────────────────────────────────────


def _ensure_i18n() -> None:
    """确保 pymud 的文案包已注册（首次调用 ``t()`` 之前必须执行一次）。"""
    global _I18N_READY
    if not _I18N_READY:
        register_python_language()
        _I18N_READY = True


def normalize_locale(raw: str) -> str:
    """把 ``zh_CN.UTF-8`` 之类的系统 locale 归一为 ``zh-CN``。

    ``C`` / ``POSIX`` 表示「未设置语言」，返回空串（由调用方回退）。
    """
    if not raw:
        return ""
    text = raw.strip().split(".")[0].split("@")[0]
    if not text or text.upper() in {"C", "POSIX"}:
        return ""
    return text.replace("_", "-")


def _system_locale() -> str:
    """系统环境变量里的语言（``LC_ALL`` > ``LC_MESSAGES`` > ``LANG``）。"""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        normalized = normalize_locale(os.environ.get(var, ""))
        if normalized:
            return normalized
    return ""


def _default_config_path() -> Path:
    """基线配置文件路径（``config/default.yaml``）。"""
    return config_dir() / "default.yaml"


def _read_config_mapping(path: Path) -> dict[str, Any]:
    """读取一个配置文件为 dict（yaml / json）；读不到或格式不对时返回空 dict。"""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        if path.suffix.lower() in (".yaml", ".yml"):
            import yaml

            data = yaml.safe_load(raw) or {}
        else:
            import json

            data = json.loads(raw or "{}") or {}
    except Exception:  # noqa: BLE001 - 配置文件坏了不该让 CLI 崩掉
        return {}
    return data if isinstance(data, dict) else {}


def _config_locale(startup_dir: Optional[Path]) -> str:
    """从启动目录的用户配置（或基线配置）里读 ``language``。"""
    candidates: list[Path] = []
    if startup_dir is not None:
        candidates.extend(startup_dir / name for name in VALID_USER_CONFIGS)
    candidates.append(_default_config_path())
    for path in candidates:
        if not path.is_file():
            continue
        language = _read_config_mapping(path).get("language")
        if isinstance(language, str) and language.strip():
            return normalize_locale(language)
    return ""


def resolve_locale(explicit: Optional[str] = None, startup_dir: Optional[Path] = None) -> str:
    """决定当前 CLI 使用的语言。

    优先级：``--locale`` > ``PYMUD_LOCALE`` > 启动目录配置 ``language``
    > 系统 ``LANG`` > ``zh-CN``。
    """
    for candidate in (
        explicit,
        os.environ.get("PYMUD_LOCALE", ""),
        _config_locale(startup_dir),
        _system_locale(),
    ):
        normalized = normalize_locale(candidate or "")
        if normalized:
            return normalized
    return "zh-CN"


# ── venv / 启动目录 / 监听地址 ────────────────────────────────────────────


def detect_venv_dir() -> Optional[Path]:
    """当前解释器所处的虚拟环境目录；不在 venv 中时返回 ``None``。"""
    prefix = Path(sys.prefix)
    base = Path(sys.base_prefix)
    if prefix != base:
        return prefix
    return None


def venv_python(venv_dir: Path) -> Path:
    """venv 里的 Python 解释器路径（POSIX 是 ``bin/python``，Windows 是 ``Scripts/python.exe``）。"""
    for rel in ("bin/python", "Scripts/python.exe"):
        candidate = venv_dir / rel
        if candidate.exists():
            return candidate
    return venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def read_endpoint(startup_dir: Path) -> tuple[str, int]:
    """读取启动目录下的监听地址与端口（用户配置覆盖基线配置）。"""
    from pymud.core.config_merge import deep_merge

    merged: dict[str, Any] = {}
    baseline = _read_config_mapping(_default_config_path())
    if baseline:
        merged = deep_merge(merged, baseline)
    for name in VALID_USER_CONFIGS:
        path = startup_dir / name
        if path.is_file():
            merged = deep_merge(merged, _read_config_mapping(path))
            break
    section = merged.get("fastapi")
    if not isinstance(section, dict):
        section = {}
    host = str(section.get("host") or "0.0.0.0")
    try:
        port = int(section.get("port") or 8000)
    except (TypeError, ValueError):
        port = 8000
    return host, port


def _normalize_host(host: str) -> str:
    """归一化监听地址（``localhost`` 与 ``127.0.0.1`` 视为同一个）。"""
    text = (host or "").strip().lower()
    if text == "localhost":
        return "127.0.0.1"
    return text


def ports_conflict(host_a: str, port_a: int, host_b: str, port_b: int) -> bool:
    """两个监听地址是否冲突：同端口且地址有交集。"""
    if int(port_a) != int(port_b):
        return False
    a = _normalize_host(host_a)
    b = _normalize_host(host_b)
    if a == b:
        return True
    return a in _WILDCARD_HOSTS or b in _WILDCARD_HOSTS


def _port_in_use(port: int) -> bool:
    """端口当前是否已被监听（用于提醒，不作为硬冲突）。"""
    try:
        import psutil
    except ImportError:  # pragma: no cover - psutil 是既有依赖
        return False
    try:
        for conn in psutil.net_connections(kind="inet"):
            laddr = getattr(conn, "laddr", None)
            if laddr and laddr.port == port and conn.status == "LISTEN":
                return True
    except Exception:  # noqa: BLE001 - 拿不到连接信息就不提醒
        return False
    return False


# ── 数据结构 ──────────────────────────────────────────────────────────────


@dataclass
class ServiceSpec:
    """注册一个服务所需的全部信息。"""

    name: str
    scope: str  # "system" | "user"
    venv_dir: Path
    startup_dir: Path
    host: str = "0.0.0.0"
    port: int = 8000


@dataclass
class ServiceInfo:
    """一个已注册服务的状态快照。"""

    name: str
    scope: str
    enabled: str = "unknown"
    active: str = "unknown"
    pid: Optional[int] = None
    venv: str = ""
    startup_dir: str = ""
    host: str = ""
    port: Optional[int] = None
    path: Optional[Path] = None


# ── 服务管理后端 ──────────────────────────────────────────────────────────


class ServiceBackend:
    """服务管理后端抽象。

    子类按平台实现；上层交互流程只依赖这里的接口，与平台无关。
    """

    key = "generic"
    label = "generic"

    def available(self) -> bool:
        """当前平台/环境是否支持该后端。"""
        return False

    def unit_dir(self, scope: str) -> Path:
        """单元文件所在目录（``scope`` 为 ``system`` 或 ``user``）。"""
        raise NotImplementedError

    def unit_suffix(self) -> str:
        """单元文件后缀。"""
        return ".service"

    def render(self, spec: ServiceSpec) -> str:
        """渲染单元文件内容。"""
        raise NotImplementedError

    def parse_meta(self, path: Path) -> dict[str, str]:
        """从单元文件回读 ``X-Pymud-*`` 元数据注释。"""
        meta: dict[str, str] = {}
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return meta
        for match in _META_RE.finditer(text):
            meta[_meta_key(match.group(1))] = match.group(2).strip()
        return meta

    def discover(self) -> list[Path]:
        """列出已注册的单元文件。"""
        raise NotImplementedError

    def service_name(self, path: Path) -> str:
        """从单元文件路径反推服务名。"""
        return path.name[: -len(self.unit_suffix())]

    def scope_of(self, path: Path) -> str:
        """从单元文件路径反推作用域。"""
        return "system" if path.parent == self.unit_dir("system") else "user"

    def install(self, spec: ServiceSpec) -> Path:
        """写入单元文件，返回其路径。"""
        path = self.unit_dir(spec.scope) / f"{spec.name}{self.unit_suffix()}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.render(spec), encoding="utf-8")
        return path

    def uninstall(self, path: Path) -> bool:
        """删除单元文件。"""
        try:
            path.unlink()
            return True
        except OSError:
            return False

    def query(self, name: str, scope: str) -> ServiceInfo:
        """查询服务状态。"""
        raise NotImplementedError

    def action(self, action: str, name: str, scope: str) -> tuple[bool, str]:
        """执行 enable/disable/start/stop/restart，返回 ``(成功?, 输出)``。"""
        raise NotImplementedError

    def reload(self, scope: str) -> None:
        """让服务管理器重新加载单元定义。

        只处理**实际涉及**的作用域：systemd 的系统级 ``daemon-reload`` 需要
        root 权限，普通用户执行会触发一次 polkit 授权尝试（systemd 还会去
        找 ``pkttyagent``），既无必要又会刷一屏报错。
        """
        return None


def _run_command(argv: Sequence[str], timeout: int = 30) -> tuple[int, str]:
    """执行一条外部命令，返回 ``(退出码, 合并输出)``。"""
    try:
        proc = subprocess.run(
            list(argv), capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    return proc.returncode, f"{proc.stdout or ''}{proc.stderr or ''}"


class SystemdBackend(ServiceBackend):
    """Linux：systemd。

    - 系统级：``/etc/systemd/system/<name>.service``（需要 root）
    - 用户级：``~/.config/systemd/user/<name>.service``
    """

    key = "systemd"
    label = "systemd"

    def available(self) -> bool:
        return sys.platform.startswith("linux") and shutil.which("systemctl") is not None

    def unit_dir(self, scope: str) -> Path:
        if scope == "system":
            return Path("/etc/systemd/system")
        return Path.home() / ".config" / "systemd" / "user"

    def render(self, spec: ServiceSpec) -> str:
        python = venv_python(spec.venv_dir)
        wanted = "multi-user.target" if spec.scope == "system" else "default.target"
        user_line = ""
        if spec.scope == "system":
            run_user = os.environ.get("SUDO_USER", "")
            if run_user and run_user != "root":
                user_line = f"User={run_user}\n"
        return (
            "# pymud 后端服务（由 `pymud service install` 生成）\n"
            f"# X-Pymud-Name: {spec.name}\n"
            f"# X-Pymud-Scope: {spec.scope}\n"
            f"# X-Pymud-Venv: {spec.venv_dir}\n"
            f"# X-Pymud-StartupDir: {spec.startup_dir}\n"
            f"# X-Pymud-Host: {spec.host}\n"
            f"# X-Pymud-Port: {spec.port}\n"
            "\n"
            "[Unit]\n"
            f"Description=pymud backend service ({spec.name})\n"
            "After=network-online.target\n"
            "Wants=network-online.target\n"
            "\n"
            "[Service]\n"
            "Type=simple\n"
            f"{user_line}"
            f"WorkingDirectory={spec.startup_dir}\n"
            "Environment=PYTHONUNBUFFERED=1\n"
            f"ExecStart={python} -m pymud -s {spec.startup_dir}\n"
            "Restart=on-failure\n"
            "RestartSec=5\n"
            "\n"
            "[Install]\n"
            f"WantedBy={wanted}\n"
        )

    def discover(self) -> list[Path]:
        found: list[Path] = []
        for scope in ("system", "user"):
            directory = self.unit_dir(scope)
            if not directory.is_dir():
                continue
            found.extend(sorted(directory.glob(f"{SERVICE_NAME_PREFIX}*.service")))
        return found

    def _run(self, argv: Sequence[str], scope: str) -> tuple[int, str]:
        cmd = ["systemctl"]
        if scope == "user":
            cmd.append("--user")
        cmd.extend(argv)
        return _run_command(cmd)

    def query(self, name: str, scope: str) -> ServiceInfo:
        unit = f"{name}.service"
        _code, out = self._run(
            [
                "show",
                unit,
                "-p",
                "LoadState",
                "-p",
                "ActiveState",
                "-p",
                "UnitFileState",
                "-p",
                "MainPID",
            ],
            scope,
        )
        props: dict[str, str] = {}
        for line in out.splitlines():
            key, sep, value = line.partition("=")
            if sep:
                props[key.strip()] = value.strip()
        path = self.unit_dir(scope) / unit
        meta = self.parse_meta(path)
        pid_text = props.get("MainPID", "0")
        pid = int(pid_text) if pid_text.isdigit() and int(pid_text) > 0 else None
        port_text = meta.get("port", "")
        return ServiceInfo(
            name=name,
            scope=scope,
            enabled=props.get("UnitFileState") or "unknown",
            active=props.get("ActiveState") or "unknown",
            pid=pid,
            venv=meta.get("venv", ""),
            startup_dir=meta.get("startup_dir", ""),
            host=meta.get("host", ""),
            port=int(port_text) if port_text.isdigit() else None,
            path=path,
        )

    def action(self, action: str, name: str, scope: str) -> tuple[bool, str]:
        code, out = self._run([action, f"{name}.service"], scope)
        return code == 0, out.strip()

    def reload(self, scope: str) -> None:
        self._run(["daemon-reload"], scope)


def launchd_label(name: str) -> str:
    """launchd 的 job 标签（``com.pymud.<name>``）。"""
    return f"com.pymud.{name}"


class LaunchdBackend(ServiceBackend):
    """macOS：launchd。

    - 系统级：``/Library/LaunchDaemons/<label>.plist``
    - 用户级：``~/Library/LaunchAgents/<label>.plist``

    launchd 没有 systemd 的 enable/disable 持久开关：``RunAtLoad`` 表达
    「装载即启动」，``KeepAlive`` 表达「异常退出后重启」，启停用
    ``launchctl bootstrap`` / ``kickstart`` / ``bootout``。
    """

    key = "launchd"
    label = "launchd"

    def available(self) -> bool:
        return sys.platform == "darwin" and shutil.which("launchctl") is not None

    def unit_dir(self, scope: str) -> Path:
        if scope == "system":
            return Path("/Library/LaunchDaemons")
        return Path.home() / "Library" / "LaunchAgents"

    def unit_suffix(self) -> str:
        return ".plist"

    def service_name(self, path: Path) -> str:
        stem = path.name[: -len(self.unit_suffix())]
        prefix = "com.pymud."
        return stem[len(prefix) :] if stem.startswith(prefix) else stem

    def render(self, spec: ServiceSpec) -> str:
        python = venv_python(spec.venv_dir)
        label = launchd_label(spec.name)
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
            '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            "<!-- pymud 后端服务（由 `pymud service install` 生成）\n"
            f"# X-Pymud-Name: {spec.name}\n"
            f"# X-Pymud-Scope: {spec.scope}\n"
            f"# X-Pymud-Venv: {spec.venv_dir}\n"
            f"# X-Pymud-StartupDir: {spec.startup_dir}\n"
            f"# X-Pymud-Host: {spec.host}\n"
            f"# X-Pymud-Port: {spec.port}\n"
            "-->\n"
            '<plist version="1.0">\n'
            "<dict>\n"
            "    <key>Label</key>\n"
            f"    <string>{label}</string>\n"
            "    <key>ProgramArguments</key>\n"
            "    <array>\n"
            f"        <string>{python}</string>\n"
            "        <string>-m</string>\n"
            "        <string>pymud</string>\n"
            "        <string>-s</string>\n"
            f"        <string>{spec.startup_dir}</string>\n"
            "    </array>\n"
            "    <key>WorkingDirectory</key>\n"
            f"    <string>{spec.startup_dir}</string>\n"
            "    <key>EnvironmentVariables</key>\n"
            "    <dict>\n"
            "        <key>PYTHONUNBUFFERED</key>\n"
            "        <string>1</string>\n"
            "    </dict>\n"
            "    <key>RunAtLoad</key>\n"
            "    <true/>\n"
            "    <key>KeepAlive</key>\n"
            "    <dict>\n"
            "        <key>SuccessfulExit</key>\n"
            "        <false/>\n"
            "    </dict>\n"
            "    <key>StandardOutPath</key>\n"
            f"    <string>{spec.startup_dir}/pymud.log</string>\n"
            "    <key>StandardErrorPath</key>\n"
            f"    <string>{spec.startup_dir}/pymud.error.log</string>\n"
            "</dict>\n"
            "</plist>\n"
        )

    def discover(self) -> list[Path]:
        found: list[Path] = []
        for scope in ("system", "user"):
            directory = self.unit_dir(scope)
            if not directory.is_dir():
                continue
            found.extend(sorted(directory.glob(f"com.pymud.*.plist")))
        return found

    @staticmethod
    def _domain(scope: str) -> str:
        """launchd 域：用户级用 ``gui/<uid>``，系统级用 ``system``。"""
        if scope == "system":
            return "system"
        try:
            return f"gui/{os.getuid()}"
        except AttributeError:  # pragma: no cover - 非 POSIX
            return "system"

    def _run(self, argv: Sequence[str]) -> tuple[int, str]:
        return _run_command(["launchctl", *argv])

    def query(self, name: str, scope: str) -> ServiceInfo:
        label = launchd_label(name)
        domain = self._domain(scope)
        path = self.unit_dir(scope) / f"{label}.plist"
        meta = self.parse_meta(path)
        _code, out = self._run(["print", f"{domain}/{label}"])
        state = ""
        pid: Optional[int] = None
        for line in out.splitlines():
            stripped = line.strip()
            if stripped.startswith("state ="):
                state = stripped.split("=", 1)[1].strip()
            elif stripped.startswith("pid ="):
                value = stripped.split("=", 1)[1].strip()
                if value.isdigit():
                    pid = int(value)
        active = "unknown"
        if state:
            active = "active" if state == "running" else "inactive"
        enabled = "unknown"
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            content = ""
        if content:
            enabled = "enabled" if "<key>RunAtLoad</key>" in content else "disabled"
        port_text = meta.get("port", "")
        return ServiceInfo(
            name=name,
            scope=scope,
            enabled=enabled,
            active=active,
            pid=pid,
            venv=meta.get("venv", ""),
            startup_dir=meta.get("startup_dir", ""),
            host=meta.get("host", ""),
            port=int(port_text) if port_text.isdigit() else None,
            path=path,
        )

    def action(self, action: str, name: str, scope: str) -> tuple[bool, str]:
        label = launchd_label(name)
        domain = self._domain(scope)
        target = f"{domain}/{label}"
        if action == "enable":
            return self._run(["enable", target])
        if action == "disable":
            return self._run(["disable", target])
        if action == "start":
            code, _out = self._run(["print", target])
            if code == 0:
                return self._run(["kickstart", "-k", target])
            plist = self.unit_dir(scope) / f"{label}.plist"
            return self._run(["bootstrap", domain, str(plist)])
        if action == "stop":
            return self._run(["kill", "SIGTERM", target])
        if action == "restart":
            return self._run(["kickstart", "-k", target])
        return False, f"unsupported action: {action}"


class UnsupportedBackend(ServiceBackend):
    """未实现平台的占位后端：所有操作都报「不支持」。"""

    key = "unsupported"
    label = "unsupported"

    def available(self) -> bool:
        return False


def select_backend(
    platform: Optional[str] = None,
    which: Optional[Callable[[str], Optional[str]]] = None,
) -> ServiceBackend:
    """按平台挑选服务管理后端。"""
    plat = platform if platform is not None else sys.platform
    lookup = which if which is not None else shutil.which
    if plat.startswith("linux") and lookup("systemctl"):
        return SystemdBackend()
    if plat == "darwin" and lookup("launchctl"):
        return LaunchdBackend()
    return UnsupportedBackend()


# ── 交互辅助 ──────────────────────────────────────────────────────────────


def _stdin_is_tty() -> bool:
    """stdin 是否是终端（决定能不能交互）。"""
    try:
        return bool(sys.stdin and sys.stdin.isatty())
    except Exception:  # noqa: BLE001 - 拿不到就当不能交互
        return False


def _ask(question: str, default: str = "") -> str:
    """交互式提问；直接回车采用默认值。"""
    suffix = f" [{default}]" if default else ""
    raw = input(f"{question}{suffix}: ")
    return raw.strip() or default


def _confirm(question: str, default: bool = False) -> bool:
    """交互式确认（y/N）。"""
    if default:
        hint = t("cli.confirm.yes_default", _LOCALE)
    else:
        hint = t("cli.confirm.no_default", _LOCALE)
    raw = input(f"{question} [{hint}]: ").strip().lower()
    if not raw:
        return default
    return raw in ("y", "yes", "是", "true", "1")


def _menu(title: str, options: Sequence[str]) -> int:
    """编号菜单；返回用户选择的序号（从 1 开始）。"""
    print(title)
    for index, option in enumerate(options, start=1):
        print(f"  {index}) {option}")
    while True:
        raw = _ask(t("cli.menu.choose", _LOCALE))
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return int(raw)
        print(t("cli.menu.invalid", _LOCALE))


def _scope_label(scope: str) -> str:
    """作用域的显示文案。"""
    if scope == "system":
        return t("cli.service.scope.system", _LOCALE)
    return t("cli.service.scope.user", _LOCALE)


def _state_label(value: str) -> str:
    """服务状态的显示文案。"""
    key = (value or "").strip().lower()
    if key == "enabled":
        return t("cli.service.state.enabled", _LOCALE)
    if key == "disabled":
        return t("cli.service.state.disabled", _LOCALE)
    if key == "static":
        return t("cli.service.state.static", _LOCALE)
    if key == "active":
        return t("cli.service.state.active", _LOCALE)
    if key == "inactive":
        return t("cli.service.state.inactive", _LOCALE)
    if key == "failed":
        return t("cli.service.state.failed", _LOCALE)
    return t("cli.service.state.unknown", _LOCALE)


def _print_table(rows: list[list[str]]) -> None:
    """按列宽对齐打印一张表。"""
    if not rows:
        return
    widths = [max(len(str(row[i])) for row in rows) for i in range(len(rows[0]))]
    for row in rows:
        cells = [str(cell).ljust(widths[i]) for i, cell in enumerate(row)]
        print("  ".join(cells).rstrip())


def _print_service_choices(backend: ServiceBackend, paths: Sequence[Path]) -> None:
    """打印可选服务清单（编号 + 名称 + 作用域）。"""
    for index, path in enumerate(paths, start=1):
        name = backend.service_name(path)
        scope = backend.scope_of(path)
        print(f"  {index}) {name} ({_scope_label(scope)})")


def _is_root() -> bool:
    """当前是否以 root 身份运行（``euid == 0``）。"""
    try:
        return os.geteuid() == 0
    except AttributeError:  # pragma: no cover - 非 POSIX 平台
        return False


def _service_run_user() -> str:
    """系统服务默认的运行账号（sudo 场景下用 ``SUDO_USER``）。"""
    return os.environ.get("SUDO_USER") or "root"


def _current_user() -> str:
    """当前用户名。"""
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001 - 拿不到就退化成环境变量
        return os.environ.get("USER") or "unknown"


# ── 安装流程 ──────────────────────────────────────────────────────────────


def _linger_state(user: Optional[str] = None) -> Optional[bool]:
    """检测用户的 linger 状态。

    返回 ``True``（已开启）/ ``False``（未开启）/ ``None``（探测不到）。
    只读调用，普通用户即可查询，且不涉及 polkit 授权。
    """
    target = user or _current_user()
    code, out = _run_command(["loginctl", "show-user", target, "-p", "Linger"])
    if code != 0:
        return None
    for line in out.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == "Linger":
            normalized = value.strip().lower()
            if normalized in ("yes", "true"):
                return True
            if normalized in ("no", "false"):
                return False
    return None


def _report_linger_state() -> None:
    """注册完成后汇报 linger 状态。

    linger 决定「未登录时用户服务会不会自动运行」。开启它需要管理员权限
    （``set-user-linger`` 要认证；本机没装 polkit 时连 ``set-self-linger``
    也会被拒），所以这里只提示手动执行，**不代为执行**。
    """
    user = _current_user()
    cmd = f"sudo loginctl enable-linger {user}"
    state = _linger_state(user)
    if state is True:
        print(t("cli.service.install.user.linger.enabled", _LOCALE))
        return
    if state is False:
        print(t("cli.service.install.user.linger.hint", _LOCALE, cmd=cmd))
        return
    print(t("cli.service.install.user.linger.unknown", _LOCALE, cmd=cmd))


def _resolve_scope(args: Namespace, interactive: bool) -> Optional[str]:
    """决定服务作用域：root → 系统服务，普通用户 → 用户服务。"""
    forced = getattr(args, "scope", "")
    if forced:
        return forced
    if _is_root():
        print(t("cli.service.install.root.detected", _LOCALE))
        print(
            t(
                "cli.service.install.root.warning",
                _LOCALE,
                user=_service_run_user(),
            )
        )
        if not interactive:
            return "system"
        if _confirm(t("cli.service.install.root.confirm", _LOCALE), default=True):
            return "system"
        print(t("cli.service.install.root.declined", _LOCALE))
        return None
    print(t("cli.service.install.user.scope", _LOCALE))
    return "user"


def _validate_venv(path: Path) -> bool:
    """目录是否像个 venv（含 Python 解释器）。"""
    return path.is_dir() and venv_python(path).exists()


def _resolve_venv(args: Namespace, interactive: bool) -> Optional[Path]:
    """确定服务使用的虚拟环境目录。"""
    forced = getattr(args, "venv", "")
    if forced:
        candidate = Path(forced).expanduser()
        if _validate_venv(candidate):
            return candidate.resolve()
        print(t("cli.service.install.venv.invalid", _LOCALE, path=candidate))
        return None
    detected = detect_venv_dir()
    if detected:
        print(t("cli.service.install.venv.detected", _LOCALE, path=detected))
        if not interactive or _confirm(
            t("cli.service.install.venv.confirm", _LOCALE), default=True
        ):
            return detected
    default = str(detected or (Path.cwd() / ".venv"))
    while True:
        raw = _ask(t("cli.service.install.venv.prompt", _LOCALE), default=default)
        candidate = Path(raw).expanduser()
        if _validate_venv(candidate):
            return candidate.resolve()
        print(t("cli.service.install.venv.invalid", _LOCALE, path=candidate))
        if not interactive:
            return None
        if not _confirm(t("cli.service.install.venv.retry", _LOCALE), default=True):
            return None


def _resolve_startup_dir(args: Namespace, interactive: bool) -> Optional[Path]:
    """确定服务的启动目录（对应运行时的 ``-s``）。"""
    forced = getattr(args, "service_startup_dir", "")
    default = Path(getattr(args, "startup_dir", ".") or ".").expanduser()
    if forced:
        candidate = Path(forced).expanduser()
        if candidate.is_dir():
            return candidate.resolve()
        print(t("cli.service.install.startup_dir.invalid", _LOCALE, path=candidate))
        return None
    if interactive:
        raw = _ask(
            t("cli.service.install.startup_dir.prompt", _LOCALE), default=str(default)
        )
        candidate = Path(raw).expanduser()
    else:
        candidate = default
    if not candidate.is_dir():
        print(t("cli.service.install.startup_dir.invalid", _LOCALE, path=candidate))
        return None
    if not any((candidate / name).is_file() for name in VALID_USER_CONFIGS):
        print(t("cli.service.install.startup_dir.no_config", _LOCALE))
    return candidate.resolve()


def _suggest_service_name(startup_dir: Path, taken: set[str]) -> str:
    """给新服务挑一个不冲突的名字：``pymud-<启动目录名>``。"""
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", startup_dir.name).strip("-") or "svc"
    candidate = f"{SERVICE_NAME_PREFIX}-{slug}"
    index = 2
    while candidate in taken:
        candidate = f"{SERVICE_NAME_PREFIX}-{slug}-{index}"
        index += 1
    return candidate


def _resolve_service_name(
    args: Namespace,
    backend: ServiceBackend,
    startup_dir: Path,
    interactive: bool,
    auto: bool,
) -> tuple[Optional[str], bool]:
    """确定服务名；已存在同名服务时交给用户选「新建 / 替换 / 忽略」。

    返回 ``(服务名, 是否替换)``；服务名为 ``None`` 表示放弃本次注册。
    """
    forced = getattr(args, "name", "")
    default_name = forced or SERVICE_NAME_PREFIX
    known = {backend.service_name(path) for path in backend.discover()}
    if default_name not in known:
        if known:
            print(t("cli.service.install.multi.hint", _LOCALE))
        return default_name, False
    print(t("cli.service.install.exists", _LOCALE, name=default_name))
    if not interactive:
        # 非交互：只有显式 --yes 才允许覆盖，否则宁可停下来问清楚。
        if auto:
            return default_name, True
        print(t("cli.service.install.exists.need_flag", _LOCALE, name=default_name))
        return None, False
    options = [
        t("cli.service.install.exists.option.create", _LOCALE),
        t("cli.service.install.exists.option.replace", _LOCALE),
        t("cli.service.install.exists.option.ignore", _LOCALE),
    ]
    choice = _menu(t("cli.service.install.exists.prompt", _LOCALE), options)
    if choice == 1:
        new_name = _suggest_service_name(startup_dir, known)
        print(t("cli.service.install.exists.auto_name", _LOCALE, name=new_name))
        return new_name, False
    if choice == 2:
        return default_name, True
    return None, False


def _detect_conflicts(
    backend: ServiceBackend, name: str, host: str, port: int
) -> list[str]:
    """检查新服务与已注册服务的监听地址是否冲突。"""
    messages: list[str] = []
    for path in backend.discover():
        other = backend.service_name(path)
        if other == name:
            continue
        meta = backend.parse_meta(path)
        other_host = meta.get("host", "")
        other_port = meta.get("port", "")
        if not other_host or not other_port.isdigit():
            continue
        if ports_conflict(host, port, other_host, int(other_port)):
            messages.append(
                t(
                    "cli.service.install.conflict.detected",
                    _LOCALE,
                    name=other,
                    host=other_host,
                    port=other_port,
                )
            )
    return messages


def _cmd_install(args: Namespace, backend: ServiceBackend) -> int:
    """``pymud service install``：交互式注册服务。"""
    auto = bool(getattr(args, "yes", False))
    interactive = _stdin_is_tty() and not auto

    scope = _resolve_scope(args, interactive)
    if scope is None:
        return 1
    venv_dir = _resolve_venv(args, interactive)
    if venv_dir is None:
        return 1
    startup_dir = _resolve_startup_dir(args, interactive)
    if startup_dir is None:
        return 1

    host, port = read_endpoint(startup_dir)
    print(t("cli.service.install.endpoint", _LOCALE, host=host, port=port))

    name, replace = _resolve_service_name(args, backend, startup_dir, interactive, auto)
    if name is None:
        print(t("cli.service.install.skip", _LOCALE))
        # 交互模式下是用户主动选的「忽略」→ 正常结束；
        # 非交互模式下是「同名服务 + 没给 --yes」→ 属于没办成，用退出码 1 表达。
        return 0 if interactive else 1

    conflicts = _detect_conflicts(backend, name, host, port)
    if conflicts:
        for message in conflicts:
            print(message)
        if not interactive:
            print(t("cli.service.install.conflict.abort", _LOCALE))
            return 1
        if not _confirm(t("cli.service.install.conflict.confirm", _LOCALE), default=False):
            return 1
    if _port_in_use(port):
        print(t("cli.service.install.conflict.port_busy", _LOCALE, port=port))

    if replace:
        # 覆盖前先停掉旧实例，避免新旧两个进程抢同一个端口。
        backend.action("stop", name, scope)

    spec = ServiceSpec(
        name=name,
        scope=scope,
        venv_dir=venv_dir,
        startup_dir=startup_dir,
        host=host,
        port=port,
    )
    try:
        path = backend.install(spec)
    except OSError as exc:
        print(t("cli.service.install.failed", _LOCALE, detail=str(exc)))
        return 1
    backend.reload(scope)
    print(
        t(
            "cli.service.install.done",
            _LOCALE,
            name=name,
            scope=_scope_label(scope),
        )
    )
    print(t("cli.service.install.done.file", _LOCALE, path=path))
    # 用户服务要靠 linger 才能「未登录也自动运行」——注册完成后再说。
    if scope == "user":
        _report_linger_state()

    if interactive:
        do_enable = _confirm(
            t("cli.service.install.enable.confirm", _LOCALE), default=True
        )
    else:
        do_enable = auto
    if do_enable:
        ok, detail = backend.action("enable", name, scope)
        if ok:
            print(t("cli.service.install.enable.done", _LOCALE, name=name))
        else:
            print(t("cli.service.action.failed", _LOCALE, detail=detail.strip()))

    if interactive:
        do_start = _confirm(
            t("cli.service.install.start.confirm", _LOCALE), default=True
        )
    else:
        do_start = auto
    if do_start:
        ok, detail = backend.action("start", name, scope)
        if ok:
            print(t("cli.service.install.start.done", _LOCALE, name=name))
        else:
            print(t("cli.service.action.failed", _LOCALE, detail=detail.strip()))
    return 0


# ── 列表 / 状态 / 卸载 / 动作 ────────────────────────────────────────────


def _cmd_list(args: Namespace, backend: ServiceBackend) -> int:
    """``pymud service list`` / ``status``：列出服务及其状态。"""
    paths = backend.discover()
    name_filter = getattr(args, "name", "")
    if name_filter:
        paths = [path for path in paths if backend.service_name(path) == name_filter]
    if not paths:
        print(t("cli.service.list.empty", _LOCALE))
        return 0
    rows: list[list[str]] = [
        [
            t("cli.service.list.header.name", _LOCALE),
            t("cli.service.list.header.scope", _LOCALE),
            t("cli.service.list.header.enabled", _LOCALE),
            t("cli.service.list.header.active", _LOCALE),
            t("cli.service.list.header.pid", _LOCALE),
            t("cli.service.list.header.listen", _LOCALE),
            t("cli.service.list.header.startup_dir", _LOCALE),
        ]
    ]
    for path in paths:
        name = backend.service_name(path)
        scope = backend.scope_of(path)
        info = backend.query(name, scope)
        listen = f"{info.host}:{info.port}" if info.host and info.port else "-"
        rows.append(
            [
                info.name,
                _scope_label(info.scope),
                _state_label(info.enabled),
                _state_label(info.active),
                str(info.pid) if info.pid else "-",
                listen,
                info.startup_dir or "-",
            ]
        )
    _print_table(rows)
    return 0


def _cmd_uninstall(args: Namespace, backend: ServiceBackend) -> int:
    """``pymud service uninstall``：交互式删除已注册的服务。"""
    paths = backend.discover()
    if not paths:
        print(t("cli.service.list.empty", _LOCALE))
        return 1
    auto = bool(getattr(args, "yes", False))
    interactive = _stdin_is_tty() and not auto
    forced = getattr(args, "name", "")

    if forced:
        targets = [path for path in paths if backend.service_name(path) == forced]
        if not targets:
            print(t("cli.service.status.none", _LOCALE, name=forced))
            return 1
    elif len(paths) == 1 or not interactive:
        targets = list(paths)
    else:
        _print_service_choices(backend, paths)
        raw = _ask(t("cli.service.uninstall.select", _LOCALE))
        if raw.lower() in ("all", "*"):
            targets = list(paths)
        elif raw.isdigit() and 1 <= int(raw) <= len(paths):
            targets = [paths[int(raw) - 1]]
        else:
            print(t("cli.menu.invalid", _LOCALE))
            return 1

    names = [backend.service_name(path) for path in targets]
    if not auto:
        if not interactive:
            print(
                t(
                    "cli.service.uninstall.need_confirm",
                    _LOCALE,
                    name=", ".join(names),
                )
            )
            return 1
        if not _confirm(
            t("cli.service.uninstall.confirm", _LOCALE, name=", ".join(names)),
            default=True,
        ):
            return 0

    for path, name in zip(targets, names):
        scope = backend.scope_of(path)
        backend.action("stop", name, scope)
        if backend.uninstall(path):
            print(t("cli.service.uninstall.done", _LOCALE, name=name))
        else:
            print(t("cli.service.uninstall.failed", _LOCALE, name=name))
    # 只重载被改动过的作用域（见 ServiceBackend.reload 的说明）。
    for scope in sorted({backend.scope_of(path) for path in targets}):
        backend.reload(scope)
    return 0


def _cmd_action(args: Namespace, backend: ServiceBackend, action: str) -> int:
    """``enable`` / ``disable`` / ``start`` / ``stop`` / ``restart``。"""
    paths = backend.discover()
    if not paths:
        print(t("cli.service.list.empty", _LOCALE))
        return 1
    forced = getattr(args, "name", "")
    target: Optional[Path] = None
    if forced:
        for path in paths:
            if backend.service_name(path) == forced:
                target = path
                break
        if target is None:
            print(t("cli.service.status.none", _LOCALE, name=forced))
            return 1
    elif len(paths) == 1:
        target = paths[0]
    elif _stdin_is_tty():
        _print_service_choices(backend, paths)
        raw = _ask(t("cli.service.select.prompt", _LOCALE))
        if not (raw.isdigit() and 1 <= int(raw) <= len(paths)):
            print(t("cli.menu.invalid", _LOCALE))
            return 1
        target = paths[int(raw) - 1]
    else:
        print(t("cli.service.action.need_name", _LOCALE))
        return 1

    name = backend.service_name(target)
    scope = backend.scope_of(target)
    ok, detail = backend.action(action, name, scope)
    if not ok:
        print(t("cli.service.action.failed", _LOCALE, detail=detail.strip()))
        return 1
    if action == "enable":
        print(t("cli.service.action.enable.done", _LOCALE, name=name))
    elif action == "disable":
        print(t("cli.service.action.disable.done", _LOCALE, name=name))
    elif action == "start":
        print(t("cli.service.action.start.done", _LOCALE, name=name))
    elif action == "stop":
        print(t("cli.service.action.stop.done", _LOCALE, name=name))
    else:
        print(t("cli.service.action.restart.done", _LOCALE, name=name))
    return 0


def run_service_command(args: Namespace, backend: Optional[ServiceBackend] = None) -> int:
    """执行 ``pymud service ...`` 子命令，返回进程退出码。"""
    _ensure_i18n()
    backend = backend or select_backend()
    if not backend.available():
        print(t("cli.service.unsupported", _LOCALE, platform=sys.platform))
        return 2
    command = getattr(args, "service_command", "")
    if command == "install":
        return _cmd_install(args, backend)
    if command in ("list", "status"):
        return _cmd_list(args, backend)
    if command == "uninstall":
        return _cmd_uninstall(args, backend)
    if command in ("enable", "disable", "start", "stop", "restart"):
        return _cmd_action(args, backend, command)
    print(t("cli.service.usage", _LOCALE))
    return 2


# ── 命令行解析 ────────────────────────────────────────────────────────────


class LocalizedArgumentParser(ArgumentParser):
    """把 argparse 自带的英文标题/前缀换成本地化文案。"""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # 自带 -h 的说明是硬编码英文，这里换成自己加的一条（文案可本地化）。
        kwargs.setdefault("add_help", False)
        super().__init__(*args, **kwargs)
        self._positionals.title = t("cli.group.positional", _LOCALE)
        self._optionals.title = t("cli.group.options", _LOCALE)
        self.add_argument(
            "-h",
            "--help",
            action="help",
            default=SUPPRESS,
            help=t("cli.opt.help", _LOCALE),
        )

    def format_usage(self) -> str:
        text = super().format_usage()
        prefix = "usage: "
        if text.startswith(prefix):
            text = t("cli.parser.usage", _LOCALE) + text[len(prefix) :]
        return text

    def format_help(self) -> str:
        # argparse 的 "usage:" 前缀写死在 formatter 里，只能在成文后替换首行。
        text = super().format_help()
        lines = text.splitlines()
        if lines and lines[0].startswith("usage:"):
            lines[0] = t("cli.parser.usage", _LOCALE) + lines[0][len("usage:") :]
            text = "\n".join(lines)
        return text

    def error(self, message: str) -> Any:
        self.print_usage(sys.stderr)
        self.exit(2, f"{t('cli.parser.error', _LOCALE)}: {self._translate_error(message)}\n")

    def _translate_error(self, message: str) -> str:
        """把 argparse 常见的英文报错前缀换成当前语言的文案。"""
        rules = (
            ("invalid choice:", t("cli.parser.error.invalid_choice", _LOCALE)),
            (
                "the following arguments are required:",
                t("cli.parser.error.required", _LOCALE),
            ),
            ("unrecognized arguments:", t("cli.parser.error.unrecognized", _LOCALE)),
            ("expected one argument", t("cli.parser.error.expected", _LOCALE)),
        )
        for prefix, translated in rules:
            if message.startswith(prefix):
                return translated + message[len(prefix) :]
        return message


def _add_name_option(parser: ArgumentParser) -> None:
    """给子命令加上 ``--name``（指定要操作的服务）。"""
    parser.add_argument(
        "--name",
        dest="name",
        metavar="name",
        default="",
        help=t("cli.opt.name", _LOCALE),
    )


def build_parser() -> ArgumentParser:
    """构造命令行解析器（文案随当前 locale 本地化）。"""
    _ensure_i18n()
    parser = LocalizedArgumentParser(
        prog="pymud",
        description=t("cli.parser.description", _LOCALE),
    )
    parser.add_argument(
        "-d",
        "--debug",
        dest="debug",
        action="store_true",
        default=False,
        help=t("cli.opt.debug", _LOCALE),
    )
    parser.add_argument(
        "-m",
        "--memory",
        dest="memory",
        action="store_true",
        default=False,
        help=t("cli.opt.memory", _LOCALE),
    )
    parser.add_argument(
        "-l",
        "--logfile",
        dest="logfile",
        metavar="logfile",
        default="pymud.log",
        help=t("cli.opt.logfile", _LOCALE),
    )
    parser.add_argument(
        "-a",
        "--appendmode",
        dest="filemode",
        action="store_true",
        default=True,
        help=t("cli.opt.appendmode", _LOCALE),
    )
    parser.add_argument(
        "-s",
        "--startup_dir",
        dest="startup_dir",
        metavar="startup_dir",
        default=".",
        help=t("cli.opt.startup_dir", _LOCALE),
    )
    parser.add_argument(
        "--locale",
        dest="locale",
        metavar="locale",
        default="",
        help=t("cli.opt.locale", _LOCALE),
    )

    # init 子命令（暂未启用，保留占位）
    subparsers = parser.add_subparsers(
        title=t("cli.group.commands", _LOCALE), dest="command"
    )

    service_parser = subparsers.add_parser(
        "service",
        help=t("cli.cmd.service", _LOCALE),
        description=t("cli.cmd.service", _LOCALE),
    )
    # 子命令上再给一份 --locale：默认 SUPPRESS，避免覆盖父解析器已解析的值。
    service_parser.add_argument(
        "--locale",
        dest="locale",
        metavar="locale",
        default=SUPPRESS,
        help=t("cli.opt.locale", _LOCALE),
    )
    service_subparsers = service_parser.add_subparsers(
        title=t("cli.group.service_commands", _LOCALE), dest="service_command"
    )

    install_parser = service_subparsers.add_parser(
        "install",
        help=t("cli.cmd.service.install", _LOCALE),
        description=t("cli.cmd.service.install", _LOCALE),
    )
    _add_name_option(install_parser)
    install_parser.add_argument(
        "--venv",
        dest="venv",
        metavar="dir",
        default="",
        help=t("cli.opt.venv", _LOCALE),
    )
    install_parser.add_argument(
        "--startup-dir",
        dest="service_startup_dir",
        metavar="dir",
        default=SUPPRESS,
        help=t("cli.opt.startup_dir_service", _LOCALE),
    )
    install_parser.add_argument(
        "--scope",
        dest="scope",
        choices=["system", "user"],
        default="",
        help=t("cli.opt.scope", _LOCALE),
    )
    install_parser.add_argument(
        "--yes",
        dest="yes",
        action="store_true",
        default=False,
        help=t("cli.opt.yes", _LOCALE),
    )

    list_parser = service_subparsers.add_parser(
        "list",
        help=t("cli.cmd.service.list", _LOCALE),
        description=t("cli.cmd.service.list", _LOCALE),
    )
    _add_name_option(list_parser)

    status_parser = service_subparsers.add_parser(
        "status",
        help=t("cli.cmd.service.status", _LOCALE),
        description=t("cli.cmd.service.status", _LOCALE),
    )
    _add_name_option(status_parser)

    uninstall_parser = service_subparsers.add_parser(
        "uninstall",
        help=t("cli.cmd.service.uninstall", _LOCALE),
        description=t("cli.cmd.service.uninstall", _LOCALE),
    )
    _add_name_option(uninstall_parser)
    uninstall_parser.add_argument(
        "--yes",
        dest="yes",
        action="store_true",
        default=False,
        help=t("cli.opt.yes", _LOCALE),
    )

    for command, key in (
        ("enable", "enable"),
        ("disable", "disable"),
        ("start", "start"),
        ("stop", "stop"),
        ("restart", "restart"),
    ):
        action_parser = service_subparsers.add_parser(
            command,
            help=t(f"cli.cmd.service.{key}", _LOCALE),
            description=t(f"cli.cmd.service.{key}", _LOCALE),
        )
        _add_name_option(action_parser)

    return parser


def _preparse_option(argv: Sequence[str], name: str, inline: str) -> str:
    """正式解析前先从 argv 里捞一个选项值（用于决定 locale）。"""
    for index, token in enumerate(argv):
        if token == name and index + 1 < len(argv):
            return argv[index + 1]
        if token.startswith(inline):
            return token[len(inline) :]
    return ""


def _preparse_startup_dir(argv: Sequence[str]) -> str:
    """正式解析前先从 argv 里捞 ``-s`` / ``--startup_dir``。"""
    for index, token in enumerate(argv):
        if token in ("-s", "--startup_dir") and index + 1 < len(argv):
            return argv[index + 1]
        if token.startswith("--startup_dir="):
            return token[len("--startup_dir=") :]
    return ""


def normalize_startup_dir_argv(argv: list[str], init_dir: Path) -> None:
    """把 argv 里 ``-s`` 的值就地改写成绝对路径（幂等）。

    框架的 ``/lifecycle/restart`` 用 ``os.execv`` 原样重放 ``sys.argv`` 实现
    "零停机重启"，而本文件随后就把 cwd ``chdir`` 进了启动目录。若 argv 里留着
    相对的 ``-s ./userscripts``，重放时它会在**已 chdir** 的目录上再解析一次，
    每次重启往下一层漂（``userscripts/userscripts/...``），相对的 ``db_url``
    跟着一起下潜。

    改写成绝对路径后，重放多少次都指向同一目录。
    """
    for i, token in enumerate(argv):
        if token in ("-s", "--startup_dir"):
            if i + 1 < len(argv):
                argv[i + 1] = str(init_dir)
        elif token.startswith("--startup_dir="):
            argv[i] = f"--startup_dir={init_dir}"


def main(init_dir: Optional[str] = None) -> None:
    _ensure_i18n()
    global _LOCALE
    raw_startup_dir = _preparse_startup_dir(sys.argv)
    _LOCALE = resolve_locale(
        explicit=_preparse_option(sys.argv, "--locale", "--locale="),
        startup_dir=Path(raw_startup_dir).resolve() if raw_startup_dir else None,
    )

    parser = build_parser()
    args = parser.parse_args()

    # service 子命令：不进入服务启动流程，直接执行服务管理动作。
    if getattr(args, "command", "") == "service":
        raise SystemExit(run_service_command(args))

    init_dir = Path(args.startup_dir).resolve()
    # 必须在 chdir 之前归一化：restart 的 os.execv 会原样重放 argv。
    normalize_startup_dir_argv(sys.argv, init_dir)
    sys.path.append(f"{init_dir}")
    os.chdir(init_dir)

    app = create_app(init_dir, force_memory=args.memory)
    server = Server(app)
    server.run()


if __name__ == "__main__":
    main()
