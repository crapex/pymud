"""进程级内存监控（tracemalloc）。

``tracemalloc`` 是进程级全局状态，不按会话隔离。监控对象因此由 ``PyMudApp``
持有、所有会话的 ``#mem`` 命令共享同一份状态；本模块只依赖标准库，不依赖
ws / app 层，便于 ``core`` 内复用与单元测试。
"""
from __future__ import annotations

import gc
import os
import sys
import sysconfig
import time
import tracemalloc
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Literal

#: 默认追踪的栈帧深度（越大越能看清调用链，性能开销也越高）
DEFAULT_FRAMES = 10

MemoryMode = Literal["filename", "lineno", "traceback"]

#: 支持的统计维度（与 tracemalloc.Snapshot.statistics 的 key_type 一致）
VALID_MODES: tuple[str, ...] = ("filename", "lineno", "traceback")

_MAX_LOCATION_LEN = 40


@dataclass(frozen=True)
class MemoryStatus:
    """内存监控状态快照，供命令输出与测试断言使用。"""

    tracing: bool
    mode: str
    nframe: int
    current_bytes: int
    peak_bytes: int
    baseline_set: bool
    baseline_at: float | None


def format_mib(num_bytes: float | int) -> str:
    """把字节数格式化为带一位小数的 MiB 文案。"""
    return f"{num_bytes / 1048576:.1f} MiB"


def format_signed_mib(num_bytes: float | int) -> str:
    """把字节增量格式化为带正负号的 MiB 文案。"""
    return f"{num_bytes / 1048576:+.2f} MiB"


def _read_proc_self_rss() -> int | None:
    """Linux：从 /proc/self/statm 读取当前进程 RSS（字节）。"""
    try:
        with open("/proc/self/statm", encoding="ascii") as f:
            parts = f.read().split()
        if len(parts) < 2:
            return None
        page_size = os.sysconf("SC_PAGE_SIZE")
        return int(parts[1]) * page_size
    except (OSError, ValueError, AttributeError):
        return None


def _read_psutil_rss() -> int | None:
    """跨平台兜底：用 psutil 读取当前进程 RSS（字节）。"""
    try:
        import psutil

        return int(psutil.Process().memory_info().rss)
    except Exception:  # noqa: BLE001 - psutil 不可用或平台限制时继续降级
        return None


