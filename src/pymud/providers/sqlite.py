"""SQLite 数据库在线查看与编辑端点。

挂在 ``/api/v1/sqlite`` 下：
- 只读打开应用自身 ``app.db``（由运行时 settings.fastapi.db_url 判定）
- 可读写打开沙箱内其他 .db / .sqlite / .sqlite3 文件

所有端点受 ``Depends(get_current_user)`` 守卫。
"""
from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Any, Optional, TYPE_CHECKING

from fastapi import Depends, Query
from pydantic import BaseModel
from sqlalchemy.engine import make_url

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.files.storage import FileStorage, PathError
from app_framework.persistence.models import User
from app_framework.response import ApiResponse, fail, ok

from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.i18n import t
from pymud.models.settings import Settings
from pymud.providers.table_filters import (
    FilterError,
    FilterSpec,
    escape_like,
    escape_like_pattern,
    parse_filter,
)

if TYPE_CHECKING:
    from pymud.app import PymudFastAPIApp


class CellValue(BaseModel):
    t: str  # "s"|"i"|"f"|"n"|"b"
    v: Any = None


class CellUpdate(BaseModel):
    path: str
    table: str
    key: dict[str, CellValue]
    column: str
    value: CellValue


class RowInsert(BaseModel):
    path: str
    table: str
    values: dict[str, CellValue]


class RowDelete(BaseModel):
    path: str
    table: str
    key: dict[str, CellValue]


class RowsDelete(BaseModel):
    path: str
    table: str
    keys: list[dict[str, CellValue]]


class CellsUpdate(BaseModel):
    path: str
    table: str
    keys: list[dict[str, CellValue]]
    column: str
    value: CellValue


def _quote_ident(name: str) -> str:
    """双引号包裹标识符，内部双引号转义。调用前必须已通过白名单校验。"""
    return '"' + name.replace('"', '""') + '"'


def _decode_value(cell: CellValue) -> Any:
    tpe = cell.t
    v = cell.v
    if tpe == "n":
        return None
    if tpe == "s":
        if not isinstance(v, str):
            raise ValueError("string value expected")
        return v
    if tpe == "i":
        # bool 是 int 子类，排除
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError("integer value expected")
        return v
    if tpe == "f":
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError("float value expected")
        return float(v)
    if tpe == "b":
        if not isinstance(v, str):
            raise ValueError("blob hex value expected")
        try:
            return bytes.fromhex(v)
        except ValueError as exc:
            raise ValueError("invalid blob hex") from exc
    raise ValueError("unknown value type")


def _encode_value(v: Any) -> dict[str, Any]:
    if v is None:
        return {"t": "n", "v": None}
    if isinstance(v, bool):
        # bool 存成 int 语义，但保持可读；SQLite 通常返回 int
        return {"t": "i", "v": int(v)}
    if isinstance(v, int):
        return {"t": "i", "v": v}
    if isinstance(v, float):
        return {"t": "f", "v": v}
    if isinstance(v, bytes):
        return {"t": "b", "v": v.hex()}
    # TEXT / 其他按字符串
    return {"t": "s", "v": str(v)}


