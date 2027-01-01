"""会话持久化写入器：有界队列 + 异步批量落库（照框架 LogStore 范式）。

设计要点：
  1. **同步有界队列**：``record_*`` 只做 ``put_nowait``，满了丢弃并计数——
     MUD 解析热路径绝不被磁盘 IO 阻塞；
  2. **后台 drain 协程**：按 ``flush_interval`` 醒来取一批，``to_thread`` 里
     ``executemany`` + commit；同一时刻只有一个写者；
  3. **写失败重试 N 次**，仍失败则丢弃并计数（``write_failures``），不抛不阻塞；
  4. **清理**（行数 / 保留天数 / 字节上限）按 ``prune_interval`` 节流，删后
     WAL checkpoint + VACUUM 回收空间；
  5. **开关门控全在 sink 内部**：``enabled`` / ``trace_enabled`` /
     ``variables_enabled`` / ``variables_changelog``，Session 只负责转发。
"""
from __future__ import annotations

import asyncio
import logging
import queue
import sqlite3
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pymud.extras.observable import MISSING, VarChangedEvent
from pymud.models.settings import PersistenceSettings
from pymud.models.trace import Trace
from pymud.persistence.codec import encode_trace, encode_variable, filter_variables
from pymud.persistence.schema import connect, init_schema
from pymud.persistence.store import read_max_seq, read_variables

logger = logging.getLogger("pymud.persistence")


def _blob_or_none(value: Any) -> bytes | None:
    if value is MISSING:
        return None
    import pickle

    return pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)