def _read_rusage_rss() -> tuple[int | None, bool]:
    """非 Linux / 无 psutil 兜底：读取 ``ru_maxrss``（平台峰值，非当前值）。

    返回 ``(字节数, 是否峰值近似)``；不可用时返回 ``(None, False)``。
    """
    try:
        import resource

        maxrss = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    except (ImportError, ValueError, OSError):
        return None, False
    if maxrss <= 0:
        return None, False
    if sys.platform == "darwin":
        return maxrss, True
    # Linux / BSD 的 ru_maxrss 单位是 KiB
    return maxrss * 1024, True


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class MemoryMonitor:
    """封装 tracemalloc 生命周期、基线快照与诊断统计。

    :param frames: 默认追踪栈帧深度（``tracemalloc.start`` 的 nframe）。
    :param mode: 默认统计维度（filename / lineno / traceback）。
    :param script_dirs: 用户脚本根目录列表，用于把分配点归类为 ``[script]``。
    :param pymud_dir: pymud 包目录，用于把分配点归类为 ``[pymud]``。
    """

    def __init__(
        self,
        *,
        frames: int = DEFAULT_FRAMES,
        mode: str = "filename",
        script_dirs: Iterable[Path] | None = None,
        pymud_dir: Path | None = None,
    ) -> None:
        self.frames = max(1, int(frames))
        self.mode: MemoryMode = mode if mode in VALID_MODES else "filename"  # type: ignore[assignment]
        self._baseline: tracemalloc.Snapshot | None = None
        self._baseline_at: float | None = None

        self._pymud_dir = (
            pymud_dir or Path(__file__).resolve().parent.parent
        ).resolve()

        dirs: list[Path] = []
        for item in script_dirs or ():
            resolved = Path(item).resolve()
            if resolved not in dirs:
                dirs.append(resolved)
        try:
            cwd = Path.cwd().resolve()
        except OSError:
            cwd = None
        if cwd is not None and cwd not in dirs:
            dirs.append(cwd)
        self._script_dirs = dirs

        try:
            self._stdlib_dir: Path | None = Path(
                sysconfig.get_paths()["stdlib"]
            ).resolve()
        except (KeyError, OSError):
            self._stdlib_dir = None

        site_dirs: list[Path] = []
        try:
            import site

            for item in site.getsitepackages():
                resolved = Path(item).resolve()
                if resolved not in site_dirs:
                    site_dirs.append(resolved)
        except Exception:  # noqa: BLE001 - 无 site 模块 / 环境不允许时忽略
            pass
        self._site_dirs = site_dirs

    # ── 状态查询 ──────────────────────────────────────────────────────

    @property
    def is_tracing(self) -> bool:
        return tracemalloc.is_tracing()

    @property
    def nframe(self) -> int:
        """当前生效的栈帧深度；未启动时为配置的默认值。"""
        if tracemalloc.is_tracing():
            return tracemalloc.get_traceback_limit()
        return self.frames

    @property
    def has_baseline(self) -> bool:
        return self._baseline is not None

    def status(self) -> MemoryStatus:
        tracing = tracemalloc.is_tracing()
        if tracing:
            current, peak = tracemalloc.get_traced_memory()
        else:
            current, peak = 0, 0
        return MemoryStatus(
            tracing=tracing,
            mode=self.mode,
            nframe=self.nframe,
            current_bytes=current,
            peak_bytes=peak,
            baseline_set=self._baseline is not None,
            baseline_at=self._baseline_at,
        )

    # ── 生命周期与基线 ────────────────────────────────────────────────

    def start(self, nframe: int | None = None) -> bool:
        """启动 tracemalloc 并建立基线。

        返回 ``True`` 表示本次真正启动；``False`` 表示监控已在运行（此时
        只会重建基线，不会修改已启动的栈帧深度）。
        """
        if nframe is not None:
            nframe = max(1, int(nframe))
        started = False
        if not tracemalloc.is_tracing():
            if nframe is not None:
                self.frames = nframe
            tracemalloc.start(self.frames)
            started = True
        self._baseline = tracemalloc.take_snapshot()
        self._baseline_at = time.time()
        return started

    def stop(self) -> bool:
        """停止 tracemalloc 并清除基线。返回是否真的停止了监控。"""
        had_tracing = tracemalloc.is_tracing()
        if had_tracing:
            tracemalloc.stop()
        self._baseline = None
        self._baseline_at = None
        return had_tracing

    def reset_baseline(self) -> bool:
        """把当前快照设为新基线；未启动时返回 False。"""
        if not tracemalloc.is_tracing():
            return False
        self._baseline = tracemalloc.take_snapshot()
        self._baseline_at = time.time()
        return True

    def set_mode(self, mode: str) -> None:
        """切换统计维度；非法值抛 ValueError。"""
        if mode not in VALID_MODES:
            raise ValueError(f"unsupported memory mode: {mode!r}")
        self.mode = mode  # type: ignore[assignment]

    # ── 快照与统计 ────────────────────────────────────────────────────

    def _cumulative(self) -> bool:
        # traceback 维度不累加子项，避免同一调用链被重复计数
        return self.mode != "traceback"

    def snapshot(self) -> tracemalloc.Snapshot | None:
        """取当前快照；未启动时返回 None。"""
        if not tracemalloc.is_tracing():
            return None
        return tracemalloc.take_snapshot()

    def traced_memory(self) -> tuple[int, int]:
        """返回 (当前 traced 字节数, 峰值字节数)；未启动时均为 0。"""
        if not tracemalloc.is_tracing():
            return 0, 0
        return tracemalloc.get_traced_memory()

    def top_stats(self, limit: int = 5) -> list[tracemalloc.Statistic]:
        """当前内存占用最大的 ``limit`` 处；未启动时返回空列表。"""
        if not tracemalloc.is_tracing():
            return []
        snapshot = tracemalloc.take_snapshot()
        stats = snapshot.statistics(self.mode, self._cumulative())
        return list(stats[: max(0, limit)])

    def diff_stats(self, limit: int = 5) -> list[tracemalloc.StatisticDiff]:
        """相对基线内存增长最大的 ``limit`` 处；未启动或无基线时返回空列表。"""
        if not tracemalloc.is_tracing() or self._baseline is None:
            return []
        snapshot = tracemalloc.take_snapshot()
        diff = snapshot.compare_to(
            self._baseline, self.mode, self._cumulative()
        )
        increased = [stat for stat in diff if stat.size_diff > 0]
        return list(increased[: max(0, limit)])

    def diff_between(
        self,
        before: tracemalloc.Snapshot | None,
        after: tracemalloc.Snapshot | None,
        *,
        limit: int = 5,
    ) -> list[tracemalloc.StatisticDiff]:
        """比较两个快照，返回内存增长最大的 ``limit`` 处。"""
        if before is None or after is None:
            return []
        diff = after.compare_to(before, self.mode, self._cumulative())
        increased = [stat for stat in diff if stat.size_diff > 0]
        return list(increased[: max(0, limit)])

    # ── 诊断辅助 ──────────────────────────────────────────────────────

    def collect_garbage(self) -> int:
        """执行一次全量 GC，返回回收对象数。"""
        return gc.collect()

    def object_count(self) -> int:
        """当前 GC 追踪对象总数。"""
        return len(gc.get_objects())

    def object_stats(self, limit: int = 20) -> list[tuple[str, int]]:
        """按类型名统计 GC 追踪对象数，返回数量最多的 ``limit`` 项。"""
        counts = Counter(type(obj).__name__ for obj in gc.get_objects())
        return counts.most_common(max(0, limit))

    def rss_bytes(self) -> tuple[int | None, bool]:
        """读取进程 RSS，返回 ``(字节数, 是否峰值近似)``。"""
        rss = _read_proc_self_rss()
        if rss is not None:
            return rss, False
        rss = _read_psutil_rss()
        if rss is not None:
            return rss, False
        return _read_rusage_rss()

    # ── 输出格式化 ────────────────────────────────────────────────────

    def format_location(self, frame) -> str:
        """把分配点的文件/帧位置格式化为带归属标签的短路径。"""
        raw = str(getattr(frame, "filename", ""))
        if raw.startswith("<") and raw.endswith(">"):
            return f"[other] {raw}"

        path = Path(raw)
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path

        if _is_within(resolved, self._pymud_dir):
            prefix = "pymud"
            short = str(resolved.relative_to(self._pymud_dir))
        else:
            matched_script = next(
                (root for root in self._script_dirs if _is_within(resolved, root)),
                None,
            )
            if matched_script is not None:
                prefix = "script"
                short = str(resolved.relative_to(matched_script))
            elif self._stdlib_dir is not None and _is_within(
                resolved, self._stdlib_dir
            ):
                prefix = "stdlib"
                short = self._short_lib_path(resolved)
            elif any(_is_within(resolved, root) for root in self._site_dirs):
                prefix = "site"
                short = self._short_lib_path(resolved)
            else:
                prefix = "other"
                short = path.name

        if len(short) > _MAX_LOCATION_LEN:
            short = "…" + short[-(_MAX_LOCATION_LEN - 1) :]
        return f"[{prefix}] {short}"

    def format_traceback(self, traceback) -> str:
        """把 tracemalloc 的 Traceback 格式化为位置字符串。"""
        if not traceback:
            return ""
        frame = traceback[0]
        base = self.format_location(frame)
        if frame.lineno > 0:
            return f"{base}, Line {frame.lineno}"
        return base

    def format_stat(self, stat, *, with_diff: bool = False) -> str:
        """格式化一条 tracemalloc 统计记录（`Statistic` 或 `StatisticDiff`）。"""
        location = self.format_traceback(stat.traceback)
        if with_diff:
            size_mib = stat.size / 1048576
            size_diff_mib = stat.size_diff / 1048576
            return (
                f"{stat.count:>6d}({stat.count_diff:+6d}) "
                f"{size_mib:4.1f}MiB({size_diff_mib:+6.1f}MiB) "
                f"{location}"
            )
        return (
            f"{stat.count:>6d} "
            f"{stat.size / 1048576:4.1f} MiB {location}"
        )

    @staticmethod
    def _short_lib_path(path: Path) -> str:
        parts = path.parts
        if len(parts) >= 2:
            return os.path.join(parts[-2], parts[-1])
        return path.name
