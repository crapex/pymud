"""进程级轻量资源采样（CPU% 与 RSS）。

不开启 ``tracemalloc``，只周期性读取本进程的 CPU 差分与 RSS 总量；
CPU 采用 psutil 进程口径（100.0 = 1 个逻辑核），同时携带机器逻辑核数，
由前端自行折算展示。采样任务由 ``PyMudApp`` 的 lifespan 以独立 5 秒循环
管理，不挂在 ``client.refresh_interval`` 驱动的刷新回调里。
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import psutil

logger = logging.getLogger(__name__)

#: 常驻资源采样周期（秒）
RESOURCE_SAMPLE_INTERVAL_SECONDS = 5.0


@dataclass(frozen=True, slots=True)
class ResourceSample:
    """一次进程资源采样快照。"""

    rss_bytes: int | None
    cpu_percent: float | None
    cpu_count: int
    sampled_at: int  # Unix 毫秒时间戳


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


def read_process_rss() -> tuple[int | None, bool]:
    """读取当前进程 RSS，返回 ``(字节数, 是否峰值近似)``。"""
    rss = _read_proc_self_rss()
    if rss is not None:
        return rss, False
    rss = _read_psutil_rss()
    if rss is not None:
        return rss, False
    return _read_rusage_rss()


def _logical_cpu_count() -> int:
    """机器逻辑核数（至少 1）；psutil 不可用时回退到 os.cpu_count。"""
    count: int | None = None
    try:
        count = psutil.cpu_count(logical=True)
    except Exception:  # noqa: BLE001
        count = None
    if not count:
        count = os.cpu_count()
    return max(1, int(count or 1))


PublishResource = Callable[[ResourceSample], Awaitable[None]]


class ResourceSampler:
    """每 5 秒采样一次进程 CPU / RSS 并交给发布回调的轻量采样器。

    :param interval: 采样周期（秒），测试可注入更小值。
    :param publish: 异步发布回调（由 ``PyMudApp`` 桥接到下行端口）。
    :param process: 可注入的 psutil.Process 替身（测试用）。
    :param cpu_count: 机器逻辑核数；缺省探测 ``psutil.cpu_count(logical=True)``。
    """

    def __init__(
        self,
        *,
        interval: float = RESOURCE_SAMPLE_INTERVAL_SECONDS,
        publish: PublishResource | None = None,
        process: Any | None = None,
        cpu_count: int | None = None,
    ) -> None:
        self.interval = max(0.001, float(interval))
        self._publish = publish
        self._process = process
        self._cpu_count = (
            max(1, int(cpu_count))
            if cpu_count is not None
            else _logical_cpu_count()
        )
        self._task: asyncio.Task[None] | None = None
        self._primed = False
        self._last: ResourceSample | None = None

    @property
    def last_sample(self) -> ResourceSample | None:
        return self._last

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def _get_process(self):
        if self._process is None:
            self._process = psutil.Process()
        return self._process

    def prime(self) -> None:
        """初始化 CPU 差分基线（psutil 首次调用返回 0.0，不产出有效百分比）。"""
        try:
            self._get_process().cpu_percent(interval=None)
            self._primed = True
        except Exception:  # noqa: BLE001 - 基线失败不影响后续采样循环
            logger.warning("初始化进程 CPU 采样基线失败", exc_info=True)

    def sample_once(self) -> ResourceSample:
        """执行一次采样；首次 CPU 调用仅作为基线并返回 ``cpu_percent=None``。"""
        rss, _approximate = read_process_rss()
        cpu: float | None
        try:
            process = self._get_process()
            if not self._primed:
                process.cpu_percent(interval=None)
                self._primed = True
                cpu = None
            else:
                raw = float(process.cpu_percent(interval=None))
                cpu = raw if raw >= 0 else 0.0
        except Exception:  # noqa: BLE001 - 单次 CPU 读取失败返回 None
            logger.warning("读取进程 CPU 占用失败", exc_info=True)
            cpu = None
        sample = ResourceSample(
            rss_bytes=rss,
            cpu_percent=cpu,
            cpu_count=self._cpu_count,
            sampled_at=int(time.time() * 1000),
        )
        self._last = sample
        return sample

    def start(self) -> None:
        """启动后台采样任务（幂等；必须在事件循环内调用）。"""
        if self.running:
            return
        loop = asyncio.get_running_loop()
        self._task = loop.create_task(self._run(), name="pymud-resource-sampler")

    async def stop(self) -> None:
        """停止后台采样任务（幂等）。"""
        task = self._task
        self._task = None
        if task is None or task.done():
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _run(self) -> None:
        self.prime()
        while True:
            await asyncio.sleep(self.interval)
            try:
                sample = self.sample_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 单轮失败不退出循环
                logger.exception("进程资源采样失败")
                continue
            if self._publish is None:
                continue
            try:
                await self._publish(sample)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 广播失败不退出循环
                logger.exception("进程资源采样广播失败")