class SessionSink:
    """单个会话的持久化写入器（实现 ``core/ports.py`` 的 SessionPersistencePort）。"""

    _MAX_RETRIES = 3
    _RETRY_BACKOFF = 0.05

    def __init__(
        self,
        *,
        db_path: Path | str,
        session_name: str,
        settings: PersistenceSettings,
        password: str | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.session_name = session_name
        self._settings = settings
        self._password = password or None
        self._queue: queue.Queue = queue.Queue(maxsize=max(1, int(settings.queue_size)))
        self._closed = False
        self._runtime_enabled: bool | None = None
        self._runtime_trace_enabled: bool | None = None
        self._task: asyncio.Task | None = None
        self._last_prune = float("-inf")
        # 计数：丢弃 / 写失败 / 已处理（便于测试与 /persist status 观测）
        self.dropped = 0
        self.write_failures = 0
        self.written = 0
        self._conn: sqlite3.Connection | None = connect(self.db_path)
        self._prepare_db()

    @property
    def db_name(self) -> str:
        """会话数据库文件名（``{slug}.db`` / hash 后缀冲突库名）。"""
        return self.db_path.name

    def __del__(self) -> None:
        # 兜底：未走 close()（如会话被直接丢弃）时释放写连接
        conn = getattr(self, "_conn", None)
        if conn is not None:
            self._conn = None
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ 初始化

    def _prepare_db(self) -> None:
        conn = self._conn
        assert conn is not None
        init_schema(conn)
        # 用 fetchall 耗尽语句：残留活动语句会让后续 VACUUM 报
        # "cannot VACUUM - SQL statements in progress"
        rows = conn.execute(
            "SELECT value FROM meta WHERE key = 'session_name'"
        ).fetchall()
        if not rows:
            with conn:
                conn.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES('session_name', ?)",
                    (self.session_name,),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES('created_at', ?)",
                    (datetime.now(timezone.utc).isoformat(),),
                )

    # ------------------------------------------------------------------ 开关

    @property
    def enabled(self) -> bool:
        if self._runtime_enabled is not None:
            return self._runtime_enabled
        return bool(self._settings.enabled)

    def set_enabled(self, enabled: bool) -> None:
        self._runtime_enabled = bool(enabled)

    @property
    def trace_enabled(self) -> bool:
        """本会话运行时 trace 落库开关；未设置时取配置初始值。"""
        if self._runtime_trace_enabled is not None:
            return self._runtime_trace_enabled
        return bool(self._settings.trace_enabled)

    def set_trace_enabled(self, enabled: bool) -> None:
        """只切本会话运行期状态，不回写配置。"""
        self._runtime_trace_enabled = bool(enabled)

    @property
    def pending(self) -> int:
        return self._queue.qsize()

    # ------------------------------------------------------------------ 端口方法

    def record_trace(self, trace: Trace) -> None:
        if not self.enabled or not self.trace_enabled:
            return
        row = encode_trace(
            trace,
            store_display=self._settings.store_display,
            exclude_kinds=self._settings.exclude_kinds,
            password=self._password if self._settings.redact_secrets else None,
        )
        if row is None:
            return
        self._enqueue(("trace", row))

    def record_logger_log(
        self,
        logger: str,
        content: str,
        *,
        run: str = "",
        raw: bool = False,
        ts_ns: int | None = None,
    ) -> None:
        """记录一条命名 Logger 日志；总闸关闭/队列满直接丢弃。"""
        if not self.enabled:
            return
        row = (
            int(ts_ns if ts_ns is not None else time.time_ns()),
            str(logger),
            str(run or ""),
            str(content),
            1 if raw else 0,
        )
        self._enqueue(("logger_log", row))

    def clear_logger_stream(self, logger: str, run: str = "") -> None:
        """入队清空指定 Logger 流；与后续日志同队列保序（总闸关闭时不清理）。"""
        if not self.enabled:
            return
        self._enqueue(("logger_clear", (str(logger), str(run or ""))))

    def logger_log_index(self) -> list[dict[str, Any]]:
        """读取 logger_logs 概况（同步只读；供 ``#log show``）。"""
        from pymud.persistence.store import list_logger_logs_index

        return list_logger_logs_index(self.db_path)

    def record_var_change(self, event: VarChangedEvent) -> None:
        if not self.enabled or not self._settings.variables_changelog:
            return
        try:
            old_blob = _blob_or_none(event.old_value)
            new_blob = _blob_or_none(event.new_value)
            delta = event.delta
            if delta is not None and not isinstance(delta, (int, float)):
                delta = None
            row = (
                int(getattr(event, "at", time.time()) * 1e9),
                int(getattr(event, "seq", 0)),
                event.key,
                event.change,
                old_blob,
                new_blob,
                getattr(event, "direction", None),
                delta,
            )
        except Exception:  # noqa: BLE001 - 单条变更编码失败不影响会话
            logger.exception("变量变更记录编码失败（会话 %s）", self.session_name)
            return
        self._enqueue(("var_change", row))

    def snapshot_variables(self, variables: Mapping[str, Any]) -> bool:
        if not self.enabled or not self._settings.variables_enabled:
            return False
        filtered = filter_variables(variables, self._settings.variables_exclude)
        now_ns = time.time_ns()
        rows: list[tuple[str, bytes, str, int]] = []
        for name, value in filtered.items():
            try:
                blob, preview = encode_variable(value)
            except Exception:  # noqa: BLE001 - 不可 pickle 的变量跳过
                logger.warning(
                    "变量 %s 无法序列化，已跳过持久化（会话 %s）", name, self.session_name
                )
                continue
            rows.append((name, blob, preview, now_ns))
        return self._enqueue(("snapshot", rows))

    def max_seq(self) -> int:
        return read_max_seq(self.db_path)

    def load_variables(self) -> dict[str, Any]:
        if not self.enabled or not self._settings.variables_enabled:
            return {}
        return read_variables(self.db_path)

    # ------------------------------------------------------------------ 队列与后台任务

    def _enqueue(self, item: tuple[str, Any]) -> bool:
        if self._closed:
            return False
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            self.dropped += 1
            return False
        self._ensure_task()
        return True

    def _ensure_task(self) -> None:
        if self._task is not None and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # 没有运行中的事件循环（同步构造场景）：调用方可用 flush() 手动驱动
            return
        self._task = loop.create_task(self._drain_loop())

    async def _drain_loop(self) -> None:
        interval = max(0.01, float(self._settings.flush_interval))
        while not self._closed:
            await asyncio.sleep(interval)
            try:
                await self.flush()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 后台刷盘失败不能拖垮会话
                logger.exception("持久化后台刷盘异常（会话 %s）", self.session_name)

    # ------------------------------------------------------------------ 批量写入

    def _take_batch(self) -> list[tuple[str, Any]]:
        limit = max(1, int(self._settings.batch_size))
        items: list[tuple[str, Any]] = []
        while len(items) < limit:
            try:
                items.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return items

    def _write_batch(self, items: list[tuple[str, Any]]) -> None:
        conn = self._conn
        if conn is None:
            return
        trace_rows: list[tuple] = []
        change_rows: list[tuple] = []
        snapshots: list[list[tuple]] = []
        with conn:
            for item_type, payload in items:
                if item_type == "trace":
                    trace_rows.append(payload)
                elif item_type == "var_change":
                    change_rows.append(payload)
                elif item_type == "snapshot":
                    snapshots.append(payload)
                elif item_type == "logger_clear":
                    logger, run = payload
                    conn.execute(
                        "DELETE FROM logger_logs WHERE logger = ? AND run = ?",
                        (logger, run),
                    )
                elif item_type == "logger_log":
                    conn.execute(
                        "INSERT INTO logger_logs(ts_ns, logger, run, content, raw)"
                        " VALUES(?,?,?,?,?)",
                        payload,
                    )
            if trace_rows:
                conn.executemany(
                    "INSERT OR IGNORE INTO traces(seq, ts_ns, kind, payload)"
                    " VALUES(?,?,?,?)",
                    trace_rows,
                )
            if change_rows:
                conn.executemany(
                    "INSERT INTO var_changes"
                    "(ts_ns, var_seq, name, change, old_value, new_value, direction, delta)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    change_rows,
                )
            for rows in snapshots:
                conn.execute("DELETE FROM variables")
                if rows:
                    conn.executemany(
                        "INSERT OR REPLACE INTO variables(name, value, preview, updated_ns)"
                        " VALUES(?,?,?,?)",
                        rows,
                    )

    async def flush(self) -> int:
        """取一批写入；失败重试，耗尽后丢弃并计数。返回本批条数。"""
        items = self._take_batch()
        if not items:
            await self._maybe_prune()
            return 0
        for attempt in range(self._MAX_RETRIES):
            try:
                await asyncio.to_thread(self._write_batch, items)
                self.written += len(items)
                break
            except Exception as exc:  # noqa: BLE001 - 写失败不抛给调用方
                if attempt + 1 >= self._MAX_RETRIES:
                    self.write_failures += 1
                    logger.warning(
                        "持久化批量写入失败，已丢弃 %d 条（会话 %s，库 %s）：%r",
                        len(items),
                        self.session_name,
                        self.db_path,
                        exc,
                    )
                    break
                if self._RETRY_BACKOFF:
                    await asyncio.sleep(self._RETRY_BACKOFF * (attempt + 1))
        await self._maybe_prune()
        return len(items)

    # ------------------------------------------------------------------ 容量清理

    def _file_size(self) -> int:
        """主库文件体积（字节）；WAL 内容通过 checkpoint 归并后再量。"""
        try:
            return self.db_path.stat().st_size if self.db_path.exists() else 0
        except OSError:
            return 0

    def _db_size(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            candidate = self.db_path.with_name(self.db_path.name + suffix)
            try:
                if candidate.exists():
                    total += candidate.stat().st_size
            except OSError:
                pass
        return total

    def _compact(self, conn: sqlite3.Connection) -> None:
        """checkpoint + VACUUM 回收空间（失败只告警，不影响主流程）。"""
        try:
            conn.commit()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            conn.execute("VACUUM")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        except sqlite3.Error as exc:
            logger.warning("持久化空间回收失败（会话 %s）：%r", self.session_name, exc)

    async def _maybe_prune(self) -> None:
        interval = float(self._settings.prune_interval or 0)
        if interval > 0 and time.monotonic() - self._last_prune < interval:
            return
        self._last_prune = time.monotonic()
        try:
            await asyncio.to_thread(self._prune_now)
        except Exception:  # noqa: BLE001 - 清理失败只告警
            logger.exception("持久化清理失败（会话 %s）", self.session_name)

    def _prune_now(self) -> None:
        conn = self._conn
        if conn is None:
            return
        deleted = 0
        max_rows = int(self._settings.max_rows or 0)
        if max_rows > 0:
            with conn:
                cur = conn.execute(
                    "DELETE FROM traces WHERE seq NOT IN"
                    " (SELECT seq FROM traces ORDER BY seq DESC LIMIT ?)",
                    (max_rows,),
                )
                deleted += max(cur.rowcount or 0, 0)

        days = int(self._settings.retention_days or 0)
        if days > 0:
            cutoff = time.time_ns() - days * 86400 * 10**9
            with conn:
                cur = conn.execute("DELETE FROM traces WHERE ts_ns < ?", (cutoff,))
                deleted += max(cur.rowcount or 0, 0)
                cur = conn.execute("DELETE FROM var_changes WHERE ts_ns < ?", (cutoff,))
                deleted += max(cur.rowcount or 0, 0)
                cur = conn.execute("DELETE FROM logger_logs WHERE ts_ns < ?", (cutoff,))
                deleted += max(cur.rowcount or 0, 0)

        max_bytes = int(self._settings.max_bytes or 0)
        if max_bytes > 0:
            for _ in range(12):
                if self._db_size() <= max_bytes:
                    break
                trace_count_rows = conn.execute("SELECT COUNT(*) FROM traces").fetchall()
                trace_count = int(trace_count_rows[0][0]) if trace_count_rows else 0
                logger_count_rows = conn.execute(
                    "SELECT COUNT(*) FROM logger_logs"
                ).fetchall()
                logger_count = int(logger_count_rows[0][0]) if logger_count_rows else 0
                if not trace_count and not logger_count:
                    break
                with conn:
                    if trace_count:
                        drop = max(1, trace_count // 4)
                        cur = conn.execute(
                            "DELETE FROM traces WHERE seq IN"
                            " (SELECT seq FROM traces ORDER BY seq LIMIT ?)",
                            (drop,),
                        )
                        deleted += max(cur.rowcount or 0, 0)
                    if logger_count:
                        drop = max(1, logger_count // 4)
                        cur = conn.execute(
                            "DELETE FROM logger_logs WHERE id IN"
                            " (SELECT id FROM logger_logs ORDER BY id LIMIT ?)",
                            (drop,),
                        )
                        deleted += max(cur.rowcount or 0, 0)
                # 删行不会让文件变小：必须 checkpoint + VACUUM 后再量体积
                self._compact(conn)
            else:
                deleted = 0  # 已回收，避免重复 compact

        if deleted:
            self._compact(conn)

    # ------------------------------------------------------------------ 关闭

    async def close(self) -> None:
        """停后台任务 → 冲掉队列里剩余的全部条目 → 关闭连接。"""
        if self._closed:
            return
        self._closed = True
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        # 冲掉剩余批次（逐批直到队空；有上限防止极端情况下死循环）
        for _ in range(10000):
            if self.pending <= 0:
                break
            await self.flush()
        conn = self._conn
        self._conn = None
        if conn is not None:
            try:
                await asyncio.to_thread(conn.close)
            except Exception:  # noqa: BLE001
                logger.warning("关闭会话库连接失败（会话 %s）", self.session_name)