class SqliteProvider(RouterProvider):
    """SQLite 数据库在线查看与编辑端点。"""

    def __init__(self, app: PymudFastAPIApp, settings: Settings) -> None:
        # 必须先赋额外参数再 super().__init__()：基类 __init__ 末尾会调
        # register_endpoints()，端点体里会读 self.fastapi / self.settings
        self.fastapi = app
        self.settings = settings
        self.pymud = app.pymud
        super().__init__(prefix="/api/v1/sqlite", tags=["sqlite"])

    def _storage(self) -> FileStorage:
        return FileStorage(
            root_dir=self.settings.fastapi.files_root_dir,
            max_file_size_bytes=self.settings.fastapi.files_max_file_size_bytes,
            quota_bytes=self.settings.fastapi.files_quota_bytes,
            extra_text_extensions=self.settings.fastapi.files_extra_text_extensions,
        )

    def _resolve_db(self, path: str) -> Path | ApiResponse:
        """解析并校验 db 路径，返回绝对路径或 fail 响应。"""
        try:
            resolved = self._storage().resolve(path)
        except PathError:
            return fail(ErrorCode.ERR_SQLITE_DATABASE_INVALID, t(ErrorMessage.ERR_SQLITE_DATABASE_INVALID))
        if not resolved.is_file():
            return fail(ErrorCode.ERR_SQLITE_DATABASE_INVALID, t(ErrorMessage.ERR_SQLITE_DATABASE_INVALID))
        # 校验是否为 SQLite 文件（头 16 字节）
        try:
            with resolved.open("rb") as f:
                header = f.read(16)
        except OSError:
            return fail(ErrorCode.ERR_SQLITE_DATABASE_INVALID, t(ErrorMessage.ERR_SQLITE_DATABASE_INVALID))
        if header != b"SQLite format 3\x00":
            return fail(ErrorCode.ERR_SQLITE_DATABASE_INVALID, t(ErrorMessage.ERR_SQLITE_DATABASE_INVALID))
        return resolved

    def _own_db_path(self) -> Path | None:
        """运行时读取应用自身 db 的绝对路径（归一化）。"""
        db_url = self.settings.fastapi.db_url
        try:
            database = make_url(db_url).database
        except Exception:
            return None
        if not database:
            return None
        # 可能是相对路径，按当前工作目录归一化（与 SQLAlchemy 行为一致）
        p = Path(database)
        if not p.is_absolute():
            p = (Path.cwd() / p)
        return p.resolve()

    def _is_writable(self, resolved: Path) -> bool:
        own = self._own_db_path()
        if own is None:
            return True
        try:
            return resolved.resolve() != own
        except OSError:
            return True

    def _connect(self, resolved: Path, *, writable: bool) -> sqlite3.Connection | ApiResponse:
        try:
            if writable:
                conn = sqlite3.connect(str(resolved), timeout=5.0)
            else:
                # 只读 URI，避免产生 -wal/-shm
                uri = f"file:{resolved.as_posix()}?mode=ro"
                conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if "locked" in msg or "busy" in msg:
                return fail(ErrorCode.ERR_SQLITE_DATABASE_BUSY, t(ErrorMessage.ERR_SQLITE_DATABASE_BUSY))
            return fail(ErrorCode.ERR_SQLITE_DATABASE_INVALID, t(ErrorMessage.ERR_SQLITE_DATABASE_INVALID))
        except sqlite3.Error:
            return fail(ErrorCode.ERR_SQLITE_DATABASE_INVALID, t(ErrorMessage.ERR_SQLITE_DATABASE_INVALID))
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout = 5000")
        except sqlite3.Error:
            pass
        return conn

    def _list_tables(self, conn: sqlite3.Connection) -> list[str]:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') ORDER BY name").fetchall()
        return [r["name"] for r in rows]

    def _table_columns(self, conn: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
        # table 已白名单校验，仍用双引号包裹
        rows = conn.execute(f"PRAGMA table_info({_quote_ident(table)})").fetchall()
        return [
            {
                "name": r["name"],
                "type": r["type"],
                "notnull": bool(r["notnull"]),
                "default": r["dflt_value"],
                "pk": r["pk"],
            }
            for r in rows
        ]

    def _pk_columns(self, columns: list[dict[str, Any]]) -> list[str]:
        pk_cols = [(c["pk"], c["name"]) for c in columns if c.get("pk")]
        pk_cols.sort(key=lambda x: x[0])
        return [name for _, name in pk_cols]

    def _row_key_columns(self, conn: sqlite3.Connection, table: str, columns: list[dict[str, Any]]) -> list[str]:
        pk = self._pk_columns(columns)
        if pk:
            return pk
        # 无主键则用 rowid；WITHOUT ROWID 表必有主键，所以这里一定安全
        try:
            rows = conn.execute("PRAGMA table_list").fetchall()
            for r in rows:
                if r["name"] == table and r["type"] in ("table", "view"):
                    if r["wr"]:
                        raise ValueError("without rowid table has no primary key")
                    break
        except sqlite3.Error:
            pass
        return ["rowid"]

    def _validate_table(self, conn: sqlite3.Connection, table: str) -> str | ApiResponse:
        tables = self._list_tables(conn)
        if table not in tables:
            return fail(ErrorCode.ERR_SQLITE_TABLE_NOT_FOUND, t(ErrorMessage.ERR_SQLITE_TABLE_NOT_FOUND))
        return table

    def _validate_columns(self, columns: list[dict[str, Any]], names: list[str]) -> ApiResponse | None:
        allowed = {c["name"] for c in columns}
        for name in names:
            if name not in allowed:
                return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        return None

    def _build_key_where(
        self, key: dict[str, CellValue], key_cols: list[str], columns: list[dict[str, Any]]
    ) -> tuple[str, list[Any]] | ApiResponse:
        if set(key.keys()) != set(key_cols):
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        allowed = {c["name"] for c in columns} | ({"rowid"} if key_cols == ["rowid"] else set())
        where_parts = []
        params: list[Any] = []
        for col in key_cols:
            if col not in allowed:
                return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
            try:
                params.append(_decode_value(key[col]))
            except (ValueError, KeyError):
                return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
            where_parts.append(f"{_quote_ident(col)} = ?")
        return " AND ".join(where_parts), params

    # ---- sync helpers (run in thread) ----

    def _build_filter_where(
        self, spec: FilterSpec, columns: list[dict[str, Any]]
    ) -> tuple[str, list[Any]] | ApiResponse:
        """把 provider 无关的条件翻译成 SQLite WHERE 片段（值全部参数化）。"""
        allowed = {c["name"] for c in columns}
        clauses: list[str] = []
        params: list[Any] = []
        for cond in spec.conditions:
            if cond.column not in allowed:
                return fail(ErrorCode.ERR_SQLITE_FILTER_INVALID, t(ErrorMessage.ERR_SQLITE_FILTER_INVALID))
            col = _quote_ident(cond.column)
            op = cond.op
            if op == "is_null":
                clauses.append(f"{col} IS NULL")
            elif op == "is_not_null":
                clauses.append(f"{col} IS NOT NULL")
            elif op == "contains":
                clauses.append(f"{col} LIKE '%' || ? || '%' ESCAPE '\\'")
                params.append(escape_like(cond.value))
            elif op == "not_contains":
                clauses.append(f"NOT ({col} LIKE '%' || ? || '%' ESCAPE '\\')")
                params.append(escape_like(cond.value))
            elif op == "starts_with":
                clauses.append(f"{col} LIKE ? || '%' ESCAPE '\\'")
                params.append(escape_like(cond.value))
            elif op == "ends_with":
                clauses.append(f"{col} LIKE '%' || ? ESCAPE '\\'")
                params.append(escape_like(cond.value))
            elif op == "like":
                clauses.append(f"{col} LIKE ? ESCAPE '\\'")
                params.append(escape_like_pattern(cond.value))
            elif op == "in":
                placeholders = ", ".join("?" for _ in cond.value)
                clauses.append(f"{col} IN ({placeholders})")
                params.extend(cond.value)
            else:  # eq / ne / gt / ge / lt / le
                symbol = {"eq": "=", "ne": "<>", "gt": ">", "ge": ">=", "lt": "<", "le": "<="}[op]
                clauses.append(f"{col} {symbol} ?")
                params.append(cond.value)
        if not clauses:
            return "", []
        return " WHERE " + f" {spec.logic.upper()} ".join(clauses), params

    def _build_rows_where(
        self, keys: list[dict[str, CellValue]], key_cols: list[str], columns: list[dict[str, Any]]
    ) -> tuple[str, list[Any]] | ApiResponse:
        """多个主键 → ``(k1) OR (k2) ...``，供批量删/改共用。"""
        if not keys:
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        groups: list[str] = []
        params: list[Any] = []
        for key in keys:
            built = self._build_key_where(key, key_cols, columns)
            if isinstance(built, ApiResponse):
                return built
            where_sql, where_params = built
            groups.append(f"({where_sql})")
            params.extend(where_params)
        return " OR ".join(groups), params

    def _sync_list_tables(self, path: str) -> ApiResponse:
        resolved = self._resolve_db(path)
        if isinstance(resolved, ApiResponse):
            return resolved
        writable = self._is_writable(resolved)
        conn = self._connect(resolved, writable=False)
        if isinstance(conn, ApiResponse):
            return conn
        try:
            tables = []
            for name in self._list_tables(conn):
                cols = self._table_columns(conn, name)
                pk = self._pk_columns(cols)
                try:
                    count_row = conn.execute(f"SELECT COUNT(*) AS c FROM {_quote_ident(name)}").fetchone()
                    row_count = int(count_row["c"]) if count_row else 0
                except sqlite3.Error:
                    row_count = 0
                tables.append({
                    "name": name,
                    "columns": cols,
                    "primary_key": pk,
                    "row_count": row_count,
                })
            return ok({"path": path, "writable": writable, "tables": tables})
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                return fail(ErrorCode.ERR_SQLITE_DATABASE_BUSY, t(ErrorMessage.ERR_SQLITE_DATABASE_BUSY))
            return fail(ErrorCode.ERR_SQLITE_DATABASE_INVALID, t(ErrorMessage.ERR_SQLITE_DATABASE_INVALID))
        finally:
            conn.close()

    def _sync_list_rows(
        self, path: str, table: str, limit: int, offset: int, order: Optional[str],
        filter_raw: Optional[str] = None,
    ) -> ApiResponse:
        resolved = self._resolve_db(path)
        if isinstance(resolved, ApiResponse):
            return resolved
        if limit < 0 or offset < 0:
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        if limit > 1000:
            limit = 1000
        try:
            spec = parse_filter(filter_raw)
        except FilterError:
            return fail(ErrorCode.ERR_SQLITE_FILTER_INVALID, t(ErrorMessage.ERR_SQLITE_FILTER_INVALID))
        conn = self._connect(resolved, writable=False)
        if isinstance(conn, ApiResponse):
            return conn
        try:
            validated = self._validate_table(conn, table)
            if isinstance(validated, ApiResponse):
                return validated
            columns = self._table_columns(conn, table)
            col_names = [c["name"] for c in columns]
            key_cols = self._row_key_columns(conn, table, columns)

            order_sql = ""
            if order:
                direction = "ASC"
                order_col = order
                if ":" in order:
                    order_col, dir_part = order.rsplit(":", 1)
                    dir_part = dir_part.lower().strip()
                    if dir_part in ("desc", "d"):
                        direction = "DESC"
                    elif dir_part in ("asc", "a"):
                        direction = "ASC"
                    else:
                        return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
                err = self._validate_columns(columns, [order_col])
                if err:
                    return err
                order_sql = f" ORDER BY {_quote_ident(order_col)} {direction}"

            select_cols = [_quote_ident(c) for c in col_names]
            if key_cols == ["rowid"] and "rowid" not in col_names:
                select_cols.append("rowid")
            select_sql = ", ".join(select_cols)

            where_sql, where_params = "", []
            if spec is not None:
                built = self._build_filter_where(spec, columns)
                if isinstance(built, ApiResponse):
                    return built
                where_sql, where_params = built

            total_row = conn.execute(
                f"SELECT COUNT(*) AS c FROM {_quote_ident(table)}{where_sql}", where_params
            ).fetchone()
            total = int(total_row["c"]) if total_row else 0

            sql = (
                f"SELECT {select_sql} FROM {_quote_ident(table)}"
                f"{where_sql}{order_sql} LIMIT ? OFFSET ?"
            )
            rows = conn.execute(sql, [*where_params, limit, offset]).fetchall()
            out_rows: list[dict[str, Any]] = []
            for row in rows:
                item: dict[str, Any] = {}
                for c in col_names:
                    item[c] = _encode_value(row[c])
                key: dict[str, Any] = {}
                for kc in key_cols:
                    key[kc] = _encode_value(row[kc])
                item["__key__"] = key
                out_rows.append(item)
            return ok({
                "path": path,
                "table": table,
                "columns": columns,
                "primary_key": self._pk_columns(columns),
                "key_columns": key_cols,
                "total": total,
                "limit": limit,
                "offset": offset,
                "rows": out_rows,
            })
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                return fail(ErrorCode.ERR_SQLITE_DATABASE_BUSY, t(ErrorMessage.ERR_SQLITE_DATABASE_BUSY))
            return fail(ErrorCode.ERR_SQLITE_DATABASE_INVALID, t(ErrorMessage.ERR_SQLITE_DATABASE_INVALID))
        finally:
            conn.close()

    def _sync_update_cell(self, body: CellUpdate) -> ApiResponse:
        resolved = self._resolve_db(body.path)
        if isinstance(resolved, ApiResponse):
            return resolved
        if not self._is_writable(resolved):
            return fail(ErrorCode.ERR_SQLITE_DATABASE_READONLY, t(ErrorMessage.ERR_SQLITE_DATABASE_READONLY))
        conn = self._connect(resolved, writable=True)
        if isinstance(conn, ApiResponse):
            return conn
        try:
            validated = self._validate_table(conn, body.table)
            if isinstance(validated, ApiResponse):
                return validated
            columns = self._table_columns(conn, body.table)
            err = self._validate_columns(columns, [body.column])
            if err:
                return err
            key_cols = self._row_key_columns(conn, body.table, columns)
            where = self._build_key_where(body.key, key_cols, columns)
            if isinstance(where, ApiResponse):
                return where
            where_sql, where_params = where
            try:
                value = _decode_value(body.value)
            except ValueError:
                return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
            sql = f"UPDATE {_quote_ident(body.table)} SET {_quote_ident(body.column)} = ? WHERE {where_sql}"
            cur = conn.execute(sql, [value] + where_params)
            conn.commit()
            if cur.rowcount == 0:
                return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
            return ok({"updated": cur.rowcount})
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                return fail(ErrorCode.ERR_SQLITE_DATABASE_BUSY, t(ErrorMessage.ERR_SQLITE_DATABASE_BUSY))
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        except sqlite3.Error:
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        finally:
            conn.close()

    def _sync_insert_row(self, body: RowInsert) -> ApiResponse:
        resolved = self._resolve_db(body.path)
        if isinstance(resolved, ApiResponse):
            return resolved
        if not self._is_writable(resolved):
            return fail(ErrorCode.ERR_SQLITE_DATABASE_READONLY, t(ErrorMessage.ERR_SQLITE_DATABASE_READONLY))
        conn = self._connect(resolved, writable=True)
        if isinstance(conn, ApiResponse):
            return conn
        try:
            validated = self._validate_table(conn, body.table)
            if isinstance(validated, ApiResponse):
                return validated
            columns = self._table_columns(conn, body.table)
            names = list(body.values.keys())
            if not names:
                return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
            err = self._validate_columns(columns, names)
            if err:
                return err
            try:
                vals = [_decode_value(body.values[n]) for n in names]
            except ValueError:
                return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
            cols_sql = ", ".join(_quote_ident(n) for n in names)
            placeholders = ", ".join("?" for _ in names)
            sql = f"INSERT INTO {_quote_ident(body.table)} ({cols_sql}) VALUES ({placeholders})"
            cur = conn.execute(sql, vals)
            conn.commit()
            return ok({"inserted": cur.rowcount, "rowid": cur.lastrowid})
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                return fail(ErrorCode.ERR_SQLITE_DATABASE_BUSY, t(ErrorMessage.ERR_SQLITE_DATABASE_BUSY))
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        except sqlite3.Error:
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        finally:
            conn.close()

    def _sync_delete_row(self, body: RowDelete) -> ApiResponse:
        resolved = self._resolve_db(body.path)
        if isinstance(resolved, ApiResponse):
            return resolved
        if not self._is_writable(resolved):
            return fail(ErrorCode.ERR_SQLITE_DATABASE_READONLY, t(ErrorMessage.ERR_SQLITE_DATABASE_READONLY))
        conn = self._connect(resolved, writable=True)
        if isinstance(conn, ApiResponse):
            return conn
        try:
            validated = self._validate_table(conn, body.table)
            if isinstance(validated, ApiResponse):
                return validated
            columns = self._table_columns(conn, body.table)
            key_cols = self._row_key_columns(conn, body.table, columns)
            where = self._build_key_where(body.key, key_cols, columns)
            if isinstance(where, ApiResponse):
                return where
            where_sql, where_params = where
            sql = f"DELETE FROM {_quote_ident(body.table)} WHERE {where_sql}"
            cur = conn.execute(sql, where_params)
            conn.commit()
            if cur.rowcount == 0:
                return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
            return ok({"deleted": cur.rowcount})
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                return fail(ErrorCode.ERR_SQLITE_DATABASE_BUSY, t(ErrorMessage.ERR_SQLITE_DATABASE_BUSY))
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        except sqlite3.Error:
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        finally:
            conn.close()

    def _sync_delete_rows(self, body: RowsDelete) -> ApiResponse:
        """批量删除：单条 SQL + 单次 commit，缺失行不报错。"""
        resolved = self._resolve_db(body.path)
        if isinstance(resolved, ApiResponse):
            return resolved
        if not self._is_writable(resolved):
            return fail(ErrorCode.ERR_SQLITE_DATABASE_READONLY, t(ErrorMessage.ERR_SQLITE_DATABASE_READONLY))
        conn = self._connect(resolved, writable=True)
        if isinstance(conn, ApiResponse):
            return conn
        try:
            validated = self._validate_table(conn, body.table)
            if isinstance(validated, ApiResponse):
                return validated
            columns = self._table_columns(conn, body.table)
            key_cols = self._row_key_columns(conn, body.table, columns)
            where = self._build_rows_where(body.keys, key_cols, columns)
            if isinstance(where, ApiResponse):
                return where
            where_sql, where_params = where
            cur = conn.execute(f"DELETE FROM {_quote_ident(body.table)} WHERE {where_sql}", where_params)
            conn.commit()
            return ok({"deleted": cur.rowcount})
        except sqlite3.OperationalError as exc:
            conn.rollback()
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                return fail(ErrorCode.ERR_SQLITE_DATABASE_BUSY, t(ErrorMessage.ERR_SQLITE_DATABASE_BUSY))
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        except sqlite3.Error:
            conn.rollback()
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        finally:
            conn.close()

    def _sync_cells_update(self, body: CellsUpdate) -> ApiResponse:
        """批量把某列设为同一个值：单条 UPDATE + 单次 commit。"""
        resolved = self._resolve_db(body.path)
        if isinstance(resolved, ApiResponse):
            return resolved
        if not self._is_writable(resolved):
            return fail(ErrorCode.ERR_SQLITE_DATABASE_READONLY, t(ErrorMessage.ERR_SQLITE_DATABASE_READONLY))
        conn = self._connect(resolved, writable=True)
        if isinstance(conn, ApiResponse):
            return conn
        try:
            validated = self._validate_table(conn, body.table)
            if isinstance(validated, ApiResponse):
                return validated
            columns = self._table_columns(conn, body.table)
            err = self._validate_columns(columns, [body.column])
            if err:
                return err
            try:
                value = _decode_value(body.value)
            except ValueError:
                return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
            key_cols = self._row_key_columns(conn, body.table, columns)
            where = self._build_rows_where(body.keys, key_cols, columns)
            if isinstance(where, ApiResponse):
                return where
            where_sql, where_params = where
            sql = f"UPDATE {_quote_ident(body.table)} SET {_quote_ident(body.column)} = ? WHERE {where_sql}"
            cur = conn.execute(sql, [value, *where_params])
            conn.commit()
            return ok({"updated": cur.rowcount})
        except sqlite3.OperationalError as exc:
            conn.rollback()
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                return fail(ErrorCode.ERR_SQLITE_DATABASE_BUSY, t(ErrorMessage.ERR_SQLITE_DATABASE_BUSY))
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        except sqlite3.Error:
            conn.rollback()
            return fail(ErrorCode.ERR_SQLITE_REQUEST_INVALID, t(ErrorMessage.ERR_SQLITE_REQUEST_INVALID))
        finally:
            conn.close()

    # ---- async endpoints ----

    def register_endpoints(self) -> None:
        router = self.router

        @router.get("/tables", response_model=ApiResponse[dict])
        async def list_tables(
            path: str = Query(...),
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            return await asyncio.to_thread(self._sync_list_tables, path)

        @router.get("/rows", response_model=ApiResponse[dict])
        async def list_rows(
            path: str = Query(...),
            table: str = Query(...),
            limit: int = Query(100),
            offset: int = Query(0),
            order: Optional[str] = Query(None),
            filter: Optional[str] = Query(None),
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            return await asyncio.to_thread(self._sync_list_rows, path, table, limit, offset, order, filter)

        @router.put("/cell", response_model=ApiResponse[dict])
        async def update_cell(
            body: CellUpdate,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            return await asyncio.to_thread(self._sync_update_cell, body)

        @router.post("/row", response_model=ApiResponse[dict])
        async def insert_row(
            body: RowInsert,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            return await asyncio.to_thread(self._sync_insert_row, body)

        @router.delete("/row", response_model=ApiResponse[dict])
        async def delete_row(
            body: RowDelete,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            return await asyncio.to_thread(self._sync_delete_row, body)

        @router.delete("/rows", response_model=ApiResponse[dict])
        async def delete_rows(
            body: RowsDelete,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            return await asyncio.to_thread(self._sync_delete_rows, body)

        @router.put("/cells", response_model=ApiResponse[dict])
        async def update_cells(
            body: CellsUpdate,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            return await asyncio.to_thread(self._sync_cells_update, body)
