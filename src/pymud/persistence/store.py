"""会话库读取：同步读（构造期 max_seq / 变量恢复）与事件回查。"""
from __future__ import annotations

import json
import logging
import pickle
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pymud.persistence.schema import connect

logger = logging.getLogger("pymud.persistence")

#: 全库检索允许的 q_mode
QUERY_MODES = ("raw", "text")


def _iso(ts_ns: int) -> str:
    dt = datetime.fromtimestamp(ts_ns / 1e9, tz=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def _text_expr() -> str:
    """text 模式检索表达式：按 kind 取「去 ANSI 后的可见文本」字段拼接。"""
    def j(key: str) -> str:
        return f"COALESCE(CAST(json_extract(payload, '$.{key}') AS TEXT), '')"

    return (
        "CASE kind"
        f" WHEN 'server_text' THEN {j('plain')}"
        f" WHEN 'info' THEN {j('caption')} || ' ' || {j('message')}"
        f" WHEN 'client_input' THEN {j('text')}"
        " WHEN 'watcher_fired' THEN "
        f"{j('watcher_id')} || ' ' || {j('key')} || ' ' || {j('condition')}"
        f" WHEN 'server_gmcp' THEN {j('name')} || ' ' || {j('data')}"
        # MSDP / MSSP 的载荷是组合对象（data 为整个 dict）→ 取其 JSON 文本，
        # 键与值都能被检索到。
        f" WHEN 'server_msdp' THEN {j('data')}"
        f" WHEN 'server_mssp' THEN {j('data')}"
        f" WHEN 'connection_opened' THEN {j('local_addr')} || ' ' || {j('proxy')}"
        f" WHEN 'connection_closed' THEN {j('reason')}"
        " ELSE payload END"
    )


def _raw_expr() -> str:
    """raw 模式检索表达式：server_text 取含 ANSI 的 raw，其余 kind 退回可见文本。"""
    return (
        "CASE kind"
        " WHEN 'server_text' THEN "
        "COALESCE(CAST(json_extract(payload, '$.raw') AS TEXT), '')"
        f" ELSE {_text_expr()} END"
    )


def _json1_available(conn: sqlite3.Connection) -> bool:
    """运行环境的 SQLite 是否带 JSON1（json_extract）。"""
    try:
        conn.execute("SELECT json_extract('{\"a\":1}', '$.a')").fetchone()
        return True
    except sqlite3.Error:
        return False


def _like_pattern(text: str) -> str:
    """把搜索词转成 LIKE 模式：% / _ / \\ 一律按字面量处理（配合 ESCAPE '\\'）。"""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _build_where(
    conn: sqlite3.Connection,
    *,
    since_seq: int | None = None,
    until_seq: int | None = None,
    since_ns: int | None = None,
    until_ns: int | None = None,
    kinds: list[str] | None = None,
    query: str | None = None,
    query_mode: str = "raw",
) -> tuple[str, list[Any]]:
    """拼 WHERE 子句与参数（查询与导出共用同一套筛选语义）。"""
    clauses: list[str] = []
    params: list[Any] = []
    if since_seq is not None:
        # 与 WS 补发语义一致：since_seq 是「该序号之后」（不含）
        clauses.append("seq > ?")
        params.append(since_seq)
    if until_seq is not None:
        clauses.append("seq <= ?")
        params.append(until_seq)
    if since_ns is not None:
        clauses.append("ts_ns >= ?")
        params.append(since_ns)
    if until_ns is not None:
        clauses.append("ts_ns <= ?")
        params.append(until_ns)
    if kinds:
        clauses.append(f"kind IN ({','.join('?' for _ in kinds)})")
        params.extend(kinds)
    if query:
        if query_mode not in QUERY_MODES:
            raise ValueError(f"q_mode 非法：{query_mode}")
        if _json1_available(conn):
            expr = _raw_expr() if query_mode == "raw" else _text_expr()
        else:
            # JSON1 不可用：降级为对整条 payload JSON 字符串做 LIKE
            expr = "payload"
        clauses.append(f"({expr}) LIKE ? ESCAPE '\\'")
        params.append(_like_pattern(query))
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def read_max_seq(db_path: Path | str) -> int:
    """库里已落库的最大 seq；库/表不存在或不可读返回 0。"""
    path = Path(db_path)
    if not path.is_file():
        return 0
    try:
        conn = connect(path, readonly=True)
    except sqlite3.Error:
        return 0
    try:
        row = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM traces").fetchone()
        return int(row[0]) if row else 0
    except sqlite3.Error:
        return 0
    finally:
        conn.close()


def read_variables(db_path: Path | str) -> dict[str, Any]:
    """读出变量快照；单条反序列化失败只跳过并告警，不影响其余变量。"""
    path = Path(db_path)
    if not path.is_file():
        return {}
    try:
        conn = connect(path, readonly=True)
    except sqlite3.Error:
        return {}
    try:
        out: dict[str, Any] = {}
        for name, blob in conn.execute("SELECT name, value FROM variables"):
            try:
                out[name] = pickle.loads(blob)
            except Exception as exc:  # noqa: BLE001 - 坏行跳过
                logger.warning("变量 %s 反序列化失败，已跳过：%r", name, exc)
        return out
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def query_events(
    db_path: Path | str,
    *,
    since_seq: int | None = None,
    until_seq: int | None = None,
    since_ns: int | None = None,
    until_ns: int | None = None,
    kinds: list[str] | None = None,
    query: str | None = None,
    query_mode: str = "raw",
    limit: int = 500,
    offset: int = 0,
    order: str = "asc",
) -> tuple[list[dict[str, Any]], int]:
    """按序号 / 时间窗 / kind / 全文检索回查事件；返回 ``(items, total)``。

    ``sqlite3.Error`` 向上抛（库损坏 / 不可读由调用方映射成错误码）。
    """
    conn = connect(Path(db_path), readonly=True)
    try:
        where, params = _build_where(
            conn,
            since_seq=since_seq,
            until_seq=until_seq,
            since_ns=since_ns,
            until_ns=until_ns,
            kinds=kinds,
            query=query,
            query_mode=query_mode,
        )

        total_row = conn.execute(
            f"SELECT COUNT(*) FROM traces{where}", params
        ).fetchone()
        total = int(total_row[0]) if total_row else 0

        direction = "DESC" if order == "desc" else "ASC"
        rows = conn.execute(
            f"SELECT seq, ts_ns, kind, payload FROM traces{where}"
            f" ORDER BY seq {direction} LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        items = [_row_to_item(row) for row in rows]
        return items, total
    finally:
        conn.close()


def fetch_events_for_export(
    db_path: Path | str,
    *,
    since_seq: int | None = None,
    until_seq: int | None = None,
    since_ns: int | None = None,
    until_ns: int | None = None,
    kinds: list[str] | None = None,
    query: str | None = None,
    query_mode: str = "raw",
) -> list[dict[str, Any]]:
    """按筛选条件取出全部命中事件（seq 升序，不分页）；供导出端点使用。"""
    conn = connect(Path(db_path), readonly=True)
    try:
        where, params = _build_where(
            conn,
            since_seq=since_seq,
            until_seq=until_seq,
            since_ns=since_ns,
            until_ns=until_ns,
            kinds=kinds,
            query=query,
            query_mode=query_mode,
        )
        rows = conn.execute(
            f"SELECT seq, ts_ns, kind, payload FROM traces{where} ORDER BY seq ASC",
            params,
        ).fetchall()
        return [_row_to_item(row) for row in rows]
    finally:
        conn.close()


def delete_events(
    db_path: Path | str,
    *,
    since_seq: int | None = None,
    until_seq: int | None = None,
    since_ns: int | None = None,
    until_ns: int | None = None,
    kinds: list[str] | None = None,
    query: str | None = None,
    query_mode: str = "raw",
) -> int:
    """按筛选条件删除 traces 行，返回删除条数。

    调用方负责保证至少给出一个筛选条件（防误删全库，清空走 ``clear_events``）。
    """
    conn = connect(Path(db_path), readonly=False)
    try:
        where, params = _build_where(
            conn,
            since_seq=since_seq,
            until_seq=until_seq,
            since_ns=since_ns,
            until_ns=until_ns,
            kinds=kinds,
            query=query,
            query_mode=query_mode,
        )
        with conn:
            cur = conn.execute(f"DELETE FROM traces{where}", params)
            return max(cur.rowcount or 0, 0)
    finally:
        conn.close()


def clear_events(db_path: Path | str) -> int:
    """清空 traces 表全部行，返回删除条数。"""
    conn = connect(Path(db_path), readonly=False)
    try:
        with conn:
            cur = conn.execute("DELETE FROM traces")
            return max(cur.rowcount or 0, 0)
    finally:
        conn.close()


def _db_size_bytes(db_path: Path) -> int:
    """会话库占用的磁盘体积：主库 + WAL / SHM 副文件（存在才计入）。"""
    total = 0
    for suffix in ("", "-wal", "-shm"):
        candidate = db_path.with_name(db_path.name + suffix)
        try:
            if candidate.exists():
                total += candidate.stat().st_size
        except OSError:
            pass
    return total


def compact_session_db(db_path: Path | str) -> dict[str, int]:
    """回收会话库空间（checkpoint + VACUUM），返回 ``{size_before, size_after, reclaimed}``。

    删行不会让 SQLite 文件变小，必须显式 VACUUM；按既有约束先 checkpoint 再
    VACUUM 再 checkpoint，且每一步都用 fetchall() 耗尽游标，避免
    ``cannot VACUUM - SQL statements in progress``。
    """
    path = Path(db_path)
    size_before = _db_size_bytes(path)
    conn = connect(path, readonly=False)
    try:
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    finally:
        conn.close()
    size_after = _db_size_bytes(path)
    return {
        "size_before": size_before,
        "size_after": size_after,
        "reclaimed": max(0, size_before - size_after),
    }


def _row_to_item(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "seq": int(row[0]),
        "ts": _iso(int(row[1])),
        "kind": row[2],
        "payload": json.loads(row[3]),
    }


def list_persisted_sessions(root: Path | str) -> list[dict[str, Any]]:
    """扫描会话库根目录，返回每个 ``session.db`` 的概况。

    目录不存在返回空列表；单个库损坏不整体失败，在该项上标 ``error``。
    归属名称优先取库内 ``meta.session_name``，缺失时回落目录名。
    """
    root_path = Path(root)
    if not root_path.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for child in sorted(root_path.iterdir()):
        if not child.is_dir():
            continue
        db_path = child / "session.db"
        if not db_path.is_file():
            continue
        item: dict[str, Any] = {
            "name": child.name,
            "rows": 0,
            "first_ts": None,
            "last_ts": None,
            "size_bytes": 0,
            "created_at": None,
            "error": None,
        }
        item["size_bytes"] = _db_size_bytes(db_path)
        try:
            conn = connect(db_path, readonly=True)
            try:
                row = conn.execute(
                    "SELECT value FROM meta WHERE key = 'session_name'"
                ).fetchone()
                if row and row[0]:
                    item["name"] = row[0]
                created = conn.execute(
                    "SELECT value FROM meta WHERE key = 'created_at'"
                ).fetchone()
                if created and created[0]:
                    item["created_at"] = created[0]
                agg = conn.execute(
                    "SELECT COUNT(*), MIN(ts_ns), MAX(ts_ns) FROM traces"
                ).fetchone()
                if agg:
                    item["rows"] = int(agg[0] or 0)
                    item["first_ts"] = _iso(int(agg[1])) if agg[1] is not None else None
                    item["last_ts"] = _iso(int(agg[2])) if agg[2] is not None else None
            finally:
                conn.close()
        except sqlite3.Error:
            item["error"] = "数据库不可读或已损坏"
        out.append(item)
    out.sort(key=lambda x: (x["last_ts"] or "", x["name"]), reverse=True)
    return out
