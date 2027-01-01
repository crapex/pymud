"""受管数据库盘点与空间回收。

受管范围固定为系统管理的 SQLite 库，不扫描任意目录：
- ``app.db``（主库）
- 独立日志库（``fastapi.log_db_url`` 与主库不同且为 SQLite 文件）
- 会话库（``persistence`` 根目录下的 ``*.db``）

按真实路径去重：日志库与主库指向同一文件时只保留 app 一项；回收空间只做
checkpoint + VACUUM，不删除任何业务数据。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy.engine import make_url

from pymud.persistence.paths import migrate_legacy_session_dbs, sessions_root
from pymud.persistence.store import compact_session_db


def sqlite_path_from_url(url: str | None) -> Path | None:
    """从 SQLite URL 解析数据库文件路径；非 SQLite / 内存库返回 None。"""
    raw = (url or "").strip()
    if not raw:
        return None
    try:
        parsed = make_url(raw)
    except Exception:  # noqa: BLE001 - 非法 URL 视作不支持
        return None
    if parsed.get_backend_name() != "sqlite":
        return None
    database = parsed.database
    if not database or database == ":memory:":
        return None
    return Path(database).expanduser().resolve()


def db_disk_size(path: Path | str) -> int:
    """SQLite 库占用的磁盘体积：主库 + WAL / SHM 副文件（存在才计入）。"""
    db_path = Path(path)
    total = 0
    for suffix in ("", "-wal", "-shm"):
        candidate = db_path.with_name(db_path.name + suffix)
        try:
            if candidate.exists():
                total += candidate.stat().st_size
        except OSError:
            pass
    return total


def collect_managed_databases(settings: Any) -> list[dict[str, Any]]:
    """返回受管数据库清单（按 app → log → 会话库排序，路径去重）。"""
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(
        kind: str,
        name: str,
        path: Path | None,
        *,
        include_missing: bool = False,
    ) -> None:
        if path is None:
            return
        resolved = path.expanduser().resolve()
        key = str(resolved)
        if key in seen:
            return
        exists = resolved.is_file()
        if not exists and not include_missing:
            return
        seen.add(key)
        items.append(
            {
                "kind": kind,
                "name": name,
                "path": str(resolved),
                "size_bytes": db_disk_size(resolved) if exists else 0,
                "exists": exists,
                "error": None if exists else "数据库文件不存在",
            }
        )

    app_path = sqlite_path_from_url(getattr(settings.fastapi, "db_url", ""))
    _add("app", app_path.name if app_path else "app.db", app_path, include_missing=True)

    log_url = (getattr(settings.fastapi, "log_db_url", "") or "").strip()
    if log_url:
        log_path = sqlite_path_from_url(log_url)
        # 路径去重会处理「同文件不同写法」；这里额外过滤同文件项
        if log_path is not None and (app_path is None or log_path != app_path):
            _add("log", log_path.name, log_path, include_missing=True)

    cfg = getattr(settings, "persistence", None)
    if cfg is not None:
        root = sessions_root(settings.fastapi.files_root_dir, cfg.dir)
        migrate_legacy_session_dbs(root)
        if root.is_dir():
            for db_path in sorted(root.iterdir(), key=lambda p: p.name):
                if db_path.is_file() and db_path.suffix == ".db":
                    _add("session", db_path.stem, db_path)
    return items


def compact_managed_item(item: dict[str, Any]) -> dict[str, Any]:
    """回收单个受管库空间；失败信息记录在返回项的 ``error`` 上。"""
    path = Path(str(item.get("path") or ""))
    result: dict[str, Any] = {
        "kind": item.get("kind"),
        "name": item.get("name"),
        "path": str(path),
    }
    if not path.is_file():
        result.update(
            size_before=0,
            size_after=0,
            reclaimed=0,
            error="数据库文件不存在",
        )
        return result

    size_before = db_disk_size(path)
    try:
        res = compact_session_db(path)
    except Exception as exc:  # noqa: BLE001 - 单库失败不中断整批
        size_after = db_disk_size(path)
        result.update(
            size_before=size_before,
            size_after=size_after,
            reclaimed=max(0, size_before - size_after),
            error=f"{type(exc).__name__}: {exc}",
        )
        return result
    result.update(
        size_before=int(res.get("size_before", size_before)),
        size_after=int(res.get("size_after", size_before)),
        reclaimed=int(res.get("reclaimed", 0)),
        error=None,
    )
    return result


def summarize_compact_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    """汇总逐库回收结果。"""
    return {
        "count": len(results),
        "failed": sum(1 for item in results if item.get("error")),
        "size_before": sum(int(item.get("size_before") or 0) for item in results),
        "size_after": sum(int(item.get("size_after") or 0) for item in results),
        "reclaimed": sum(int(item.get("reclaimed") or 0) for item in results),
    }
